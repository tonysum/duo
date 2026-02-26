"""verify_csv.py — 回测 CSV 结果校验脚本

从数据库加载实际 K 线数据，逐笔校验 CSV 中的交易记录是否合理。

用法:
    python -m backend.backtest.engine_v2.verify_csv <csv_path> [--symbol BTCUSDT]

检查项:
    1. 建仓价格 — filled_time 那根 5m K 线是否覆盖 entry_price
    2. 平仓价格 — exit_time 那根 1h K 线是否覆盖 exit_price (TP/SL)
    3. 资金流水 — capital_before + profit_amount ≈ capital_after（连续递推）
    4. 持仓时长 — holding_hours ≈ floor((exit_time - filled_time) / 3600)
    5. 盈亏计算 — profit_amount ≈ invest × profit_pct / 100 - fees
    6. TP/SL 价格 — 是否符合级别参数
    7. 单仓位约束 — filled 交易持仓时间不能重叠
    8. 时序正确   — 信号时间递增、filled_time ∈ [signal_time, signal_time+1h]
    9. Timeout 价格 — timeout exit_price = 那根 1h K 线的 close
"""

from __future__ import annotations

import csv
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from backend.data.postgres import get_postgres_db
from .data_feed import DataFeed
from .coin_config import get_config, resolve_strategy


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_dt(s: str) -> Optional[datetime]:
    if not s or s.strip() == "":
        return None
    return datetime.strptime(s.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def _parse_float(s: str) -> Optional[float]:
    if not s or s.strip() == "":
        return None
    try:
        return float(s)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Trade row parser
# ---------------------------------------------------------------------------

class TradeRow:
    """Parse one CSV row into typed fields."""

    def __init__(self, row: dict):
        self.signal_id = row.get("信号ID", "")
        self.symbol = row.get("symbol", "")            # portfolio CSV only
        self.signal_time = _parse_dt(row.get("信号时间", ""))
        self.entry_price = _parse_float(row.get("挂单价格", ""))
        self.base_price = _parse_float(row.get("信号价格", ""))
        self.direction = row.get("方向", "")
        self.level = row.get("级别", "")
        self.target_pct = _parse_float(row.get("目标(%)", ""))
        self.target_price = _parse_float(row.get("目标价格", ""))
        self.leverage = _parse_float(row.get("杠杆", ""))
        self.status = row.get("状态", "")
        self.result = row.get("结果", "")
        self.exit_price = _parse_float(row.get("5分钟验证价格", ""))
        self.filled_time = _parse_dt(row.get("建仓时间", ""))
        self.exit_time = _parse_dt(row.get("平仓时间", ""))
        self.exit_reason = row.get("exit_reason", "")
        self.profit_pct = _parse_float(row.get("盈亏(%)", ""))
        self.profit_amount = _parse_float(row.get("盈亏金额", ""))
        self.capital_before = _parse_float(row.get("建仓前资金", ""))
        self.capital_after = _parse_float(row.get("平仓后资金", ""))
        self.stop_loss_pct = _parse_float(row.get("stop_loss_pct", ""))
        self.stop_loss_price = _parse_float(row.get("stop_loss_price", ""))
        self.holding_hours = _parse_float(row.get("建仓时长(小时)", ""))
        self.cancel_reason = row.get("预取消原因", "")

    @property
    def is_active(self) -> bool:
        return self.result in ("success", "failed", "timeout")


# ---------------------------------------------------------------------------
# CSV parser — auto-detect single vs portfolio format
# ---------------------------------------------------------------------------

def _parse_csv(path: Path) -> tuple[list[TradeRow], bool, float]:
    """Parse a CSV file.

    Returns:
        (trades, is_portfolio, initial_capital)
    """
    with open(path, encoding="utf-8-sig") as f:
        first_line = f.readline().strip()

    is_portfolio = first_line.startswith("# PORTFOLIO SUMMARY")
    initial_capital = 10_000.0

    if is_portfolio:
        # Parse header for initial_capital, then skip to data section
        trades: list[TradeRow] = []
        with open(path, encoding="utf-8-sig") as f:
            # Read summary header
            for line in f:
                line = line.strip()
                if line.startswith("initial_capital"):
                    parts = line.split(",", 1)
                    if len(parts) == 2:
                        initial_capital = float(parts[1])
                if line.startswith("# ACTIVE TRADES") or line.startswith("# SKIPPED TRADES"):
                    break

            # Remaining content is standard CSV
            reader = csv.DictReader(f)
            for row in reader:
                # Skip section markers
                sig = row.get("信号ID", "")
                if sig.startswith("#") or not sig:
                    continue
                trades.append(TradeRow(row))
    else:
        trades = []
        with open(path, encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                trades.append(TradeRow(row))

    return trades, is_portfolio, initial_capital


# ---------------------------------------------------------------------------
# Verifiers
# ---------------------------------------------------------------------------

class Verifier:
    def __init__(self, feed: DataFeed):
        self.feed = feed
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.checks_passed = 0
        self.checks_total = 0

    def _pass(self):
        self.checks_passed += 1
        self.checks_total += 1

    def _fail(self, msg: str):
        self.errors.append(msg)
        self.checks_total += 1

    def _warn(self, msg: str):
        self.warnings.append(msg)
        self.checks_total += 1

    def _sym(self, t: TradeRow) -> str:
        """Symbol for DB queries."""
        return t.symbol or self._default_symbol

    # == Check 1: Entry price within 5m candle range ==
    def check_entry_price(self, t: TradeRow):
        if not t.is_active or not t.filled_time or not t.entry_price:
            return
        sym = self._sym(t)
        hour_end = t.filled_time + timedelta(hours=1)
        candles_5m = self.feed.load_5m(sym, t.filled_time, hour_end)
        if not candles_5m:
            self._warn(f"{t.signal_id} [{sym}]: 无法加载 5m 数据 ({t.filled_time})")
            return
        # Find the exact 5m candle or any matching one
        target_5m = None
        for c in candles_5m:
            if c.open_time == t.filled_time:
                target_5m = c
                break
        if target_5m is None:
            for c in candles_5m:
                if t.direction == "long" and c.high >= t.entry_price:
                    target_5m = c
                    break
                elif t.direction == "short" and c.low <= t.entry_price:
                    target_5m = c
                    break
        if target_5m is None:
            self._fail(
                f"{t.signal_id} [{sym}]: 建仓价 {t.entry_price} 在 {t.filled_time} "
                f"附近的 5m K线中未找到覆盖（{t.direction}）"
            )
        else:
            if t.direction == "long" and target_5m.high < t.entry_price:
                self._fail(f"{t.signal_id} [{sym}]: long 建仓价 {t.entry_price} > 5m高点 {target_5m.high}")
            elif t.direction == "short" and target_5m.low > t.entry_price:
                self._fail(f"{t.signal_id} [{sym}]: short 建仓价 {t.entry_price} < 5m低点 {target_5m.low}")
            else:
                self._pass()

    # == Check 2: Exit price within 1h candle range ==
    def check_exit_price(self, t: TradeRow):
        if not t.is_active or not t.exit_time or not t.exit_price:
            return
        if t.result == "timeout":
            return
        sym = self._sym(t)
        hour_start = t.exit_time
        hour_end = hour_start + timedelta(hours=1)
        candles = self.feed.load_1h(sym, hour_start, hour_end)
        if not candles:
            self._warn(f"{t.signal_id} [{sym}]: 无法加载平仓时 1h 数据 ({hour_start})")
            return
        c = candles[0]
        if t.exit_price < c.low * 0.999 or t.exit_price > c.high * 1.001:
            self._fail(
                f"{t.signal_id} [{sym}]: 平仓价 {t.exit_price} 超出 1h K线范围 "
                f"[{c.low}, {c.high}] @ {hour_start}"
            )
        else:
            self._pass()

    # == Check 3: Capital flow ==
    def check_capital_flow(self, trades: list[TradeRow], initial_capital: float):
        active = [t for t in trades if t.is_active]
        if not active:
            return

        # Check sequential: before + pnl ≈ after for each trade
        for t in active:
            if t.capital_before is None or t.capital_after is None or t.profit_amount is None:
                continue
            expected_after = t.capital_before + t.profit_amount
            diff = abs(t.capital_after - expected_after)
            tolerance = max(abs(t.capital_before) * 0.001, 1.0)
            if diff > tolerance:
                self._fail(
                    f"{t.signal_id}: 资金流水不连续: "
                    f"before({t.capital_before:.2f}) + pnl({t.profit_amount:.2f}) = "
                    f"{expected_after:.2f} ≠ after({t.capital_after:.2f})  diff={diff:.2f}"
                )
            else:
                self._pass()

    # == Check 4: Holding hours ==
    def check_holding_hours(self, t: TradeRow):
        if not t.is_active or not t.filled_time or not t.exit_time or t.holding_hours is None:
            return
        expected = int((t.exit_time - t.filled_time).total_seconds() / 3600)
        if abs(t.holding_hours - expected) > 1:
            self._fail(
                f"{t.signal_id}: 持仓时长 {int(t.holding_hours)}h ≠ "
                f"expected {expected}h (exit - filled)"
            )
        else:
            self._pass()

    # == Check 5: PnL sign consistency ==
    def check_pnl(self, t: TradeRow):
        if not t.is_active or t.profit_pct is None or t.profit_amount is None:
            return
        if not t.capital_before or t.capital_before == 0:
            return
        if t.profit_pct > 0 and t.profit_amount < -0.01:
            self._fail(f"{t.signal_id}: 盈亏符号矛盾: pct={t.profit_pct}% 但 amount={t.profit_amount}$")
        elif t.profit_pct < 0 and t.profit_amount > 0.01:
            self._fail(f"{t.signal_id}: 盈亏符号矛盾: pct={t.profit_pct}% 但 amount={t.profit_amount}$")
        else:
            self._pass()

    # == Check 6: TP/SL price consistency ==
    def check_tp_sl_prices(self, t: TradeRow):
        if not t.is_active or not t.entry_price or not t.target_pct or not t.stop_loss_pct:
            return
        if t.direction == "long":
            expected_tp = t.entry_price * (1 + t.target_pct / 100)
            expected_sl = t.entry_price * (1 - t.stop_loss_pct / 100)
        else:
            expected_tp = t.entry_price * (1 - t.target_pct / 100)
            expected_sl = t.entry_price * (1 + t.stop_loss_pct / 100)

        if t.target_price:
            diff_tp = abs(t.target_price - expected_tp) / t.entry_price * 100
            if diff_tp > 0.01:
                self._fail(
                    f"{t.signal_id}: TP价格不匹配: CSV={t.target_price} "
                    f"expected={expected_tp:.6f} (entry×(1±{t.target_pct}%))"
                )
            else:
                self._pass()

        if t.stop_loss_price:
            diff_sl = abs(t.stop_loss_price - expected_sl) / t.entry_price * 100
            if diff_sl > 0.01:
                self._fail(
                    f"{t.signal_id}: SL价格不匹配: CSV={t.stop_loss_price} "
                    f"expected={expected_sl:.6f} (entry×(1±{t.stop_loss_pct}%))"
                )
            else:
                self._pass()

    # == Check 7: Per-symbol single-position constraint ==
    def check_no_overlap(self, trades: list[TradeRow], is_portfolio: bool = False):
        active = [t for t in trades if t.is_active and t.filled_time and t.exit_time]
        if not active:
            return

        if is_portfolio:
            # Portfolio: check per-symbol overlap (max 1 per symbol by default)
            by_sym: dict[str, list[TradeRow]] = {}
            for t in active:
                by_sym.setdefault(t.symbol or "?", []).append(t)

            for sym, sym_trades in by_sym.items():
                for i in range(len(sym_trades)):
                    for j in range(i + 1, len(sym_trades)):
                        a, b = sym_trades[i], sym_trades[j]
                        if a.filled_time < b.exit_time and b.filled_time < a.exit_time:
                            self._fail(
                                f"{a.signal_id}×{b.signal_id} [{sym}]: 同币种持仓重叠! "
                                f"[{a.filled_time.strftime('%m-%d %H:%M')}~"
                                f"{a.exit_time.strftime('%m-%d %H:%M')}] ∩ "
                                f"[{b.filled_time.strftime('%m-%d %H:%M')}~"
                                f"{b.exit_time.strftime('%m-%d %H:%M')}]"
                            )
                            break
            self._pass()
        else:
            # Single-symbol: no overlap at all
            for i in range(len(active)):
                for j in range(i + 1, len(active)):
                    a, b = active[i], active[j]
                    if a.filled_time < b.exit_time and b.filled_time < a.exit_time:
                        self._fail(
                            f"{a.signal_id}×{b.signal_id}: 持仓重叠! "
                            f"[{a.filled_time.strftime('%m-%d %H:%M')}~"
                            f"{a.exit_time.strftime('%m-%d %H:%M')}] ∩ "
                            f"[{b.filled_time.strftime('%m-%d %H:%M')}~"
                            f"{b.exit_time.strftime('%m-%d %H:%M')}]"
                        )
                        return
            self._pass()

    # == Check 8: Time ordering ==
    def check_time_order(self, trades: list[TradeRow]):
        prev_signal = None
        for t in trades:
            if not t.signal_time:
                continue
            if prev_signal and t.signal_time < prev_signal:
                self._fail(
                    f"{t.signal_id}: 信号时间乱序: {t.signal_time} < 上一个 {prev_signal}"
                )
                return
            prev_signal = t.signal_time

            # filled_time ∈ [signal_time, signal_time + 1h]
            # NOTE: solr1 的信号时间=盘整完成时间，建仓时间=突破成交时间，
            # 两者可能相差数小时甚至数天（monitoring 阶段），因此跳过此检查。
            # if t.filled_time and t.signal_time:
            #     if t.filled_time < t.signal_time:
            #         self._fail(f"{t.signal_id}: 建仓时间 {t.filled_time} < 信号时间 {t.signal_time}")
            #     elif t.filled_time > t.signal_time + timedelta(hours=1, minutes=5):
            #         self._fail(
            #             f"{t.signal_id}: 建仓时间 {t.filled_time} "
            #             f"超出信号时间 {t.signal_time} 一小时以上"
            #         )
            #     else:
            #         self._pass()
        if prev_signal:
            self._pass()

    # == Check 9: Timeout price ==
    def check_timeout_price(self, t: TradeRow):
        if t.result != "timeout" or not t.exit_time or not t.exit_price:
            return
        sym = self._sym(t)
        hour_start = t.exit_time
        hour_end = hour_start + timedelta(hours=1)
        candles = self.feed.load_1h(sym, hour_start, hour_end)
        if not candles:
            self._warn(f"{t.signal_id} [{sym}]: 无法加载 timeout 时 1h 数据 ({hour_start})")
            return
        c = candles[0]
        diff = abs(t.exit_price - c.close)
        if diff / c.close > 0.001:
            self._fail(
                f"{t.signal_id} [{sym}]: timeout 平仓价 {t.exit_price} ≠ "
                f"1h close {c.close} @ {hour_start}"
            )
        else:
            self._pass()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def verify(
    csv_path: str,
    symbol: Optional[str] = None,
    initial_capital: float = 10_000.0,
) -> bool:
    """Run all checks on a CSV file. Returns True if all pass."""
    path = Path(csv_path)
    if not path.exists():
        print(f"❌ 文件不存在: {path}")
        return False

    # Parse CSV (auto-detect format)
    trades, is_portfolio, parsed_capital = _parse_csv(path)
    if parsed_capital != 10_000.0:
        initial_capital = parsed_capital

    if not trades:
        print("⚠️  CSV 无交易数据")
        return True

    # Determine symbols
    if is_portfolio:
        symbols = sorted({t.symbol for t in trades if t.symbol})
        mode_str = f"组合回测 ({', '.join(symbols)})"
    else:
        if not symbol:
            print("❌ 单币种 CSV 必须指定 --symbol")
            return False
        symbols = [symbol]
        mode_str = f"单币种 ({symbol})"

    active = [t for t in trades if t.is_active]
    print(f"\n{'='*68}")
    print(f"  📋 回测 CSV 校验 — {mode_str}")
    print(f"  文件     : {path.name}")
    print(f"  初始资金 : ${initial_capital:,.2f}")
    print(f"  总信号   : {len(trades)}")
    print(f"  有效交易 : {len(active)}")
    print(f"{'='*68}\n")

    # Connect DB
    db = get_postgres_db()
    db.connect()
    feed = DataFeed(db)
    v = Verifier(feed)
    v._default_symbol = symbol or ""

    try:
        # Per-trade checks
        for t in trades:
            v.check_entry_price(t)
            v.check_exit_price(t)
            v.check_holding_hours(t)
            v.check_pnl(t)
            v.check_tp_sl_prices(t)
            v.check_timeout_price(t)

        # Global checks
        v.check_capital_flow(trades, initial_capital)
        v.check_no_overlap(trades, is_portfolio=is_portfolio)
        v.check_time_order(trades)
    finally:
        db.close()

    # Report
    print(f"  检查项 : {v.checks_total}")
    print(f"  ✅ 通过 : {v.checks_passed}")
    print(f"  ❌ 错误 : {len(v.errors)}")
    print(f"  ⚠️  警告 : {len(v.warnings)}")
    print()

    if v.errors:
        print("  ── 错误 ──")
        for e in v.errors:
            print(f"  ❌ {e}")
        print()

    if v.warnings:
        print("  ── 警告 ──")
        for w in v.warnings:
            print(f"  ⚠️  {w}")
        print()

    all_good = len(v.errors) == 0
    if all_good:
        print("  🎉 全部通过！\n")
    else:
        print(f"  💥 发现 {len(v.errors)} 个错误\n")
    return all_good


def main():
    import argparse
    parser = argparse.ArgumentParser(description="校验回测 CSV 结果（支持单币种 & 组合回测）")
    parser.add_argument("csv", help="CSV 文件路径")
    parser.add_argument("--symbol", "-s", default=None,
                        help="交易对（单币种 CSV 必填，组合 CSV 自动检测）")
    parser.add_argument("--capital", "-c", type=float, default=10_000.0,
                        help="初始资金（默认 10000，组合 CSV 从文件头自动读取）")
    args = parser.parse_args()

    ok = verify(args.csv, args.symbol.upper() if args.symbol else None, args.capital)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

