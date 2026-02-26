"""verify_dsx.py — 三币同仓回测 CSV 校验脚本

对 DSX 格式的回测 CSV 进行全面校验，包括：
  1.  建仓价格 vs 5m K线范围
  2.  平仓价格 vs 5m K线范围
  3.  时间逻辑 (平仓 > 建仓 >= 信号)
  4.  方向一致性 (exit_reason 触发方向正确)
  5.  TP/SL 价格计算
  6.  盈亏符号
  7.  盈亏金额计算
  8.  资金流水连续性
  9.  同币种不重叠
  10. 跨币种最大持仓 (≤3)
  11. exit_reason 文本匹配
  12. 杠杆与级别一致性
  13. 盈亏真实合约验算

用法:
    python -m backend.backtest.engine_v2.verify_dsx <csv_path> [--tolerance 0.1]
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_dt(s: str) -> Optional[datetime]:
    s = (s or "").strip()
    if not s:
        return None
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def _parse_float(s: str) -> Optional[float]:
    s = (s or "").strip()
    if not s:
        return None
    try:
        return float(s.replace(",", "").replace("$", ""))
    except ValueError:
        return None


def _epoch_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


# ---------------------------------------------------------------------------
# Trade row parser — DSX format
# ---------------------------------------------------------------------------

@dataclass
class DsxTrade:
    """One parsed row from a DSX CSV."""
    row_num: int
    signal_id: str
    signal_time: Optional[datetime]
    signal_price: Optional[float]
    entry_price: Optional[float]       # 实际建仓价格
    base_price: Optional[float]        # 基准价格
    direction: str
    level: str
    target_pct: Optional[float]
    target_price: Optional[float]
    leverage: Optional[float]
    status: str
    result: str
    filled_time: Optional[datetime]    # 建仓时间
    exit_time: Optional[datetime]      # 平仓时间
    exit_price: Optional[float]        # 平仓价格
    actual_pct: Optional[float]        # 实际涨跌(%)
    exit_reason: str
    profit_pct: Optional[float]        # 盈亏(%)
    profit_amount: Optional[float]     # 盈亏金额
    balance: Optional[float]           # 余额
    stop_loss_pct: Optional[float]
    stop_loss_price: Optional[float]
    coin: str                          # 币种 (XRP, SOL, DOGE)
    capital_before: Optional[float]
    available_capital: Optional[float]
    position_size: Optional[float]
    invest_amount: Optional[float]

    @property
    def symbol(self) -> str:
        return f"{self.coin.upper()}USDT" if self.coin else ""

    @property
    def is_active(self) -> bool:
        return self.status == "filled" and self.result in ("success", "failed", "timeout")

    @property
    def label(self) -> str:
        return f"{self.signal_id} [{self.coin}]"


def _parse_row(row: dict, row_num: int) -> Optional[DsxTrade]:
    """Parse one CSV row. Returns None for summary/blank rows."""
    sig_id = row.get("信号ID", "").strip()
    if not sig_id or sig_id.startswith("===") or sig_id.endswith("统计"):
        return None
    return DsxTrade(
        row_num=row_num,
        signal_id=sig_id,
        signal_time=_parse_dt(row.get("信号时间", "")),
        signal_price=_parse_float(row.get("信号价格", "")),
        entry_price=_parse_float(row.get("实际建仓价格", "")),
        base_price=_parse_float(row.get("基准价格", "")),
        direction=row.get("方向", "").strip(),
        level=row.get("级别", "").strip(),
        target_pct=_parse_float(row.get("目标(%)", "")),
        target_price=_parse_float(row.get("目标价格", "")),
        leverage=_parse_float(row.get("杠杆", "")),
        status=row.get("状态", "").strip(),
        result=row.get("结果", "").strip(),
        filled_time=_parse_dt(row.get("建仓时间", "")),
        exit_time=_parse_dt(row.get("平仓时间", "")),
        exit_price=_parse_float(row.get("平仓价格", "")),
        actual_pct=_parse_float(row.get("实际涨跌(%)", "")),
        exit_reason=row.get("exit_reason", "").strip(),
        profit_pct=_parse_float(row.get("盈亏(%)", "")),
        profit_amount=_parse_float(row.get("盈亏金额", "")),
        balance=_parse_float(row.get("余额", "")),
        stop_loss_pct=_parse_float(row.get("stop_loss_pct", "")),
        stop_loss_price=_parse_float(row.get("stop_loss_price", "")),
        coin=row.get("币种", row.get("_coin", "")).strip(),
        capital_before=_parse_float(row.get("capital_before", "")),
        available_capital=_parse_float(row.get("available_capital", "")),
        position_size=_parse_float(row.get("position_size", "")),
        invest_amount=_parse_float(row.get("invest_amount", "")),
    )


def _load_csv(path: str) -> list[DsxTrade]:
    trades: list[DsxTrade] = []
    with open(path, encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader, 2):  # row 1 is header
            t = _parse_row(row, i)
            if t is not None:
                trades.append(t)
    return trades


# ---------------------------------------------------------------------------
# Verifier
# ---------------------------------------------------------------------------

class DsxVerifier:
    """Runs all 12 check items and collects results."""

    def __init__(self, db_conn=None, tolerance_pct: float = 0.1):
        self._conn = db_conn
        self._tol = tolerance_pct
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.passed = 0
        self.total = 0

    def _pass(self):
        self.passed += 1
        self.total += 1

    def _fail(self, msg: str):
        self.errors.append(msg)
        self.total += 1

    def _warn(self, msg: str):
        self.warnings.append(msg)
        self.total += 1

    # -- DB helpers --------------------------------------------------------

    def _get_5m_candle(self, symbol: str, dt: datetime):
        """Fetch the 5m candle that contains *dt*."""
        if self._conn is None:
            return None
        table = f"K5m{symbol}"
        m5 = (dt.minute // 5) * 5
        candle_start = dt.replace(minute=m5, second=0, microsecond=0)
        epoch = _epoch_ms(candle_start)
        try:
            cur = self._conn.cursor()
            cur.execute(
                f'SELECT high, low FROM "{table}" WHERE open_time = %s',
                (epoch,),
            )
            row = cur.fetchone()
            cur.close()
            if row:
                return float(row[0]), float(row[1])
        except Exception as e:
            self._warn(f"DB query failed for {symbol} @ {dt}: {e}")
        return None

    # =====================================================================
    # Check 1: 建仓价格 vs 5m K线
    # =====================================================================
    def check_entry_price(self, t: DsxTrade):
        if not t.is_active or not t.filled_time or not t.entry_price:
            return
        candle = self._get_5m_candle(t.symbol, t.filled_time)
        if candle is None:
            self._warn(f"{t.label}: 无法加载建仓时 5m 数据 ({t.filled_time})")
            return
        high, low = candle
        tol = low * self._tol / 100
        if t.entry_price < low - tol or t.entry_price > high + tol:
            pct_off = (
                (low - t.entry_price) / low * 100 if t.entry_price < low
                else (t.entry_price - high) / high * 100
            )
            self._fail(
                f"{t.label}: 建仓价 {t.entry_price} 超出 5m 范围 "
                f"[{low}, {high}] @ {t.filled_time.strftime('%m-%d %H:%M')}  "
                f"偏差 {pct_off:.3f}%"
            )
        else:
            self._pass()

    # =====================================================================
    # Check 2: 平仓价格 vs 5m K线
    # =====================================================================
    def check_exit_price(self, t: DsxTrade):
        if not t.is_active or not t.exit_time or not t.exit_price:
            return
        candle = self._get_5m_candle(t.symbol, t.exit_time)
        if candle is None:
            self._warn(f"{t.label}: 无法加载平仓时 5m 数据 ({t.exit_time})")
            return
        high, low = candle
        tol = low * self._tol / 100
        if t.exit_price < low - tol or t.exit_price > high + tol:
            pct_off = (
                (low - t.exit_price) / low * 100 if t.exit_price < low
                else (t.exit_price - high) / high * 100
            )
            self._fail(
                f"{t.label}: 平仓价 {t.exit_price} 超出 5m 范围 "
                f"[{low}, {high}] @ {t.exit_time.strftime('%m-%d %H:%M')}  "
                f"偏差 {pct_off:.3f}%"
            )
        else:
            self._pass()

    # =====================================================================
    # Check 3: 时间逻辑
    # =====================================================================
    def check_time_logic(self, t: DsxTrade):
        if not t.is_active:
            return
        if t.exit_time and t.filled_time:
            if t.exit_time < t.filled_time:
                self._fail(
                    f"{t.label}: 平仓时间 {t.exit_time} < 建仓时间 {t.filled_time}"
                )
            else:
                self._pass()
        if t.filled_time and t.signal_time:
            if t.filled_time < t.signal_time:
                self._fail(
                    f"{t.label}: 建仓时间 {t.filled_time} < 信号时间 {t.signal_time}"
                )
            else:
                self._pass()

    # =====================================================================
    # Check 4: 方向一致性 (exit_reason vs direction)
    # =====================================================================
    def check_direction_consistency(self, t: DsxTrade):
        if not t.is_active or not t.exit_reason:
            return
        reason = t.exit_reason
        if t.result == "success":
            if t.direction == "long" and "high=" not in reason:
                self._fail(f"{t.label}: long 止盈应触发 high, 实际: {reason}")
            elif t.direction == "short" and "low=" not in reason:
                self._fail(f"{t.label}: short 止盈应触发 low, 实际: {reason}")
            else:
                self._pass()
        elif t.result == "failed":
            if t.direction == "long" and "low=" not in reason:
                self._fail(f"{t.label}: long 止损应触发 low, 实际: {reason}")
            elif t.direction == "short" and "high=" not in reason:
                self._fail(f"{t.label}: short 止损应触发 high, 实际: {reason}")
            else:
                self._pass()

    # =====================================================================
    # Check 5: TP/SL 价格计算
    # =====================================================================
    def check_tp_sl_prices(self, t: DsxTrade):
        if not t.is_active or not t.entry_price:
            return
        # TP price — DSX uses signal_price (信号价格) as the base for TP
        if t.target_pct and t.target_price and t.signal_price:
            if t.direction == "long":
                expected_tp = t.signal_price * (1 + t.target_pct / 100)
            else:
                expected_tp = t.signal_price * (1 - t.target_pct / 100)
            diff = abs(t.target_price - expected_tp) / t.signal_price * 100
            if diff > 0.05:
                self._fail(
                    f"{t.label}: TP 价格不匹配: CSV={t.target_price:.6f}  "
                    f"expected={expected_tp:.6f} (信号价{t.signal_price}×(1±{t.target_pct}%))  "
                    f"偏差 {diff:.3f}%"
                )
            else:
                self._pass()

        # SL price
        if t.stop_loss_pct and t.stop_loss_price:
            if t.direction == "long":
                expected_sl = t.entry_price * (1 - t.stop_loss_pct / 100)
            else:
                expected_sl = t.entry_price * (1 + t.stop_loss_pct / 100)
            diff = abs(t.stop_loss_price - expected_sl) / t.entry_price * 100
            if diff > 0.05:
                self._fail(
                    f"{t.label}: SL 价格不匹配: CSV={t.stop_loss_price:.6f}  "
                    f"expected={expected_sl:.6f}  偏差 {diff:.3f}%"
                )
            else:
                self._pass()

    # =====================================================================
    # Check 6: 盈亏符号
    # =====================================================================
    def check_pnl_sign(self, t: DsxTrade):
        if not t.is_active or t.profit_pct is None or t.profit_amount is None:
            return
        if t.result == "success" and t.profit_pct <= 0:
            self._fail(f"{t.label}: 结果=success 但 盈亏(%)={t.profit_pct}")
        elif t.result == "failed" and t.profit_pct >= 0:
            self._fail(f"{t.label}: 结果=failed 但 盈亏(%)={t.profit_pct}")
        else:
            self._pass()

        # amount sign
        if t.profit_amount > 0 and t.profit_pct < 0:
            self._fail(f"{t.label}: 盈亏金额={t.profit_amount} 与 盈亏(%)={t.profit_pct} 符号矛盾")
        elif t.profit_amount < 0 and t.profit_pct > 0:
            self._fail(f"{t.label}: 盈亏金额={t.profit_amount} 与 盈亏(%)={t.profit_pct} 符号矛盾")
        else:
            self._pass()

    # =====================================================================
    # Check 7: 盈亏金额计算
    # =====================================================================
    def check_pnl_amount(self, t: DsxTrade):
        if not t.is_active or t.profit_pct is None or t.profit_amount is None:
            return
        if not t.invest_amount or t.invest_amount == 0:
            return
        expected = t.invest_amount * t.profit_pct / 100
        diff = abs(t.profit_amount - expected)
        tolerance = max(abs(t.invest_amount) * 0.01, 1.0)
        if diff > tolerance:
            self._fail(
                f"{t.label}: 盈亏金额不匹配: CSV={t.profit_amount:.2f}  "
                f"expected=invest({t.invest_amount:.2f})×{t.profit_pct}%="
                f"{expected:.2f}  diff={diff:.2f}"
            )
        else:
            self._pass()

    # =====================================================================
    # Check 8: 资金流水连续性
    # =====================================================================
    def check_capital_flow(self, trades: list[DsxTrade]):
        active = [t for t in trades if t.is_active]
        if len(active) < 2:
            return
        for i in range(1, len(active)):
            prev = active[i - 1]
            curr = active[i]
            if prev.balance is None or prev.profit_amount is None or curr.capital_before is None:
                continue
            # 上一笔的余额应该 ≈ 当前笔的 capital_before (或 available_capital)
            # 在三币同仓中，余额不一定是下一笔的 capital_before，因为可能有并发持仓
            # 所以使用宽松检查：余额应该单调变化且方向正确
            expected_balance = prev.capital_before + prev.profit_amount if prev.capital_before else None
            if expected_balance is not None and prev.balance is not None:
                diff = abs(prev.balance - expected_balance)
                tol = max(abs(expected_balance) * 0.01, 1.0)
                if diff > tol:
                    self._fail(
                        f"第{prev.row_num}行 {prev.label}: "
                        f"capital_before({prev.capital_before:.2f}) + "
                        f"盈亏金额({prev.profit_amount:.2f}) = "
                        f"{expected_balance:.2f} ≠ 余额({prev.balance:.2f})  "
                        f"diff={diff:.2f}"
                    )
                else:
                    self._pass()

    # =====================================================================
    # Check 9: 同币种不重叠
    # =====================================================================
    def check_per_coin_overlap(self, trades: list[DsxTrade]):
        active = [t for t in trades if t.is_active and t.filled_time and t.exit_time]
        by_coin: dict[str, list[DsxTrade]] = {}
        for t in active:
            by_coin.setdefault(t.coin, []).append(t)

        found_overlap = False
        for coin, coin_trades in by_coin.items():
            coin_trades.sort(key=lambda x: x.filled_time)
            for i in range(len(coin_trades)):
                for j in range(i + 1, len(coin_trades)):
                    a, b = coin_trades[i], coin_trades[j]
                    if a.filled_time < b.exit_time and b.filled_time < a.exit_time:
                        self._fail(
                            f"{a.label}×{b.label}: 同币种持仓重叠! "
                            f"[{a.filled_time.strftime('%m-%d %H:%M')}~"
                            f"{a.exit_time.strftime('%m-%d %H:%M')}] ∩ "
                            f"[{b.filled_time.strftime('%m-%d %H:%M')}~"
                            f"{b.exit_time.strftime('%m-%d %H:%M')}]"
                        )
                        found_overlap = True
        if not found_overlap:
            self._pass()

    # =====================================================================
    # Check 10: 跨币种最大持仓 (≤3)
    # =====================================================================
    def check_max_concurrent(self, trades: list[DsxTrade], max_positions: int = 3):
        active = [t for t in trades if t.is_active and t.filled_time and t.exit_time]
        if not active:
            return

        # Build timeline events
        events: list[tuple[datetime, int]] = []  # (time, +1/-1)
        for t in active:
            events.append((t.filled_time, +1))
            events.append((t.exit_time, -1))
        events.sort(key=lambda x: (x[0], x[1]))  # exits before entries at same time

        concurrent = 0
        peak = 0
        peak_time = None
        for dt, delta in events:
            concurrent += delta
            if concurrent > peak:
                peak = concurrent
                peak_time = dt

        if peak > max_positions:
            self._fail(
                f"跨币种最大同时持仓 {peak} 超过上限 {max_positions}  "
                f"(@ {peak_time.strftime('%m-%d %H:%M') if peak_time else '?'})"
            )
        else:
            self._pass()

    # =====================================================================
    # Check 11: exit_reason 文本匹配
    # =====================================================================
    def check_exit_reason(self, t: DsxTrade):
        if not t.is_active or not t.exit_reason:
            return
        reason = t.exit_reason
        if t.result == "success":
            if "止盈" not in reason:
                self._fail(f"{t.label}: 结果=success 但 exit_reason 无 '止盈': {reason}")
            else:
                self._pass()
        elif t.result == "failed":
            if "止损" not in reason:
                self._fail(f"{t.label}: 结果=failed 但 exit_reason 无 '止损': {reason}")
            else:
                self._pass()

    # =====================================================================
    # Check 12: 杠杆与级别一致性
    # =====================================================================
    def check_leverage_level(self, t: DsxTrade):
        if not t.is_active or not t.leverage or not t.level:
            return
        # Expected mapping (common amplitude strategy convention)
        expected = {
            "micro":  15,
            "small":  20,
            "medium": 20,
            "large":  20,
        }
        exp_lev = expected.get(t.level)
        if exp_lev is None:
            self._warn(f"{t.label}: 未知级别 '{t.level}'")
            return
        if t.leverage != exp_lev:
            self._warn(
                f"{t.label}: 級別={t.level} 期望杠杆={exp_lev}×  "
                f"实際={int(t.leverage)}×  (可能使用自定义配置)"
            )
        else:
            self._pass()

    # =====================================================================
    # Check 13: 盈亏是否符合真实合约计算
    # =====================================================================
    def check_pnl_realistic(self, t: DsxTrade):
        """真实合约盈亏 = (平仓价 - 建仓价) / 建仓价 × 杠杆 × 100  (做多)
                       = (建仓价 - 平仓价) / 建仓价 × 杠杆 × 100  (做空)

        与 CSV 中记录的 profit_pct 对比，检查是否使用了真实价差。
        若使用固定百分比（如 tp%×leverage），则可能与真实计算有偏差。
        """
        if not t.is_active or t.profit_pct is None:
            return
        if t.entry_price is None or t.entry_price == 0:
            return
        if t.leverage is None or t.leverage == 0:
            return

        # Determine the actual exit price
        exit_p = t.exit_price
        if exit_p is None:
            if t.result == "success" and t.target_price is not None:
                exit_p = t.target_price
            elif t.result == "failed" and t.stop_loss_price is not None:
                exit_p = t.stop_loss_price
            else:
                return  # no exit price to compare

        # Real contract PnL
        if t.direction == "long":
            real_pct = (exit_p - t.entry_price) / t.entry_price * 100 * t.leverage
        else:
            real_pct = (t.entry_price - exit_p) / t.entry_price * 100 * t.leverage

        diff = abs(t.profit_pct - real_pct)
        # Tolerance: 1% absolute or 5% relative
        rel_tol = abs(real_pct) * 0.05 if real_pct != 0 else 1.0
        tolerance = max(1.0, rel_tol)

        if diff > tolerance:
            self._fail(
                f"{t.label}: 盈亏(%)={t.profit_pct:+.2f}%  "
                f"真实合约={real_pct:+.2f}%  差={diff:.2f}%  "
                f"(entry={t.entry_price:.6f} exit={exit_p:.6f} "
                f"lev={t.leverage:.0f}x {t.direction})"
            )
        else:
            self._pass()


# ---------------------------------------------------------------------------
# Main driver
# ---------------------------------------------------------------------------

def verify_dsx(
    csv_path: str,
    tolerance_pct: float = 0.1,
    max_positions: int = 3,
) -> bool:
    """Run all 12 checks on a DSX CSV. Returns True if all pass."""
    path = Path(csv_path)
    if not path.exists():
        print(f"❌ 文件不存在: {path}")
        return False

    trades = _load_csv(csv_path)
    if not trades:
        print("⚠️  CSV 无交易数据")
        return True

    active = [t for t in trades if t.is_active]
    coins = sorted({t.coin for t in trades if t.coin})

    print(f"\n{'='*68}")
    print(f"  📋 DSX（三币同仓）回测校验")
    print(f"  文件  : {path.name}")
    print(f"  币种  : {', '.join(coins)}")
    print(f"  总行  : {len(trades)}   有效交易: {len(active)}")
    print(f"  容差  : ±{tolerance_pct}%")
    print(f"{'='*68}\n")

    # Connect DB for price checks
    db = None
    conn = None
    try:
        from backend.data.postgres import get_postgres_db
        db = get_postgres_db()
        db.connect()
        conn = db.conn
        print("  ✅ 数据库连接成功\n")
    except Exception as e:
        print(f"  ⚠️  数据库连接失败 ({e})")
        print("     → 跳过价格范围检查 (Check 1, 2)\n")

    v = DsxVerifier(db_conn=conn, tolerance_pct=tolerance_pct)

    try:
        # Per-trade checks (1-7, 11-12)
        for t in trades:
            if not t.is_active:
                continue
            v.check_entry_price(t)        # 1
            v.check_exit_price(t)         # 2
            v.check_time_logic(t)         # 3
            v.check_direction_consistency(t)  # 4
            v.check_tp_sl_prices(t)       # 5
            v.check_pnl_sign(t)           # 6
            v.check_pnl_amount(t)         # 7
            v.check_exit_reason(t)        # 11
            v.check_leverage_level(t)     # 12
            v.check_pnl_realistic(t)      # 13

        # Global checks (8-10)
        v.check_capital_flow(trades)      # 8
        v.check_per_coin_overlap(trades)  # 9
        v.check_max_concurrent(trades, max_positions=max_positions)  # 10

    finally:
        if db:
            db.close()

    # ── Report ────────────────────────────────────────────────────
    _sep = "─" * 64

    print(f"  {_sep}")
    print(f"  检查项 : {v.total}")
    print(f"  ✅ 通过 : {v.passed}")
    print(f"  ❌ 错误 : {len(v.errors)}")
    print(f"  ⚠️  警告 : {len(v.warnings)}")
    print(f"  {_sep}")

    if v.errors:
        print(f"\n  ── 错误 ({len(v.errors)}) ──")
        for e in v.errors:
            print(f"  ❌ {e}")

    if v.warnings:
        print(f"\n  ── 警告 ({len(v.warnings)}) ──")
        for w in v.warnings:
            print(f"  ⚠️  {w}")

    print()
    all_good = len(v.errors) == 0
    if all_good:
        print("  🎉 全部通过！\n")
    else:
        print(f"  💥 发现 {len(v.errors)} 个错误\n")

    # ── Per-coin summary ──────────────────────────────────────────
    print(f"  {'='*64}")
    print(f"  📊 各币种统计")
    print(f"  {'─'*64}")
    print(f"  {'币种':<8} {'交易数':>6} {'胜':>4} {'负':>4} "
          f"{'胜率':>6} {'总盈亏':>12}")
    print(f"  {'─'*8} {'─'*6} {'─'*4} {'─'*4} {'─'*6} {'─'*12}")

    overall_pnl = 0.0
    for coin in coins:
        coin_trades = [t for t in active if t.coin == coin]
        wins = sum(1 for t in coin_trades if t.result == "success")
        losses = sum(1 for t in coin_trades if t.result == "failed")
        total = len(coin_trades)
        wr = wins / total * 100 if total else 0
        pnl = sum(t.profit_amount for t in coin_trades if t.profit_amount is not None)
        overall_pnl += pnl
        icon = "✅" if pnl >= 0 else "❌"
        print(f"  {coin:<8} {total:>6} {wins:>4} {losses:>4} "
              f"{wr:>5.1f}% {icon} ${pnl:>+10,.2f}")

    print(f"  {'─'*8} {'─'*6} {'─'*4} {'─'*4} {'─'*6} {'─'*12}")
    total_active = len(active)
    total_wins = sum(1 for t in active if t.result == "success")
    total_losses = sum(1 for t in active if t.result == "failed")
    total_wr = total_wins / total_active * 100 if total_active else 0
    ret_icon = "✅" if overall_pnl >= 0 else "❌"
    print(f"  {'合计':<8} {total_active:>6} {total_wins:>4} {total_losses:>4} "
          f"{total_wr:>5.1f}% {ret_icon} ${overall_pnl:>+10,.2f}")

    # Initial / final capital
    if active and active[0].capital_before is not None:
        init_cap = active[0].capital_before
        final_cap = active[-1].balance if active[-1].balance else init_cap + overall_pnl
        ret_pct = (final_cap / init_cap - 1) * 100
        print(f"\n  初始资金: ${init_cap:,.2f}")
        print(f"  最终余额: ${final_cap:,.2f}")
        print(f"  总收益率: {ret_pct:+.2f}%")

    print(f"  {'='*64}\n")

    return all_good


def main():
    parser = argparse.ArgumentParser(
        description="校验三币同仓（DSX）回测 CSV 结果"
    )
    parser.add_argument("csv", help="CSV 文件路径")
    parser.add_argument(
        "--tolerance", "-t", type=float, default=0.1,
        help="价格容差百分比 (default: 0.1%%)"
    )
    parser.add_argument(
        "--max-positions", "-m", type=int, default=3,
        help="最大同时持仓数 (default: 3)"
    )
    args = parser.parse_args()
    ok = verify_dsx(args.csv, args.tolerance, args.max_positions)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
