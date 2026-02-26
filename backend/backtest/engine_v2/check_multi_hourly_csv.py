#!/usr/bin/env python3
"""
check_multi_hourly_csv.py — 多币种回测 CSV 完整性校验

用法:
    python -m backend.backtest.engine_v2.check_multi_hourly_csv reports/multi_hourly_sol_doge_xrp_20260225_212715.csv

可选参数:
    --dsx <dsx_csv>   与 DSX 清理后 CSV 对比
"""

import argparse
import io
import sys
from pathlib import Path

import pandas as pd


# ── helpers ──────────────────────────────────────────────────────────────────
def _parse_csv(path: str) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    """解析三段式 CSV → (summary_dict, per_symbol_df, trades_df)"""
    with open(path, "r", encoding="utf-8-sig") as f:
        lines = f.readlines()

    # Section 1: PORTFOLIO SUMMARY (key,value pairs)
    summary: dict = {}
    per_sym_lines: list[str] = []
    trade_lines: list[str] = []
    section = "summary"

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("# PER-SYMBOL"):
            section = "per_symbol"
            continue
        if stripped.startswith("# ACTIVE TRADES"):
            section = "trades"
            continue
        if stripped.startswith("#"):
            continue

        if section == "summary":
            parts = stripped.split(",", 1)
            if len(parts) == 2:
                summary[parts[0]] = parts[1].strip('"')
        elif section == "per_symbol":
            per_sym_lines.append(stripped)
        elif section == "trades":
            trade_lines.append(stripped)

    per_sym = pd.read_csv(io.StringIO("\n".join(per_sym_lines))) if per_sym_lines else pd.DataFrame()
    trades = pd.read_csv(io.StringIO("\n".join(trade_lines))) if trade_lines else pd.DataFrame()
    return summary, per_sym, trades


def _fmt(v, precision=2):
    if isinstance(v, float):
        return f"{v:,.{precision}f}"
    return str(v)


