"""portfolio_backtest.py — Shared capital pool portfolio backtest for engine_v2.

Two-phase architecture:
  Phase 1: Run each symbol independently (unlimited dummy capital) to get full trade schedules.
  Phase 2: Replay all trades chronologically against a shared PortfolioAccount,
           respecting max concurrent positions and available capital constraints.

Usage:
    from backend.backtest.engine_v2.portfolio_backtest import PortfolioRunner

    runner = PortfolioRunner()
    result = runner.run(
        symbols=["ETHUSDT", "SOLUSDT", "BTCUSDT"],
        start="2025-01-01",
        end="2026-02-19",
        initial_capital=50_000,
        max_positions=5,
        per_position_pct=0.20,
    )
    result.print_summary()
"""

from __future__ import annotations

import csv
import math
import os
import statistics
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from .account import DEFAULT_COMMISSION_RATE, DEFAULT_SLIPPAGE_PCT
from .coin_config import CoinConfig, get_config, resolve_strategy
from .data_feed import DataFeed
from .execution import Execution
from .runner import Runner, RunResult
from .account import Account
from backend.data.postgres import get_postgres_db
from .strategies import AmplitudeTrade, derive_exit_reason


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class SkippedTrade:
    """A trade that was rejected due to capital/position constraints."""
    symbol: str
    entry_time: datetime
    exit_time: Optional[datetime]
    level: str
    direction: str
    reason: str           # "max_positions" | "insufficient_capital"


@dataclass
class PortfolioTrade:
    """A trade that was accepted into the portfolio simulation."""
    symbol: str
    original_trade: AmplitudeTrade
    portfolio_invest: float    # Scaled invest amount for the portfolio
    portfolio_profit: float    # Net profit after fees, using portfolio_invest
    capital_before: float
    capital_after: float


@dataclass
class SymbolSummary:
    """Per-symbol summary within a portfolio run."""
    symbol: str
    total_signals: int
    active: int
    wins: int
    losses: int
    skipped: int
    win_rate: float
    total_return_pct: float    # % contribution to portfolio


