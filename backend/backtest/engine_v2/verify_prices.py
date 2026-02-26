"""验证回测 CSV 中建仓/平仓价格是否在对应 5m K线的价格范围内。

独立脚本，直接读取 CSV 和 PostgreSQL 5m K线数据做交叉校验。

Usage:
    python -m backend.backtest.engine_v2.verify_prices \
        reports/sol_20260221_194112_corrected.csv --symbol SOLUSDT

    # 带容差（默认 0.1%）
    python -m backend.backtest.engine_v2.verify_prices \
        reports/my_btc.csv --symbol BTCUSDT --tolerance 0.05
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path


def _load_csv(path: str) -> list[dict]:
    """Load CSV with BOM handling."""
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _epoch_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def verify_prices(
    csv_path: str,
    symbol: str,
    tolerance_pct: float = 0.1,
) -> dict:
    """Verify entry/exit prices against 5m OHLCV data.

    Args:
        csv_path:       Path to backtest CSV.
        symbol:         Trading pair (e.g. SOLUSDT).
        tolerance_pct:  Allowed deviation from 5m candle range (%).

    Returns:
        dict with keys: checked, entry_errors, exit_errors, details.
    """
    from backend.data.postgres import get_postgres_db

    db = get_postgres_db()
    db.connect()
    conn = db.conn

    table_1h = f"K1h{symbol}"
    table_5m = f"K5m{symbol}"

    # Check table exists
    cur = conn.cursor()
    cur.execute(
        "SELECT to_regclass(%s)",
        (f'public."{table_5m}"',),
    )
    if cur.fetchone()[0] is None:
        print(f"❌ 表 {table_5m} 不存在")
        db.close()
        sys.exit(1)
    cur.close()

    rows = _load_csv(csv_path)
    total = len(rows)

    entry_errors: list[dict] = []
    exit_errors: list[dict] = []
    checked = 0
    skipped = 0

    for row in rows:
        status = row.get("状态", "")
        result = row.get("结果", "")
        if status != "filled":
            skipped += 1
            continue

        signal_id = row.get("信号ID", "?")

        # ── Entry check (1h K线) ─────────────────────────────────────
        entry_price_str = row.get("实际建仓价格", "")
        filled_time_str = row.get("建仓时间", "")
        if entry_price_str and filled_time_str:
            entry_price = float(entry_price_str)
            filled_time = datetime.strptime(
                filled_time_str, "%Y-%m-%d %H:%M:%S"
            ).replace(tzinfo=timezone.utc)

            # Align to 1h boundary
            candle_start = filled_time.replace(minute=0, second=0, microsecond=0)
            epoch = _epoch_ms(candle_start)

            cur = conn.cursor()
            cur.execute(
                f'SELECT high, low FROM "{table_1h}" WHERE open_time = %s',
                (epoch,),
            )
            candle = cur.fetchone()
            cur.close()

            if candle:
                h, l = candle
                tol = l * tolerance_pct / 100
                if entry_price < l - tol or entry_price > h + tol:
                    pct_off = 0.0
                    if entry_price < l:
                        pct_off = (l - entry_price) / l * 100
                    else:
                        pct_off = (entry_price - h) / h * 100
                    entry_errors.append({
                        "id": signal_id,
                        "time": filled_time_str,
                        "price": entry_price,
                        "low": l,
                        "high": h,
                        "pct_off": pct_off,
                    })
            else:
                entry_errors.append({
                    "id": signal_id,
                    "time": filled_time_str,
                    "price": entry_price,
                    "low": 0,
                    "high": 0,
                    "pct_off": -1,  # no data
                })

        # ── Exit check ───────────────────────────────────────────
        exit_time_str = row.get("平仓时间", "")
        if not exit_time_str or result not in ("success", "failed", "timeout"):
            checked += 1
            continue

        # Determine expected exit price
        if result == "success":
            exit_price = float(row.get("目标价格", 0))
        elif result == "failed":
            exit_price = float(row.get("stop_loss_price", 0))
        else:
            # timeout — exit at market close, harder to pin exact price
            # skip timeout trades for exit check
            checked += 1
            continue

        if exit_price <= 0:
            checked += 1
            continue

        exit_time = datetime.strptime(
            exit_time_str, "%Y-%m-%d %H:%M:%S"
        ).replace(tzinfo=timezone.utc)

        # For 5m precision exits (e.g. "20:45:00"), align to 5m
        minute_5 = (exit_time.minute // 5) * 5
        candle_start = exit_time.replace(minute=minute_5, second=0, microsecond=0)
        epoch = _epoch_ms(candle_start)

        cur = conn.cursor()
        cur.execute(
            f'SELECT high, low FROM "{table_5m}" WHERE open_time = %s',
            (epoch,),
        )
        candle = cur.fetchone()
        cur.close()

        if candle:
            h, l = candle
            tol = l * tolerance_pct / 100
            if exit_price < l - tol or exit_price > h + tol:
                pct_off = 0.0
                if exit_price < l:
                    pct_off = (l - exit_price) / l * 100
                else:
                    pct_off = (exit_price - h) / h * 100
                exit_errors.append({
                    "id": signal_id,
                    "time": exit_time_str,
                    "result": result,
                    "price": exit_price,
                    "low": l,
                    "high": h,
                    "pct_off": pct_off,
                })
        else:
            exit_errors.append({
                "id": signal_id,
                "time": exit_time_str,
                "result": result,
                "price": exit_price,
                "low": 0,
                "high": 0,
                "pct_off": -1,
            })

        checked += 1

    db.close()

    # ── Report ───────────────────────────────────────────────────
    print(f"\n{'='*70}")
    print(f"  📋 价格范围验证 — {symbol} (建仓:1h / 平仓:5m)")
    print(f"  文件: {Path(csv_path).name}")
    print(f"  容差: ±{tolerance_pct}%")
    print(f"{'='*70}")
    print(f"  总信号: {total}  已验证: {checked}  跳过: {skipped}")
    print()

    # Entry report
    print(f"  ▶ 建仓价格: ", end="")
    if not entry_errors:
        print(f"✅ 全部在 1h K线范围内")
    else:
        no_data = [e for e in entry_errors if e["pct_off"] < 0]
        out_range = [e for e in entry_errors if e["pct_off"] >= 0]
        print(f"❌ {len(out_range)} 笔偏离范围, {len(no_data)} 笔无数据")
        if out_range:
            print()
            print(f"    {'ID':<14s}  {'建仓时间':<22s}  {'建仓价':>10s}  {'1h Low':>10s}  {'1h High':>10s}  {'偏差':>6s}")
            print(f"    {'─'*14}  {'─'*22}  {'─'*10}  {'─'*10}  {'─'*10}  {'─'*6}")
            for e in out_range:
                print(f"    {e['id']:<14s}  {e['time']:<22s}  {e['price']:>10.4f}  {e['low']:>10.4f}  {e['high']:>10.4f}  {e['pct_off']:>5.2f}%")
    print()

    # Exit report
    print(f"  ▶ 平仓价格: ", end="")
    if not exit_errors:
        print(f"✅ 全部在 5m K线范围内")
    else:
        no_data = [e for e in exit_errors if e["pct_off"] < 0]
        out_range = [e for e in exit_errors if e["pct_off"] >= 0]
        print(f"❌ {len(out_range)} 笔偏离范围, {len(no_data)} 笔无数据")
        if out_range:
            print()
            print(f"    {'ID':<14s}  {'平仓时间':<22s}  {'结果':<8s}  {'平仓价':>10s}  {'5m Low':>10s}  {'5m High':>10s}  {'偏差':>6s}")
            print(f"    {'─'*14}  {'─'*22}  {'─'*8}  {'─'*10}  {'─'*10}  {'─'*10}  {'─'*6}")
            for e in out_range:
                print(f"    {e['id']:<14s}  {e['time']:<22s}  {e.get('result',''):<8s}  {e['price']:>10.4f}  {e['low']:>10.4f}  {e['high']:>10.4f}  {e['pct_off']:>5.2f}%")
    print()

    total_errors = len([e for e in entry_errors if e["pct_off"] >= 0]) + \
                   len([e for e in exit_errors if e["pct_off"] >= 0])
    if total_errors == 0:
        print(f"  🎉 全部通过!\n")
    else:
        print(f"  ⚠️  共 {total_errors} 笔价格偏离 5m K线范围\n")

    # ── CSV export ───────────────────────────────────────────────
    out_path = Path(csv_path).with_name(
        Path(csv_path).stem + "_price_check.csv"
    )
    entry_err_map = {e["id"]: e for e in entry_errors}
    exit_err_map = {e["id"]: e for e in exit_errors}

    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([
            "信号ID", "类型", "时间", "价格", "K线_low", "K线_high",
            "K线周期", "偏差(%)", "通过",
        ])
        for row in rows:
            sid = row.get("信号ID", "?")
            if row.get("状态") != "filled":
                continue
            # Entry row (1h)
            if sid in entry_err_map:
                e = entry_err_map[sid]
                pct = f"{e['pct_off']:.2f}" if e["pct_off"] >= 0 else "无数据"
                writer.writerow([
                    sid, "建仓", e["time"], f"{e['price']:.4f}",
                    f"{e['low']:.4f}", f"{e['high']:.4f}", "1h", pct, "❌",
                ])
            else:
                writer.writerow([
                    sid, "建仓", row.get("建仓时间", ""),
                    row.get("实际建仓价格", ""), "", "", "1h", "", "✅",
                ])
            # Exit row (5m)
            result = row.get("结果", "")
            if result in ("success", "failed"):
                if sid in exit_err_map:
                    e = exit_err_map[sid]
                    pct = f"{e['pct_off']:.2f}" if e["pct_off"] >= 0 else "无数据"
                    writer.writerow([
                        sid, "平仓", e["time"], f"{e['price']:.4f}",
                        f"{e['low']:.4f}", f"{e['high']:.4f}", "5m", pct, "❌",
                    ])
                else:
                    exit_p = row.get("目标价格", "") if result == "success" else row.get("stop_loss_price", "")
                    writer.writerow([
                        sid, "平仓", row.get("平仓时间", ""),
                        exit_p, "", "", "5m", "", "✅",
                    ])

    print(f"  📄 CSV → {out_path}\n")

    return {
        "checked": checked,
        "entry_errors": entry_errors,
        "exit_errors": exit_errors,
        "csv_path": str(out_path),
    }


def main():
    parser = argparse.ArgumentParser(
        description="验证回测 CSV 建仓/平仓价格是否在 5m K线范围内"
    )
    parser.add_argument("csv", help="CSV 文件路径")
    parser.add_argument("--symbol", "-s", required=True, help="交易对 (e.g. SOLUSDT)")
    parser.add_argument(
        "--tolerance", "-t", type=float, default=0.1,
        help="容差百分比 (default: 0.1%%)"
    )
    args = parser.parse_args()
    verify_prices(args.csv, args.symbol, args.tolerance)


if __name__ == "__main__":
    main()