# ── checks ───────────────────────────────────────────────────────────────────
class Checker:
    def __init__(self, trades: pd.DataFrame, summary: dict, per_sym: pd.DataFrame):
        self.trades = trades
        self.summary = summary
        self.per_sym = per_sym
        self.passed = 0
        self.failed = 0
        self.warnings = 0

    def _ok(self, msg: str):
        self.passed += 1
        print(f"  ✅ {msg}")

    def _fail(self, msg: str):
        self.failed += 1
        print(f"  ❌ {msg}")

    def _warn(self, msg: str):
        self.warnings += 1
        print(f"  ⚠️  {msg}")

    # ── 1. 基本完整性 ─────────────────────────────────────────────
    def check_basic(self):
        print("\n[1] 基本完整性\n")
        n = len(self.trades)
        if n > 0:
            self._ok(f"共 {n} 笔交易")
        else:
            self._fail("无交易数据")
            return

        # 必要列
        required = ["信号ID", "symbol", "信号时间", "实际建仓价格", "方向", "级别",
                     "目标(%)", "目标价格", "杠杆", "结果", "盈亏金额", "stop_loss_price"]
        missing = [c for c in required if c not in self.trades.columns]
        if missing:
            self._fail(f"缺少列: {missing}")
        else:
            self._ok(f"全部 {len(required)} 个必要列齐全")

        # 无空结果
        null_results = self.trades["结果"].isna().sum()
        if null_results == 0:
            self._ok("所有交易都有结果")
        else:
            self._fail(f"{null_results} 笔交易缺少结果")

    # ── 2. 盈亏计算 ───────────────────────────────────────────────
    def check_pnl(self):
        print("\n[2] 盈亏计算\n")
        t = self.trades

        # 方向 × 结果 → 盈亏符号
        for _, row in t.iterrows():
            pnl = float(row["盈亏金额"])
            result = row["结果"]
            if result == "success" and pnl < 0:
                self._fail(f"{row['信号ID']} {row['symbol']}: 结果=success 但 pnl={pnl:.2f} < 0")
                return
            if result == "failed" and pnl > 0:
                self._fail(f"{row['信号ID']} {row['symbol']}: 结果=failed 但 pnl={pnl:.2f} > 0")
                return
        self._ok("所有 success 盈利 > 0，所有 failed 亏损 < 0")

        # 盈亏百分比一
        wins = t[t["结果"] == "success"]
        losses = t[t["结果"] == "failed"]
        if len(wins) > 0:
            avg_win_pct = wins["盈亏(%)"].astype(float).mean()
            self._ok(f"平均盈利 {avg_win_pct:.1f}%")
        if len(losses) > 0:
            avg_loss_pct = losses["盈亏(%)"].astype(float).mean()
            self._ok(f"平均亏损 {avg_loss_pct:.1f}%")

    # ── 3. 时间顺序 & 重叠持仓 ───────────────────────────────────
    def check_timing(self):
        print("\n[3] 时间顺序 & 重叠持仓\n")
        t = self.trades.copy()
        t["建仓时间_dt"] = pd.to_datetime(t["建仓时间"], errors="coerce")
        t["平仓时间_dt"] = pd.to_datetime(t["平仓时间"], errors="coerce")
        t["信号时间_dt"] = pd.to_datetime(t["信号时间"], errors="coerce")

        # 信号时间需早于建仓时间
        wrong_order = t[t["信号时间_dt"] > t["建仓时间_dt"]]
        if len(wrong_order) == 0:
            self._ok("所有信号时间 ≤ 建仓时间")
        else:
            self._fail(f"{len(wrong_order)} 笔信号时间晚于建仓时间")
            for _, row in wrong_order.head(3).iterrows():
                print(f"       {row['信号ID']} signal={row['信号时间']} fill={row['建仓时间']}")

        # 每币种：同一时间不超过 1 个持仓
        overlap_count = 0
        for sym in t["symbol"].unique():
            st = t[t["symbol"] == sym].sort_values("建仓时间_dt").reset_index(drop=True)
            for i in range(1, len(st)):
                prev_exit = st.iloc[i - 1]["平仓时间_dt"]
                curr_entry = st.iloc[i]["建仓时间_dt"]
                if pd.notna(prev_exit) and pd.notna(curr_entry) and curr_entry < prev_exit:
                    overlap_count += 1
                    if overlap_count <= 3:
                        self._fail(
                            f"重叠持仓: {sym} #{st.iloc[i-1]['信号ID']} exit={prev_exit} "
                            f"vs #{st.iloc[i]['信号ID']} entry={curr_entry}"
                        )
        if overlap_count == 0:
            self._ok("无重叠持仓（每币种同时最多 1 个仓位）")

    # ── 4. TP/SL 价格一致性 ───────────────────────────────────────
    def check_tp_sl(self):
        print("\n[4] TP/SL 价格一致性\n")
        t = self.trades
        errors = 0

        for _, row in t.iterrows():
            direction = row["方向"]
            entry = float(row["实际建仓价格"])
            tp = float(row["目标价格"])
            sl = float(row["stop_loss_price"])

            if direction == "long":
                if tp <= entry:
                    self._fail(f"{row['信号ID']} long: TP={tp:.6f} ≤ entry={entry:.6f}")
                    errors += 1
                if sl >= entry:
                    self._fail(f"{row['信号ID']} long: SL={sl:.6f} ≥ entry={entry:.6f}")
                    errors += 1
            elif direction == "short":
                if tp >= entry:
                    self._fail(f"{row['信号ID']} short: TP={tp:.6f} ≥ entry={entry:.6f}")
                    errors += 1
                if sl <= entry:
                    self._fail(f"{row['信号ID']} short: SL={sl:.6f} ≤ entry={entry:.6f}")
                    errors += 1

            if errors >= 5:
                print(f"       ... (超过 5 个错误, 省略)")
                break

        if errors == 0:
            self._ok("所有 TP/SL 方向正确 (long: TP>entry>SL, short: SL>entry>TP)")

    # ── 5. Summary 与 trade 数据一致性 ────────────────────────────
    def check_summary_consistency(self):
        print("\n[5] Summary 一致性\n")
        t = self.trades

        # Total trades
        csv_total = int(self.summary.get("total_active", 0))
        actual_total = len(t)
        if csv_total == actual_total:
            self._ok(f"交易数一致: summary={csv_total} actual={actual_total}")
        else:
            self._fail(f"交易数不一致: summary={csv_total} actual={actual_total}")

        # Win rate
        wins = len(t[t["结果"] == "success"])
        actual_wr = wins / actual_total * 100 if actual_total else 0
        csv_wr = float(self.summary.get("win_rate_pct", 0))
        if abs(csv_wr - actual_wr) < 1.0:
            self._ok(f"胜率一致: summary={csv_wr:.1f}% actual={actual_wr:.1f}%")
        else:
            self._fail(f"胜率不一致: summary={csv_wr:.1f}% actual={actual_wr:.1f}%")

        # Per-symbol trades
        for _, sym_row in self.per_sym.iterrows():
            sym = sym_row["symbol"]
            expected_trades = int(sym_row["trades"])
            actual_sym_trades = len(t[t["symbol"] == sym])
            if expected_trades == actual_sym_trades:
                self._ok(f"{sym}: {expected_trades}t 一致")
            else:
                self._fail(f"{sym}: summary={expected_trades}t actual={actual_sym_trades}t")

    # ── 6. 资金流水 ──────────────────────────────────────────────
    def check_capital_flow(self):
        print("\n[6] 资金流水\n")
        t = self.trades.sort_values("信号时间").reset_index(drop=True)

        if "建仓前资金" not in t.columns:
            self._warn("无 '建仓前资金' 列，跳过资金流水检查")
            return

        initial = float(self.summary.get("initial_capital", 10000))

        # 首笔交易的资金应 ≈ initial_capital
        first_cap = float(t.iloc[0]["建仓前资金"])
        if abs(first_cap - initial) < 1.0:
            self._ok(f"首笔资金 = {first_cap:,.0f} (初始 {initial:,.0f})")
        else:
            self._fail(f"首笔资金 = {first_cap:,.0f} 但初始资金 = {initial:,.0f}")

        # 资金应该在正范围内
        capitals = t["建仓前资金"].astype(float)
        min_cap = capitals.min()
        if min_cap > 0:
            self._ok(f"所有建仓前资金 > 0 (最小 = {min_cap:,.0f})")
        else:
            self._fail(f"存在非正建仓前资金: min = {min_cap:,.0f}")

    # ── 7. 级别分布 ──────────────────────────────────────────────
    def check_level_distribution(self):
        print("\n[7] 级别分布\n")
        t = self.trades
        level_counts = t["级别"].value_counts()
        for level, count in level_counts.items():
            wins = len(t[(t["级别"] == level) & (t["结果"] == "success")])
            wr = wins / count * 100 if count > 0 else 0
            pnl = t[t["级别"] == level]["盈亏金额"].astype(float).sum()
            self._ok(f"{level:>6}: {count:>3}t  WR={wr:.0f}%  PnL=${pnl:>12,.0f}")

    # ── 8. 方向分布 ──────────────────────────────────────────────
    def check_direction_distribution(self):
        print("\n[8] 方向分布\n")
        t = self.trades
        for direction in ["long", "short"]:
            dt = t[t["方向"] == direction]
            if len(dt) == 0:
                continue
            wins = len(dt[dt["结果"] == "success"])
            wr = wins / len(dt) * 100
            pnl = dt["盈亏金额"].astype(float).sum()
            self._ok(f"{direction:>5}: {len(dt):>3}t  W{wins}/L{len(dt)-wins}  WR={wr:.0f}%  PnL=${pnl:>12,.0f}")

    # ── 9. 持仓时间 ──────────────────────────────────────────────
    def check_holding_times(self):
        print("\n[9] 持仓时间\n")
        t = self.trades.copy()
        t["建仓时间_dt"] = pd.to_datetime(t["建仓时间"], errors="coerce")
        t["平仓时间_dt"] = pd.to_datetime(t["平仓时间"], errors="coerce")
        t["hold_hours"] = (t["平仓时间_dt"] - t["建仓时间_dt"]).dt.total_seconds() / 3600

        valid = t[t["hold_hours"].notna() & (t["hold_hours"] >= 0)]
        if len(valid) == 0:
            self._warn("无有效持仓时间数据")
            return

        avg_hold = valid["hold_hours"].mean()
        max_hold = valid["hold_hours"].max()
        zero_hold = len(valid[valid["hold_hours"] < 0.01])

        self._ok(f"平均持仓 {avg_hold:.1f}h, 最大 {max_hold:.1f}h")
        if zero_hold > 0:
            self._ok(f"填充柱即平仓 (fill-bar exit): {zero_hold} 笔")

        # 极长持仓警告
        extreme = valid[valid["hold_hours"] > 100]
        if len(extreme) > 0:
            self._warn(f"{len(extreme)} 笔持仓 > 100h")
            for _, row in extreme.head(3).iterrows():
                print(f"       {row['信号ID']} {row['symbol']} hold={row['hold_hours']:.0f}h")

    # ── 10. 盈亏真实合约验算 ──────────────────────────────────────
    def check_pnl_realistic(self):
        print("\n[10] 盈亏真实合约验算\n")
        t = self.trades
        errors = 0
        max_show = 5

        for _, row in t.iterrows():
            profit_pct = float(row["盈亏(%)"])
            entry = float(row["实际建仓价格"])
            leverage = float(row["杠杆"])
            direction = row["方向"]
            result = row["结果"]

            if entry == 0 or leverage == 0:
                continue

            # Determine exit price
            exit_p = None
            if "5分钟验证价格" in row and str(row["5分钟验证价格"]).strip():
                try:
                    exit_p = float(row["5分钟验证价格"])
                except (ValueError, TypeError):
                    pass
            if exit_p is None and result == "success":
                try:
                    exit_p = float(row["目标价格"])
                except (ValueError, TypeError):
                    pass
            if exit_p is None and result == "failed":
                try:
                    exit_p = float(row["stop_loss_price"])
                except (ValueError, TypeError):
                    pass
            if exit_p is None:
                continue

            # Real contract PnL
            if direction == "long":
                real_pct = (exit_p - entry) / entry * 100 * leverage
            else:
                real_pct = (entry - exit_p) / entry * 100 * leverage

            diff = abs(profit_pct - real_pct)
            rel_tol = abs(real_pct) * 0.05 if real_pct != 0 else 1.0
            tolerance = max(1.0, rel_tol)

            if diff > tolerance:
                errors += 1
                if errors <= max_show:
                    self._fail(
                        f"{row['信号ID']} {row['symbol']}: "
                        f"盈亏(%)={profit_pct:+.2f}%  "
                        f"真实合约={real_pct:+.2f}%  差={diff:.2f}%  "
                        f"(entry={entry:.6f} exit={exit_p:.6f} "
                        f"lev={leverage:.0f}x {direction})"
                    )

        if errors > max_show:
            print(f"       ... (共 {errors} 个偏差, 只显示前 {max_show} 个)")
            self.failed += errors - max_show  # count the rest as failures too

        if errors == 0:
            self._ok("所有盈亏(%)与真实合约计算一致")
        else:
            avg_note = f"共 {errors}/{len(t)} 笔存在偏差"
            print(f"       {avg_note}")