@dataclass
class PortfolioResult:
    """Complete results of a multi-symbol shared capital portfolio backtest."""
    # ── Overview ──────────────────────────────────────────────────────
    symbols: list[str]
    start: str
    end: str
    initial_capital: float
    final_capital: float
    total_return_pct: float
    max_positions_param: int
    per_position_pct: float

    # ── Trade counts ─────────────────────────────────────────────────
    total_signals: int          # all signals across all symbols
    total_active: int           # trades that actually entered
    total_wins: int
    total_losses: int
    total_skipped: int
    skip_max_positions: int     # skipped because position slots full
    skip_insufficient_cap: int  # skipped because capital too low
    win_rate: float

    # ── Capacity ──────────────────────────────────────────────────────
    peak_concurrent_positions: int
    avg_concurrent_positions: float
    capital_utilization_pct: float  # % of time capital was deployed

    # ── Risk ──────────────────────────────────────────────────────────
    portfolio_max_dd_pct: float
    portfolio_sharpe: float
    total_fees_pct: float

    # ── Sequences ─────────────────────────────────────────────────────
    equity_curve: list[tuple[datetime, float]] = field(default_factory=list)
    portfolio_trades: list[PortfolioTrade] = field(default_factory=list)
    skipped_trades: list[SkippedTrade] = field(default_factory=list)
    per_symbol: dict[str, SymbolSummary] = field(default_factory=dict)

    # ── Performance ───────────────────────────────────────────────────
    elapsed_s: float = 0.0

    def print_summary(self) -> None:
        """Print a comprehensive portfolio summary to stdout."""
        _eq = "=" * 64
        _sep = "─" * 62

        ret_icon = "✅" if self.total_return_pct >= 0 else "❌"
        print(f"\n{_eq}")
        print(f"  📊 Portfolio Backtest — {len(self.symbols)} symbols")
        print(f"     ({self.start} ~ {self.end})")
        print(_eq)
        print(f"  Capital   : ${self.initial_capital:,.2f} → ${self.final_capital:,.2f}  "
              f"{ret_icon} ({self.total_return_pct:+.2f}%)")
        print(f"  Fees      : -{self.total_fees_pct:.2f}% of initial capital")
        print(f"  Win Rate  : {self.win_rate*100:.1f}%  "
              f"(W:{self.total_wins} L:{self.total_losses})")
        print(f"  {_sep}")
        skip_pct = self.total_skipped / self.total_signals * 100 if self.total_signals else 0
        print(f"  Signals   : {self.total_signals}  "
              f"Active: {self.total_active}  "
              f"Skipped: {self.total_skipped} ({skip_pct:.0f}%)")
        if self.total_skipped:
            print(f"  Skip 原因  : 仓位满 {self.skip_max_positions}次  "
                  f"/ 资金不足 {self.skip_insufficient_cap}次")
        print(f"  峰值持仓   : {self.peak_concurrent_positions} 只  "
              f"平均持仓: {self.avg_concurrent_positions:.1f} 只")
        print(f"  资金利用率 : {self.capital_utilization_pct:.1f}%")
        print(f"  {_sep}")
        inf_s = lambda v: "∞" if v >= 99 else f"{v:.3f}"
        print(f"  Portfolio Sharpe : {inf_s(self.portfolio_sharpe)}")
        print(f"  Portfolio MaxDD  : -{self.portfolio_max_dd_pct:.2f}%")
        print(f"  {_sep}")
        print(f"  {'Symbol':<12} {'Sig':>4}  {'W':>3} {'L':>3}  {'WR%':>5}  "
              f"{'PnL($)':>10}  {'Contrib':>8}  {'AvgHold':>7}")
        print(f"  {'─'*12} {'─'*4}  {'─'*3} {'─'*3}  {'─'*5}  "
              f"{'─'*10}  {'─'*8}  {'─'*7}")

        # Compute per-symbol PnL and avg holding from portfolio_trades
        sym_pnl: dict[str, float] = {}
        sym_hold: dict[str, list[float]] = {}
        for pt in self.portfolio_trades:
            s = pt.symbol
            sym_pnl[s] = sym_pnl.get(s, 0.0) + pt.portfolio_profit
            t = pt.original_trade
            if t.holding_hours and t.holding_hours > 0:
                sym_hold.setdefault(s, []).append(t.holding_hours)

        for sym, ss in sorted(self.per_symbol.items()):
            sign = "+" if ss.total_return_pct >= 0 else ""
            pnl = sym_pnl.get(sym, 0.0)
            pnl_sign = "+" if pnl >= 0 else ""
            holds = sym_hold.get(sym, [])
            avg_h = sum(holds) / len(holds) if holds else 0.0
            print(f"  {sym:<12} {ss.active:>4}  {ss.wins:>3} {ss.losses:>3}  "
                  f"{ss.win_rate*100:>5.1f}%  "
                  f"{pnl_sign}{pnl:>9,.0f}  "
                  f"{sign}{ss.total_return_pct:>7.1f}%  "
                  f"{avg_h:>5.1f}h")
        print(f"{_eq}")
        print(f"  ⏱️  Elapsed: {self.elapsed_s:.1f}s")
        print()

    def export_csv(
        self,
        output_dir: str = "reports",
        prefix: str = "portfolio",
    ) -> str:
        """Export detailed trade CSV matching single-symbol format.

        Column order matches Runner.export_csv (solr1-compatible) with an
        extra ``symbol`` column so multi-symbol trades are distinguishable.

        Three sections:
          1. PORTFOLIO SUMMARY — key metrics
          2. ACTIVE TRADES    — full 24-column detail (same as weekly_backtest CSV)
          3. SKIPPED TRADES   — trades blocked by position / capital constraints
        """
        from datetime import datetime as _dt
        os.makedirs(output_dir, exist_ok=True)
        ts = _dt.now().strftime("%Y%m%d_%H%M%S")
        sym_tag = "_".join(s.replace("USDT", "").lower() for s in self.symbols)
        filepath = os.path.join(output_dir, f"{prefix}_{sym_tag}_{ts}.csv")

        with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)

            # ── Section 1: Summary ────────────────────────────────────
            w.writerow(["# PORTFOLIO SUMMARY"])
            w.writerow(["symbols", ",".join(self.symbols)])
            w.writerow(["period", f"{self.start} ~ {self.end}"])
            w.writerow(["initial_capital", f"{self.initial_capital:.2f}"])
            w.writerow(["final_capital", f"{self.final_capital:.2f}"])
            w.writerow(["total_return_pct", f"{self.total_return_pct:.2f}"])
            w.writerow(["win_rate_pct", f"{self.win_rate*100:.2f}"])
            w.writerow(["total_active", self.total_active])
            w.writerow(["total_skipped", self.total_skipped])
            w.writerow(["peak_concurrent", self.peak_concurrent_positions])
            w.writerow(["avg_concurrent", f"{self.avg_concurrent_positions:.2f}"])
            w.writerow(["capital_utilization_pct", f"{self.capital_utilization_pct:.1f}"])
            w.writerow(["portfolio_sharpe", f"{self.portfolio_sharpe:.4f}"])
            w.writerow(["portfolio_max_dd_pct", f"{self.portfolio_max_dd_pct:.2f}"])
            w.writerow(["total_fees_pct", f"{self.total_fees_pct:.3f}"])
            w.writerow([])

            # ── Section 1b: Per-Symbol Stats ─────────────────────────
            w.writerow(["# PER-SYMBOL STATS"])
            w.writerow(["symbol", "trades", "wins", "losses", "win_rate_pct",
                         "pnl", "contribution_pct", "avg_hold_hours"])
            sym_pnl: dict[str, float] = {}
            sym_hold: dict[str, list[float]] = {}
            for pt in self.portfolio_trades:
                s = pt.symbol
                sym_pnl[s] = sym_pnl.get(s, 0.0) + pt.portfolio_profit
                t = pt.original_trade
                if t.holding_hours and t.holding_hours > 0:
                    sym_hold.setdefault(s, []).append(t.holding_hours)
            for sym, ss in sorted(self.per_symbol.items()):
                holds = sym_hold.get(sym, [])
                avg_h = sum(holds) / len(holds) if holds else 0.0
                w.writerow([
                    sym, ss.active, ss.wins, ss.losses,
                    f"{ss.win_rate*100:.1f}",
                    f"{sym_pnl.get(sym, 0.0):.2f}",
                    f"{ss.total_return_pct:.1f}",
                    f"{avg_h:.1f}",
                ])
            w.writerow([])

            # ── Section 2: Active Trades ──────────────────────────────
            w.writerow(["# ACTIVE TRADES"])
            w.writerow([
                "信号ID",
                "symbol",
                "信号时间",          # entry_time (signal trigger time)
                "挂单价格",          # entry_price
                "实际建仓价格",      # entry_price (same in engine_v2)
                "信号价格",          # base_price (consolidation base)
                "方向",              # direction
                "级别",              # level
                "目标(%)",           # target_pct
                "目标价格",          # target_price
                "杠杆",              # leverage
                "状态",              # status
                "结果",              # result
                "5分钟验证价格",     # exit_price
                "建仓时间",          # filled_time
                "平仓时间",          # exit_time
                "实际涨跌(%)",       # actual_pct
                "exit_reason",       # derived from result
                "盈亏(%)",           # profit_pct (leveraged)
                "盈亏金额",          # profit_amount (portfolio-adjusted)
                "建仓前资金",       # capital_before (portfolio capital)
                "stop_loss_pct",
                "stop_loss_price",
                "建仓时长(小时)",    # holding_hours
                "预取消原因",        # cancellation reason
            ])

            for i, pt in enumerate(self.portfolio_trades, 1):
                t = pt.original_trade
                exit_reason = derive_exit_reason(t.result)

                cancel_reason = t.cancel_reason or ""

                # Portfolio-adjusted PnL — profit_pct from Phase 1,
                # profit_amount from Phase 2 (scaled to portfolio invest)
                portfolio_profit_pct = (
                    pt.portfolio_profit / pt.portfolio_invest * 100
                    if pt.portfolio_invest > 0 else 0.0
                )

                w.writerow([
                    f"signal_{i}",
                    pt.symbol,
                    t.entry_time.strftime("%Y-%m-%d %H:%M:%S") if t.entry_time else "",
                    t.entry_price,                                                          # 挂单价格
                    t.entry_price,                                                          # 实际建仓价格
                    t.base_price,                                                           # 信号价格
                    t.direction,
                    t.level,
                    t.target_pct,
                    round(t.target_price, 6) if t.target_price else "",
                    t.leverage,
                    t.status,
                    t.result,
                    round(t.exit_price, 6) if t.exit_price is not None else "",             # 5分钟验证价格
                    t.filled_time.strftime("%Y-%m-%d %H:%M:%S") if t.filled_time else "",   # 建仓时间
                    t.exit_time.strftime("%Y-%m-%d %H:%M:%S") if t.exit_time else "",       # 平仓时间
                    round(t.actual_pct, 4) if t.actual_pct else "",                         # 实际涨跌(%)
                    exit_reason,
                    round(portfolio_profit_pct, 4),                                         # 盈亏(%)
                    round(pt.portfolio_profit, 4),                                          # 盈亏金额
                    round(pt.capital_before, 4),                                            # 余额
                    t.stop_loss_pct,
                    round(t.stop_loss_price, 6) if t.stop_loss_price else "",
                    t.holding_hours or "",
                    cancel_reason,
                ])
            w.writerow([])

            # ── Section 3: Skipped Trades ─────────────────────────────
            if self.skipped_trades:
                w.writerow(["# SKIPPED TRADES"])
                w.writerow(["seq", "symbol", "entry_time", "exit_time",
                            "level", "direction", "reason"])
                for i, st in enumerate(self.skipped_trades, 1):
                    w.writerow([
                        i, st.symbol,
                        st.entry_time.strftime("%Y-%m-%d %H:%M") if st.entry_time else "",
                        st.exit_time.strftime("%Y-%m-%d %H:%M") if st.exit_time else "",
                        st.level, st.direction, st.reason,
                    ])

        return filepath


# ---------------------------------------------------------------------------
# Phase 1 helpers: collect trade schedule for one symbol
# ---------------------------------------------------------------------------

def _collect_symbol_trades(
    symbol: str,
    cfg: CoinConfig,
    start: datetime,
    end: datetime,
    feed: DataFeed,
    dummy_capital: float = 1_000_000.0,
    max_holding_hours: int = 0,
) -> list[AmplitudeTrade]:
    """Run one symbol with a huge dummy capital so nothing is skipped.

    Returns the list of ALL trades (active ones only, i.e., result != cancelled).
    """
    strategy = resolve_strategy(cfg, symbol=symbol)
    account = Account(
        dummy_capital, strategy,
        commission_rate=cfg.commission_rate,
        slippage_pct=cfg.slippage_pct,
    )
    runner = Runner(
        feed=feed,
        strategy=strategy,
        execution=Execution(feed, strategy, symbol),
        account=account,
        verbose=False,
        cooling_period_hours=cfg.cooling_period_hours,
        consolidation_threshold=cfg.consolidation_threshold,
        weekly_lookback_days=getattr(cfg, "weekly_lookback_days", 7),
        max_holding_hours=max_holding_hours,
    )
    result = runner.run(symbol, start, end, model=cfg.model)
    # Return only closed trades (success/failed/timeout) with an entry time.
    # Pending trades are excluded: Account.mark_pending() has no capital
    # effect, so including them would wrongly deduct fees in Phase 2.
    return [t for t in result.trades
            if t.result in ("success", "failed", "timeout") and t.entry_time is not None]


# ---------------------------------------------------------------------------
# Portfolio Account — shared capital pool
# ---------------------------------------------------------------------------