# ── DSX comparison ───────────────────────────────────────────────────────────
def compare_with_dsx(v2_trades: pd.DataFrame, dsx_path: str):
    print(f"\n{'='*80}")
    print(f"  DSX 对比: {dsx_path}")
    print(f"{'='*80}")

    dsx = pd.read_csv(dsx_path, encoding="utf-8-sig")
    if "状态" in dsx.columns:
        dsx = dsx[dsx["状态"] == "filled"]

    sym_map = {"SOL": "SOLUSDT", "DOGE": "DOGEUSDT", "XRP": "XRPUSDT"}
    total_match = 0
    total_n = 0

    for coin, sym in [("SOL", "SOLUSDT"), ("DOGE", "DOGEUSDT"), ("XRP", "XRPUSDT")]:
        d = dsx[dsx["币种"] == coin].sort_values("信号时间").reset_index(drop=True)
        v = v2_trades[v2_trades["symbol"] == sym].sort_values("信号时间").reset_index(drop=True)
        n = min(len(d), len(v))
        total_n += n

        matches = 0
        pnl_d = 0
        pnl_v = 0
        for i in range(n):
            dr = d.iloc[i]["结果"] == "success"
            vr = v.iloc[i]["结果"] == "success"
            if dr == vr:
                matches += 1
            pnl_d += float(d.iloc[i]["盈亏金额"])
            pnl_v += float(v.iloc[i]["盈亏金额"])
        total_match += matches

        icon = "✅" if matches == n else "⚠️ "
        print(f"\n  {icon} {coin}: {matches}/{n} 结果匹配  "
              f"DSX ${pnl_d:>10,.0f}  V2 ${pnl_v:>10,.0f}  "
              f"差异 ${abs(pnl_d-pnl_v):>10,.0f}")

        # 显示不匹配的交易
        if matches < n:
            for i in range(n):
                dr = "W" if d.iloc[i]["结果"] == "success" else "L"
                vr = "W" if v.iloc[i]["结果"] == "success" else "L"
                if dr != vr:
                    d_sig = str(d.iloc[i]["信号时间"])[:16]
                    v_sig = str(v.iloc[i]["信号时间"])[:16]
                    print(f"       #{i+1} {d_sig} {v_sig} DSX={dr} V2={vr}")

    pct = total_match / total_n * 100 if total_n else 0
    print(f"\n  总计: {total_match}/{total_n} ({pct:.0f}%) 结果一致")