class PortfolioAccount:
    """Shared capital pool managing concurrent positions across symbols.

    Rules:
      - max_positions:    never more than N simultaneous open positions
      - per_position_pct: each new trade uses this % of current capital
      - Capital grows/shrinks as positions are settled

    When use_strategy_sizing=True (default), each trade's invest amount is
    determined by strategy.invest_amount(capital, level), exactly matching
    the single-symbol Account behaviour.  This makes a 1-symbol portfolio
    run produce identical results to weekly_backtest.
    """

    def __init__(
        self,
        initial_capital: float,
        max_positions: int = 5,
        per_position_pct: float = 0.20,
        per_position_usd: Optional[float] = None,
        commission_rate: float = DEFAULT_COMMISSION_RATE,
        slippage_pct: float = DEFAULT_SLIPPAGE_PCT,
        reinvest: bool = False,
        adaptive: bool = False,
        max_per_symbol: int = 1,
        use_strategy_sizing: bool = False,
        fixed_warmup_count: int = 0,
    ) -> None:
        self.initial_capital    = initial_capital
        self.max_positions      = max_positions
        self.per_position_pct   = per_position_pct
        self.per_position_usd   = per_position_usd
        self.commission_rate    = commission_rate
        self.slippage_pct       = slippage_pct
        self.reinvest           = reinvest
        self.adaptive           = adaptive   # min(running, initial) × pct — scales down on loss, no compounding
        self.max_per_symbol     = max_per_symbol  # max concurrent positions per symbol (default 1)
        self.use_strategy_sizing = use_strategy_sizing  # True = use strategy.invest_amount(capital, level)
        self.fixed_warmup_count = fixed_warmup_count  # DSX: first N trades use initial_capital for sizing

        self._settled_pnl: float                     = 0.0
        self._total_fees_usd: float                  = 0.0
        self._open_slots: list[dict]                 = []   # {symbol, exit_time, pending_pnl, invest}
        self._equity_curve: list[tuple[datetime, float]] = []
        self._concurrent_counts: list[int]           = []   # track open count at each event
        self._symbol_open: dict[str, int]            = {}   # symbol → current open count
        self._completed_count: int                   = 0    # trades completed (for warmup tracking)

    @property
    def running_capital(self) -> float:
        return self.initial_capital + self._settled_pnl

    @property
    def total_fees_pct(self) -> float:
        return self._total_fees_usd / self.initial_capital * 100 if self.initial_capital else 0.0

    @property
    def equity_curve(self) -> list[tuple[datetime, float]]:
        return self._equity_curve

    def open_count(self) -> int:
        return len(self._open_slots)

    def settle_expired(self, up_to: datetime) -> None:
        """Close all positions whose exit_time <= up_to."""
        remaining = []
        for slot in self._open_slots:
            if slot["exit_time"] is not None and slot["exit_time"] <= up_to:
                # Settle this position
                self._settled_pnl += slot["pending_pnl"]
                self._completed_count += 1
                self._equity_curve.append(
                    (slot["exit_time"], self.running_capital)
                )
                # Decrement per-symbol counter
                sym = slot["symbol"]
                self._symbol_open[sym] = max(0, self._symbol_open.get(sym, 1) - 1)
            else:
                remaining.append(slot)
        self._open_slots = remaining

    def _resolve_invest(self) -> float:
        """Return the intended invest amount for one position.

        Priority:
          0. fixed_warmup_count — first N completed trades use initial_capital (DSX mode)
          1. per_position_usd  — fixed dollar amount, ignores everything else
          2. adaptive          — min(running, initial) × pct  (scale down on loss, cap on gain)
          3. reinvest          — running_capital × pct        (full compound)
          4. default (fixed)   — initial_capital × pct        (never compounding)
        """
        if self.per_position_usd is not None:
            return self.per_position_usd
        # DSX warmup: first N trades use fixed initial_capital
        if self.fixed_warmup_count > 0 and self._completed_count < self.fixed_warmup_count:
            return self.initial_capital * self.per_position_pct
        if self.adaptive:
            base = min(self.running_capital, self.initial_capital)
        elif self.reinvest:
            base = self.running_capital
        else:
            base = self.initial_capital
        return base * self.per_position_pct

    def can_open(self, invest_amount: float, symbol: str = "") -> tuple[bool, str]:
        """Returns (can_open, reason_if_not)."""
        if self.open_count() >= self.max_positions:
            return False, "max_positions"
        if symbol and self._symbol_open.get(symbol, 0) >= self.max_per_symbol:
            return False, f"max_per_symbol({self.max_per_symbol})"
        if invest_amount > self.running_capital * 1.01:  # 1% tolerance
            return False, "insufficient_capital"
        return True, ""

    def open_position(
        self,
        symbol: str,
        trade: AmplitudeTrade,
        strategy,
    ) -> tuple[float, float]:
        """Open a position. Returns (invest_amount, net_profit).

        Sizing modes:
          use_strategy_sizing=True:
              invest = strategy.invest_amount(capital, trade.level)
              Matches single-symbol Account behaviour exactly.
          use_strategy_sizing=False (legacy):
              invest = _resolve_invest()  (fixed pct / USD / adaptive)
        """
        if self.use_strategy_sizing and strategy is not None and trade.level:
            # DSX warmup: first N trades use initial_capital base
            if self.fixed_warmup_count > 0 and self._completed_count < self.fixed_warmup_count:
                capital_base = self.initial_capital
            else:
                capital_base = self.running_capital
            invest = strategy.invest_amount(capital_base, trade.level)
        else:
            invest = self._resolve_invest()

        # Gross profit from strategy (assumes 100% invest_ratio)
        gross_pct = trade.profit_pct or 0.0   # % return on invested capital (leveraged)
        gross_profit = invest * gross_pct / 100.0

        # Round-trip fees
        fee_rate_rt = (self.commission_rate + self.slippage_pct) * 2
        fees = invest * fee_rate_rt
        net_profit = gross_profit - fees

        self._total_fees_usd += fees
        self._concurrent_counts.append(self.open_count() + 1)
        self._symbol_open[symbol] = self._symbol_open.get(symbol, 0) + 1

        exit_t = trade.exit_time
        self._open_slots.append({
            "symbol":      symbol,
            "exit_time":   exit_t,
            "pending_pnl": net_profit,
            "invest":      invest,
        })
        return invest, net_profit

    def max_concurrent(self) -> int:
        return max(self._concurrent_counts) if self._concurrent_counts else 0

    def avg_concurrent(self) -> float:
        return sum(self._concurrent_counts) / len(self._concurrent_counts) if self._concurrent_counts else 0.0

    def max_drawdown_pct(self) -> float:
        if not self._equity_curve:
            return 0.0
        peak = self.initial_capital
        max_dd = 0.0
        for _, eq in self._equity_curve:
            if eq > peak:
                peak = eq
            dd = (peak - eq) / peak * 100 if peak > 0 else 0.0
            if dd > max_dd:
                max_dd = dd
        return max_dd


# ---------------------------------------------------------------------------
# Portfolio Runner — two-phase orchestrator
# ---------------------------------------------------------------------------

class PortfolioRunner:
    """Orchestrates a multi-symbol shared capital pool backtest.

    Phase 1: Collect trade schedules from each symbol independently.
    Phase 2: Replay all trades chronologically against PortfolioAccount.
    """

    def run(
        self,
        symbols: list[str],
        start: str | datetime,
        end: str | datetime | None = None,
        initial_capital: float = 10_000.0,
        max_positions: int = 5,
        per_position_pct: float = 0.20,
        per_position_usd: Optional[float] = None,
        reinvest: bool = False,
        adaptive: bool = False,
        max_per_symbol: int = 1,
        cfg_overrides: Optional[dict[str, CoinConfig]] = None,
        verbose: bool = True,
        use_strategy_sizing: bool = False,
        max_holding_hours: int = 0,
        fixed_warmup_count: int = 0,
    ) -> PortfolioResult:
        t_total = time.perf_counter()
        tz = timezone.utc

        # Parse dates
        if isinstance(start, str):
            start = datetime.fromisoformat(start).replace(tzinfo=tz)
        if end is None:
            end = datetime.now(tz=tz)
        elif isinstance(end, str):
            end = datetime.fromisoformat(end).replace(tzinfo=tz)

        cfg_overrides = cfg_overrides or {}

        # --- Phase 1: collect trades per symbol ----------------------------
        if verbose:
            print(f"\n{'='*60}")
            print(f"  📊 Portfolio Backtest — {len(symbols)} symbols")
            print(f"  Period  : {start.date()} → {end.date()}")
            if per_position_usd is not None:
                pos_desc = f"${per_position_usd:,.0f}/仓"
                mode_label = "固定金额"
            elif adaptive:
                pos_desc = f"PerPos={per_position_pct*100:.0f}%"
                mode_label = "自适应"
            elif reinvest:
                pos_desc = f"PerPos={per_position_pct*100:.0f}%"
                mode_label = "复利"
            else:
                pos_desc = f"PerPos={per_position_pct*100:.0f}%"
                mode_label = "固定"
            print(f"  Capital : ${initial_capital:,.2f}  MaxPos={max_positions}  MaxPerSym={max_per_symbol}  "
                  f"{pos_desc}  仓位模式={mode_label}")
            print(f"{'='*60}")
            print("\n  [ Phase 1 ] Collecting trade schedules …\n")

        db = get_postgres_db()
        db.connect()
        feed = DataFeed(db)

        all_trades: list[tuple[str, AmplitudeTrade]] = []   # (symbol, trade)
        phase1_results: dict[str, list[AmplitudeTrade]] = {}
        phase1_cfgs: dict[str, CoinConfig] = {}
        phase1_strategies: dict[str, object] = {}   # symbol → strategy (for Phase 2 sizing)

        for sym in symbols:
            cfg = cfg_overrides[sym] if sym in cfg_overrides else get_config(sym)
            phase1_cfgs[sym] = cfg
            phase1_strategies[sym] = resolve_strategy(cfg, symbol=sym)
            trades = _collect_symbol_trades(sym, cfg, start, end, feed,
                                              max_holding_hours=max_holding_hours)
            phase1_results[sym] = trades
            all_trades.extend((sym, t) for t in trades)
            if verbose:
                closed = [t for t in trades if t.result in ("success", "failed")]
                print(f"  {sym:<12} → {len(trades)} trades  "
                      f"(closed:{len(closed)}  pending:{len(trades)-len(closed)})")

        db.close()

        if not all_trades:
            if verbose:
                print("\n  ⚠️  No trades generated for any symbol.")
            return self._empty_result(symbols, start, end, initial_capital,
                                      max_positions, per_position_pct,
                                      time.perf_counter() - t_total)

        # Sort chronologically by entry_time
        all_trades.sort(key=lambda x: x[1].entry_time or datetime.min.replace(tzinfo=tz))

        # --- Phase 2: replay against shared capital pool ------------------
        if verbose:
            print(f"\n  [ Phase 2 ] Replaying {len(all_trades)} trades against "
                  f"shared capital pool …\n")

        pa = PortfolioAccount(
            initial_capital=initial_capital,
            max_positions=max_positions,
            per_position_pct=per_position_pct,
            per_position_usd=per_position_usd,
            reinvest=reinvest,
            adaptive=adaptive,
            max_per_symbol=max_per_symbol,
            use_strategy_sizing=use_strategy_sizing,
            fixed_warmup_count=fixed_warmup_count,
        )

        portfolio_trades: list[PortfolioTrade] = []
        skipped_trades:   list[SkippedTrade]   = []
        symbol_stats: dict[str, dict] = {
            sym: {"signals": 0, "active": 0, "wins": 0, "losses": 0, "skipped": 0}
            for sym in symbols
        }

        for sym, trade in all_trades:
            symbol_stats[sym]["signals"] += 1
            entry_t = trade.entry_time
            exit_t  = trade.exit_time

            # Settle any completed positions first
            pa.settle_expired(entry_t)

            # Determine invest estimate for can_open check
            sym_strategy = phase1_strategies.get(sym)
            if pa.use_strategy_sizing and sym_strategy and trade.level:
                invest_estimate = sym_strategy.invest_amount(pa.running_capital, trade.level)
            else:
                invest_estimate = pa._resolve_invest()

            # Check if we can open
            ok, reason = pa.can_open(invest_estimate, symbol=sym)
            if not ok:
                skipped_trades.append(SkippedTrade(
                    symbol=sym,
                    entry_time=entry_t,
                    exit_time=exit_t,
                    level=trade.level or "",
                    direction=trade.direction or "",
                    reason=reason,
                ))
                symbol_stats[sym]["skipped"] += 1
                if verbose:
                    et_str = entry_t.strftime('%m-%d %H:%M') if entry_t else '?'
                    print(f"  ⛔ {sym:<12} {trade.direction or '?':5} [{trade.level or '?'}] "
                          f"{et_str}  skipped: {reason}")
                continue

            cap_before = pa.running_capital
            invest, net_profit = pa.open_position(sym, trade, strategy=sym_strategy)
            cap_after = cap_before  # capital changes only on settlement

            portfolio_trades.append(PortfolioTrade(
                symbol=sym,
                original_trade=trade,
                portfolio_invest=invest,
                portfolio_profit=net_profit,
                capital_before=cap_before,
                capital_after=cap_before,  # updated after settlement
            ))

            if trade.result == "success":
                symbol_stats[sym]["wins"]   += 1
            elif trade.result == "failed":
                symbol_stats[sym]["losses"] += 1
            symbol_stats[sym]["active"] += 1

            if verbose:
                if trade.result == "success":
                    icon = "✅"
                elif trade.result == "timeout":
                    icon = "⏰"
                else:
                    icon = "❌"
                et_str = entry_t.strftime('%m-%d %H:%M') if entry_t else '?'
                ex_str = exit_t.strftime('%m-%d %H:%M') if exit_t else '?'
                hold_h = trade.holding_hours or 0
                pct_str = f"{net_profit/invest*100:+.1f}%" if invest else "?"
                print(f"  {icon} {sym:<12} {trade.direction or '?':5} [{trade.level or '?':6}] "
                      f"{et_str} → {ex_str} ({hold_h:>3}h)  "
                      f"invest=${invest:,.0f}  pnl=${net_profit:+,.0f} ({pct_str})  "
                      f"cap=${cap_before:,.0f}")

        # Settle any remaining open positions at end
        pa.settle_expired(end)
        # Close any still-open (pending) slots at end value
        for slot in pa._open_slots:
            # pending trades: count as still running, include partial
            pa._settled_pnl += slot["pending_pnl"]
        pa._open_slots = []

        # --- Build result --------------------------------------------------
        wins   = [pt for pt in portfolio_trades if pt.original_trade.result == "success"]
        losses = [pt for pt in portfolio_trades if pt.original_trade.result == "failed"]
        total_active = len(portfolio_trades)
        wr = len(wins) / total_active if total_active else 0.0

        # Sharpe on per-trade pnl %
        trade_returns = [
            pt.portfolio_profit / pt.portfolio_invest * 100
            for pt in portfolio_trades
            if pt.portfolio_invest > 0
        ]
        if len(trade_returns) > 1:
            mean_r = sum(trade_returns) / len(trade_returns)
            std_r  = statistics.stdev(trade_returns)
            sharpe = mean_r / std_r if std_r > 0 else 0.0
        else:
            sharpe = 0.0

        # Capital utilization: fraction of time slots busy
        total_hours     = (end - start).total_seconds() / 3600
        deployed_hours  = sum(
            (pt.original_trade.holding_hours or 0) for pt in portfolio_trades
        )
        cap_util = deployed_hours / (total_hours * max_positions) * 100 if total_hours > 0 else 0.0

        # Per-symbol summaries
        per_symbol: dict[str, SymbolSummary] = {}
        for sym in symbols:
            ss    = symbol_stats[sym]
            active= ss["active"]
            wins_ = ss["wins"]
            sym_wr = wins_ / active if active else 0.0
            # Contribution = sum of net profits for this symbol
            sym_profit = sum(
                pt.portfolio_profit for pt in portfolio_trades
                if pt.symbol == sym
            )
            sym_ret = sym_profit / initial_capital * 100
            per_symbol[sym] = SymbolSummary(
                symbol=sym,
                total_signals=ss["signals"],
                active=active,
                wins=wins_,
                losses=ss["losses"],
                skipped=ss["skipped"],
                win_rate=sym_wr,
                total_return_pct=sym_ret,
            )

        skip_max = sum(1 for s in skipped_trades if s.reason == "max_positions")
        skip_cap = sum(1 for s in skipped_trades if s.reason == "insufficient_capital")
        final_cap = pa.running_capital

        result = PortfolioResult(
            symbols=symbols,
            start=str(start.date()),
            end=str(end.date()),
            initial_capital=initial_capital,
            final_capital=final_cap,
            total_return_pct=(final_cap / initial_capital - 1) * 100,
            max_positions_param=max_positions,
            per_position_pct=per_position_pct,
            total_signals=len(all_trades),
            total_active=total_active,
            total_wins=len(wins),
            total_losses=len(losses),
            total_skipped=len(skipped_trades),
            skip_max_positions=skip_max,
            skip_insufficient_cap=skip_cap,
            win_rate=wr,
            peak_concurrent_positions=pa.max_concurrent(),
            avg_concurrent_positions=round(pa.avg_concurrent(), 2),
            capital_utilization_pct=round(cap_util, 1),
            portfolio_max_dd_pct=round(pa.max_drawdown_pct(), 2),
            portfolio_sharpe=round(sharpe, 3),
            total_fees_pct=round(pa.total_fees_pct, 3),
            equity_curve=pa.equity_curve,
            portfolio_trades=portfolio_trades,
            skipped_trades=skipped_trades,
            per_symbol=per_symbol,
            elapsed_s=time.perf_counter() - t_total,
        )

        if verbose:
            result.print_summary()

        return result

    def _empty_result(
        self, symbols, start, end, capital, max_pos, per_pos_pct, elapsed
    ) -> PortfolioResult:
        return PortfolioResult(
            symbols=symbols, start=str(start.date()), end=str(end.date()),
            initial_capital=capital, final_capital=capital,
            total_return_pct=0.0, max_positions_param=max_pos,
            per_position_pct=per_pos_pct,
            total_signals=0, total_active=0, total_wins=0, total_losses=0,
            total_skipped=0, skip_max_positions=0, skip_insufficient_cap=0,
            win_rate=0.0, peak_concurrent_positions=0,
            avg_concurrent_positions=0.0, capital_utilization_pct=0.0,
            portfolio_max_dd_pct=0.0, portfolio_sharpe=0.0,
            total_fees_pct=0.0, elapsed_s=elapsed,
        )