# ── main ─────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="多币种回测 CSV 校验")
    parser.add_argument("csv", help="回测 CSV 文件路径")
    parser.add_argument("--dsx", help="DSX CSV 文件路径 (可选对比)")
    args = parser.parse_args()

    csv_path = args.csv
    if not Path(csv_path).exists():
        print(f"❌ 文件不存在: {csv_path}")
        sys.exit(1)

    summary, per_sym, trades = _parse_csv(csv_path)

    print(f"\n{'='*80}")
    print(f"  📋 CSV 校验: {Path(csv_path).name}")
    print(f"  📅 回测区间: {summary.get('period', 'N/A')}")
    print(f"  💰 资金: ${float(summary.get('initial_capital', 0)):,.0f}"
          f" → ${float(summary.get('final_capital', 0)):,.0f}"
          f" ({float(summary.get('total_return_pct', 0)):,.1f}%)")
    print(f"{'='*80}")

    checker = Checker(trades, summary, per_sym)
    checker.check_basic()
    checker.check_pnl()
    checker.check_timing()
    checker.check_tp_sl()
    checker.check_summary_consistency()
    checker.check_capital_flow()
    checker.check_level_distribution()
    checker.check_direction_distribution()
    checker.check_holding_times()
    checker.check_pnl_realistic()

    # DSX comparison
    if args.dsx:
        compare_with_dsx(trades, args.dsx)

    # Final score
    total = checker.passed + checker.failed + checker.warnings
    print(f"\n{'='*80}")
    print(f"  📊 校验结果: ✅ {checker.passed} 通过  ❌ {checker.failed} 失败  ⚠️  {checker.warnings} 警告")
    if checker.failed == 0:
        print(f"  🎉 所有检查通过!")
    else:
        print(f"  ⚠️  有 {checker.failed} 项检查未通过")
    print(f"{'='*80}\n")

    sys.exit(1 if checker.failed > 0 else 0)


if __name__ == "__main__":
    main()