# ---------------------------------------------------------------------------
# Portfolio Optimizer — grid search over portfolio-level parameters
# ---------------------------------------------------------------------------

@dataclass
class OptResult:
    """One row in the portfolio parameter grid search output."""
    rank: int
    max_positions: int
    per_position_pct: float
    sizing_mode: str          # "fixed" | "adaptive" | "compound"
    total_return_pct: float
    sharpe: float
    max_dd_pct: float
    win_rate: float
    total_active: int
    total_skipped: int
    cap_util_pct: float


class PortfolioOptimizer:
    """Grid-search over portfolio-level parameters (max_positions × per_position_pct × sizing_mode).

    Runs Phase 1 (individual symbol backtests) only ONCE, then replays Phase 2
    for each parameter combination — making the grid search very fast.

    Example::

        from backend.backtest.engine_v2.portfolio_backtest import PortfolioOptimizer

        opt = PortfolioOptimizer()
        results = opt.optimize(
            symbols=["ETHUSDT","SOLUSDT","BTCUSDT","BNBUSDT","XRPUSDT"],
            start="2022-01-01",
            end="2026-02-19",
            initial_capital=10_000,
            max_positions_grid=[2, 3, 4, 5],
            per_position_pct_grid=[0.10, 0.15, 0.20, 0.25],
            sizing_modes=["fixed", "adaptive"],
            sort_by="sharpe",
        )
        opt.print_results(results)
    """

    def optimize(
        self,
        symbols: list[str],
        start: str | datetime,
        end: str | datetime | None = None,
        initial_capital: float = 10_000.0,
        max_positions_grid: list[int] | None = None,
        per_position_pct_grid: list[float] | None = None,
        sizing_modes: list[str] | None = None,
        cfg_overrides: Optional[dict[str, CoinConfig]] = None,
        sort_by: str = "sharpe",     # "sharpe" | "total_return" | "max_dd"
        verbose: bool = True,
    ) -> list[OptResult]:
        import itertools
        tz = timezone.utc
        t0 = time.perf_counter()

        if isinstance(start, str):
            start = datetime.fromisoformat(start).replace(tzinfo=tz)
        if end is None:
            end = datetime.now(tz=tz)
        elif isinstance(end, str):
            end = datetime.fromisoformat(end).replace(tzinfo=tz)

        max_positions_grid   = max_positions_grid   or [2, 3, 4, 5]
        per_position_pct_grid = per_position_pct_grid or [0.10, 0.15, 0.20, 0.25]
        sizing_modes         = sizing_modes         or ["fixed", "adaptive"]

        total_combos = len(max_positions_grid) * len(per_position_pct_grid) * len(sizing_modes)

        # ── Phase 1: collect trade schedules once ────────────────────────────
        if verbose:
            print(f"\n{'='*64}")
            print(f"  🔍 Portfolio Optimizer — {len(symbols)} symbols")
            print(f"  Period   : {start.date()} → {end.date()}")
            print(f"  Capital  : ${initial_capital:,.2f}")
            print(f"  Grid     : {len(max_positions_grid)} max_pos × "
                  f"{len(per_position_pct_grid)} pct × "
                  f"{len(sizing_modes)} modes = {total_combos} combos")
            print(f"{'='*64}")
            print("\n  [ Phase 1 ] Collecting trade schedules (runs once) …\n")

        cfg_overrides = cfg_overrides or {}
        db = get_postgres_db()
        db.connect()
        feed = DataFeed(db)

        all_trades: list[tuple[str, "AmplitudeTrade"]] = []
        for sym in symbols:
            cfg = cfg_overrides.get(sym, get_config(sym))
            trades = _collect_symbol_trades(sym, cfg, start, end, feed)
            all_trades.extend((sym, t) for t in trades)
            if verbose:
                closed = [t for t in trades if t.result in ("success", "failed")]
                print(f"  {sym:<12} → {len(trades)} trades  "
                      f"(closed:{len(closed)}  pending:{len(trades)-len(closed)})")

        db.close()

        if not all_trades:
            if verbose:
                print("\n  ⚠️  No trades generated — cannot optimize.")
            return []

        all_trades.sort(key=lambda x: x[1].entry_time or datetime.min.replace(tzinfo=tz))
        total_hours = (end - start).total_seconds() / 3600

        if verbose:
            print(f"\n  [ Phase 2 ] Replaying {len(all_trades)} trades × "
                  f"{total_combos} parameter combos …\n")

        # ── Phase 2: replay each combo ───────────────────────────────────────
        raw_results: list[OptResult] = []
        idx = 0

        for max_pos, pct, mode in itertools.product(
            max_positions_grid, per_position_pct_grid, sizing_modes
        ):
            idx += 1
            adaptive = (mode == "adaptive")
            reinvest = (mode == "compound")

            pa = PortfolioAccount(
                initial_capital=initial_capital,
                max_positions=max_pos,
                per_position_pct=pct,
                reinvest=reinvest,
                adaptive=adaptive,
            )

            port_trades: list[PortfolioTrade] = []
            skipped = 0

            for sym, trade in all_trades:
                entry_t = trade.entry_time
                pa.settle_expired(entry_t)
                invest_est = pa._resolve_invest()
                ok, _ = pa.can_open(invest_est, symbol=sym)
                if not ok:
                    skipped += 1
                    continue

                invest, net_profit = pa.open_position(sym, trade, strategy=None)
                port_trades.append(PortfolioTrade(
                    symbol=sym, original_trade=trade,
                    portfolio_invest=invest, portfolio_profit=net_profit,
                    capital_before=pa.running_capital,
                    capital_after=pa.running_capital,
                ))
                if trade.result == "success":
                    pass

            # Settle remaining
            pa.settle_expired(end)
            for slot in pa._open_slots:
                pa._settled_pnl += slot["pending_pnl"]
            pa._open_slots = []

            wins   = sum(1 for pt in port_trades if pt.original_trade.result == "success")
            active = len(port_trades)
            wr     = wins / active if active else 0.0

            trade_rets = [
                pt.portfolio_profit / pt.portfolio_invest * 100
                for pt in port_trades if pt.portfolio_invest > 0
            ]
            if len(trade_rets) > 1:
                mean_r = sum(trade_rets) / len(trade_rets)
                std_r  = statistics.stdev(trade_rets)
                sharpe = round(mean_r / std_r, 3) if std_r > 0 else 0.0
            else:
                sharpe = 0.0

            deployed_h = sum(
                (pt.original_trade.holding_hours or 0) for pt in port_trades
            )
            cap_util = deployed_h / (total_hours * max_pos) * 100 if total_hours > 0 else 0.0
            ret_pct = (pa.running_capital / initial_capital - 1) * 100

            raw_results.append(OptResult(
                rank=0,
                max_positions=max_pos,
                per_position_pct=pct,
                sizing_mode=mode,
                total_return_pct=round(ret_pct, 2),
                sharpe=sharpe,
                max_dd_pct=round(pa.max_drawdown_pct(), 2),
                win_rate=round(wr * 100, 1),
                total_active=active,
                total_skipped=skipped,
                cap_util_pct=round(cap_util, 1),
            ))

            if verbose:
                print(f"  [{idx:>3}/{total_combos}] "
                      f"maxPos={max_pos}  pct={pct*100:.0f}%  mode={mode:<8}  "
                      f"ret={ret_pct:>+8.1f}%  sharpe={sharpe:>6.3f}  "
                      f"dd=-{pa.max_drawdown_pct():.1f}%  "
                      f"skip={skipped}  ✅")

        # ── Rank and sort ────────────────────────────────────────────────────
        if sort_by == "total_return":
            raw_results.sort(key=lambda x: x.total_return_pct, reverse=True)
        elif sort_by == "max_dd":
            raw_results.sort(key=lambda x: x.max_dd_pct)
        else:  # default: sharpe
            raw_results.sort(key=lambda x: x.sharpe, reverse=True)

        for i, r in enumerate(raw_results, 1):
            r.rank = i

        elapsed = time.perf_counter() - t0
        if verbose:
            self.print_results(raw_results, sort_by=sort_by)
            print(f"\n  ⏱️  Total elapsed: {elapsed:.1f}s\n")

        return raw_results

    @staticmethod
    def print_results(
        results: list[OptResult],
        top_n: int = 10,
        sort_by: str = "sharpe",
    ) -> None:
        """Print a ranked table of optimization results."""
        _sep = "─" * 78
        sort_emoji = {"sharpe": "📐", "total_return": "📈", "max_dd": "🛡️"}.get(sort_by, "📊")
        print(f"\n{'='*78}")
        print(f"  {sort_emoji} Portfolio Optimizer Results  (sorted by {sort_by},  top {top_n})")
        print(f"{'='*78}")
        print(f"  {'Rank':>4}  {'MaxPos':>6}  {'Pct':>5}  {'Mode':<9}  "
              f"{'Return%':>8}  {'Sharpe':>7}  {'MaxDD%':>7}  {'WR%':>5}  "
              f"{'Active':>6}  {'Skip':>5}  {'Util%':>5}")
        print(f"  {_sep}")
        for r in results[:top_n]:
            star = "★ " if r.rank == 1 else "  "
            print(f"  {star}{r.rank:>3}  {r.max_positions:>6}  "
                  f"{r.per_position_pct*100:>4.0f}%  {r.sizing_mode:<9}  "
                  f"{r.total_return_pct:>+8.1f}%  {r.sharpe:>7.3f}  "
                  f"-{r.max_dd_pct:>6.1f}%  {r.win_rate:>5.1f}%  "
                  f"{r.total_active:>6}  {r.total_skipped:>5}  {r.cap_util_pct:>4.1f}%")
        print(f"{'='*78}")
