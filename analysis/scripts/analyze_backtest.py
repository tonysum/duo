#!/usr/bin/env python3
"""
Surge Short V2 回测报告分析脚本

用法:
    python analysis/scripts/analyze_backtest.py                         # 自动选 reports/ 下最新 CSV
    python analysis/scripts/analyze_backtest.py reports/backtest_report_20260208_090802.csv

生成:
    1. 终端打印完整分析报告（10 个章节）
    2. 生成多张 PNG 图表保存在 analysis/output/<report_name>/ 目录
"""

import sys
import os
from pathlib import Path
from datetime import datetime, timedelta
from collections import defaultdict

import pandas as pd
import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.ticker import FuncFormatter

# ---------- 全局配置 ----------

import logging
logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)

# macOS 使用 Arial Unicode MS，Linux 可改为 WenQuanYi Micro Hei
_CN_FONT = "Arial Unicode MS"
plt.rcParams["font.sans-serif"] = [_CN_FONT, "DejaVu Sans"]
plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["figure.dpi"] = 150
plt.rcParams["savefig.bbox"] = "tight"

COLORS = {
    "take_profit": "#2ecc71",
    "max_hold_time": "#3498db",
    "early_stop_loss_12h": "#e67e22",
    "stop_loss": "#e74c3c",
    "backtest_end": "#95a5a6",
}

STRENGTH_COLORS = {"weak": "#e74c3c", "medium": "#f39c12", "strong": "#2ecc71"}


# ============================================================
# 数据加载
# ============================================================
def load_report(csv_path: str) -> pd.DataFrame:
    """加载 CSV 并做基本类型转换"""
    df = pd.read_csv(csv_path, encoding="utf-8")

    # 清除空行
    df = df.dropna(subset=["序号"]).copy()
    df["序号"] = df["序号"].astype(int)

    # 时间列
    for col in ["信号时间", "建仓时间", "平仓时间"]:
        df[col] = pd.to_datetime(df[col], errors="coerce")

    # 数值列
    for col in ["盈亏金额", "余额", "持仓金额", "持仓小时数", "卖量暴涨倍数",
                 "当日买量倍数", "当日卖量倍数", "买卖量比值", "买量加速度",
                 "建仓价", "平仓价", "信号价", "杠杆倍数"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    # 百分比列 — 去掉 % 符号再转换
    for col in ["盈亏百分比", "建仓涨幅%", "基差变动率%", "止盈阈值%",
                 "2h涨幅%", "12h涨幅%", "24h涨幅%",
                 "2h最大跌幅%", "12h最大跌幅%", "24h最大跌幅%", "72h最大跌幅%",
                 "最大跌幅%", "2小时最大涨幅%", "24小时最大涨幅%"]:
        if col in df.columns:
            df[col] = df[col].astype(str).str.replace("%", "").replace("", "0")
            df[col] = pd.to_numeric(df[col], errors="coerce")

    return df


# ============================================================
# 章节一：总体表现
# ============================================================
def section_1_overview(df: pd.DataFrame):
    print("\n" + "=" * 70)
    print("  一、总体表现")
    print("=" * 70)

    n = len(df)
    initial = df.iloc[0]["余额"] - df.iloc[0]["盈亏金额"]
    final = df.iloc[-1]["余额"]
    total_pnl = final - initial
    total_return = total_pnl / initial * 100

    wins = (df["盈亏金额"] > 0).sum()
    losses = (df["盈亏金额"] < 0).sum()
    even = (df["盈亏金额"] == 0).sum()
    win_rate = wins / n * 100

    peak_balance = df["余额"].max()
    peak_idx = df["余额"].idxmax()

    # 最大回撤
    running_max = df["余额"].cummax()
    drawdown = (running_max - df["余额"]) / running_max * 100
    max_dd = drawdown.max()
    max_dd_idx = drawdown.idxmax()
    max_dd_peak_idx = df["余额"][:max_dd_idx + 1].idxmax()
    dd_peak_val = df.loc[max_dd_peak_idx, "余额"]
    dd_trough_val = df.loc[max_dd_idx, "余额"]

    leverage = df["杠杆倍数"].mode().iloc[0] if "杠杆倍数" in df.columns else "N/A"

    date_range = (df["建仓时间"].max() - df["建仓时间"].min()).days

    print(f"  初始资金:       ${initial:,.2f}")
    print(f"  最终余额:       ${final:,.2f}")
    print(f"  总收益:         ${total_pnl:+,.2f} ({total_return:+.1f}%)")
    print(f"  总交易数:       {n} 笔")
    print(f"  胜/负/平:       {wins} / {losses} / {even}")
    print(f"  胜率:           {win_rate:.1f}%")
    print(f"  杠杆:           {leverage}×")
    print(f"  回测天数:       {date_range} 天")
    print(f"  历史最高余额:   ${peak_balance:,.2f} (#{df.loc[peak_idx, '序号']})")
    print(f"  最大回撤:       {max_dd:.1f}% (${dd_peak_val:,.0f} → ${dd_trough_val:,.0f})")

    # 盈亏比
    avg_win = df.loc[df["盈亏金额"] > 0, "盈亏金额"].mean()
    avg_loss = abs(df.loc[df["盈亏金额"] < 0, "盈亏金额"].mean())
    profit_factor = df.loc[df["盈亏金额"] > 0, "盈亏金额"].sum() / abs(df.loc[df["盈亏金额"] < 0, "盈亏金额"].sum()) if avg_loss > 0 else float("inf")
    print(f"  平均盈利:       ${avg_win:,.2f}")
    print(f"  平均亏损:       ${avg_loss:,.2f}")
    print(f"  盈亏比:         {avg_win / avg_loss:.2f}")
    print(f"  利润因子:       {profit_factor:.2f}")

    return {
        "initial": initial, "final": final, "total_pnl": total_pnl,
        "total_return": total_return, "n": n, "win_rate": win_rate,
        "max_dd": max_dd, "peak_balance": peak_balance,
    }


# ============================================================
# 章节二：平仓原因分布
# ============================================================
def section_2_exit_reasons(df: pd.DataFrame, out_dir: Path):
    print("\n" + "=" * 70)
    print("  二、平仓原因分布")
    print("=" * 70)

    reasons = df["平仓原因"].value_counts()
    total = len(df)

    print(f"  {'平仓原因':<25} {'数量':>6} {'占比':>8} {'平均盈亏':>12} {'中位盈亏':>12}")
    print("  " + "-" * 65)
    for reason, count in reasons.items():
        subset = df[df["平仓原因"] == reason]
        avg_pnl = subset["盈亏金额"].mean()
        med_pnl = subset["盈亏金额"].median()
        pct = count / total * 100
        print(f"  {reason:<25} {count:>6} {pct:>7.1f}% {avg_pnl:>+11.2f} {med_pnl:>+11.2f}")

    # 饼图
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 6))

    colors = [COLORS.get(r, "#999999") for r in reasons.index]
    wedges, texts, autotexts = ax1.pie(
        reasons.values, labels=reasons.index, autopct="%1.1f%%",
        colors=colors, startangle=140, textprops={"fontsize": 9}
    )
    ax1.set_title("平仓原因分布", fontsize=14, fontweight="bold")

    # 各原因盈亏箱线图
    reason_data = [df[df["平仓原因"] == r]["盈亏金额"].values for r in reasons.index]
    bp = ax2.boxplot(reason_data, tick_labels=reasons.index, patch_artist=True, vert=True)
    for patch, color in zip(bp["boxes"], colors):
        patch.set_facecolor(color)
        patch.set_alpha(0.7)
    ax2.axhline(y=0, color="black", linestyle="--", alpha=0.3)
    ax2.set_title("各平仓原因盈亏分布", fontsize=14, fontweight="bold")
    ax2.set_ylabel("盈亏金额 ($)")
    ax2.tick_params(axis="x", rotation=15)

    plt.tight_layout()
    fig.savefig(out_dir / "02_exit_reasons.png")
    plt.close(fig)
    print(f"  📊 图表已保存: {out_dir / '02_exit_reasons.png'}")


# ============================================================
# 章节三：币种强度分析
# ============================================================
def section_3_strength(df: pd.DataFrame, out_dir: Path):
    print("\n" + "=" * 70)
    print("  三、币种强度分析")
    print("=" * 70)

    # 使用 12小时判断 作为最终强度评级
    strength_col = "12小时判断" if "12小时判断" in df.columns else "2小时判断"
    strengths = df[strength_col].value_counts()
    total = len(df)

    print(f"  {'强度':<10} {'数量':>6} {'占比':>8} {'胜率':>8} {'平均盈亏':>12} {'总盈亏':>12}")
    print("  " + "-" * 60)
    for s in ["weak", "medium", "strong"]:
        if s not in strengths.index:
            continue
        subset = df[df[strength_col] == s]
        count = len(subset)
        wr = (subset["盈亏金额"] > 0).sum() / count * 100
        avg_pnl = subset["盈亏金额"].mean()
        total_pnl = subset["盈亏金额"].sum()
        pct = count / total * 100
        print(f"  {s:<10} {count:>6} {pct:>7.1f}% {wr:>7.1f}% {avg_pnl:>+11.2f} {total_pnl:>+11.2f}")

    # 图表：各强度的盈亏分布
    fig, ax = plt.subplots(figsize=(10, 5))
    for s in ["weak", "medium", "strong"]:
        subset = df[df[strength_col] == s]
        if len(subset) == 0:
            continue
        ax.hist(subset["盈亏百分比"], bins=40, alpha=0.5,
                label=f"{s} ({len(subset)})", color=STRENGTH_COLORS.get(s))
    ax.axvline(x=0, color="black", linestyle="--", alpha=0.5)
    ax.set_xlabel("盈亏百分比 (%)")
    ax.set_ylabel("交易数量")
    ax.set_title("各币种强度盈亏分布", fontsize=14, fontweight="bold")
    ax.legend()
    fig.savefig(out_dir / "03_strength_distribution.png")
    plt.close(fig)
    print(f"  📊 图表已保存: {out_dir / '03_strength_distribution.png'}")


# ============================================================
# 章节四：月度收益
# ============================================================
def section_4_monthly(df: pd.DataFrame, out_dir: Path):
    print("\n" + "=" * 70)
    print("  四、月度收益")
    print("=" * 70)

    df["月份"] = df["建仓时间"].dt.to_period("M")
    months = sorted(df["月份"].unique())

    initial = df.iloc[0]["余额"] - df.iloc[0]["盈亏金额"]
    month_data = []

    print(f"  {'月份':<12} {'交易数':>6} {'总盈亏':>12} {'起始余额':>12} {'结束余额':>12} {'月回报':>8}")
    print("  " + "-" * 65)

    for m in months:
        subset = df[df["月份"] == m]
        start_bal = subset.iloc[0]["余额"] - subset.iloc[0]["盈亏金额"]
        end_bal = subset.iloc[-1]["余额"]
        pnl = subset["盈亏金额"].sum()
        ret = pnl / start_bal * 100
        count = len(subset)
        print(f"  {str(m):<12} {count:>6} {pnl:>+11.2f} {start_bal:>11.2f} {end_bal:>11.2f} {ret:>+7.1f}%")
        month_data.append({"month": str(m), "pnl": pnl, "return": ret, "trades": count})

    # 月度收益柱状图
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 8))

    labels = [d["month"] for d in month_data]
    returns = [d["return"] for d in month_data]
    pnls = [d["pnl"] for d in month_data]
    colors_bar = ["#2ecc71" if r > 0 else "#e74c3c" for r in returns]

    ax1.bar(labels, returns, color=colors_bar, alpha=0.8, edgecolor="white")
    ax1.set_ylabel("月回报 (%)")
    ax1.set_title("月度收益率", fontsize=14, fontweight="bold")
    ax1.axhline(y=0, color="black", linestyle="-", alpha=0.3)
    for i, v in enumerate(returns):
        ax1.text(i, v + 1, f"{v:+.1f}%", ha="center", fontsize=9)

    ax2.bar(labels, pnls, color=colors_bar, alpha=0.8, edgecolor="white")
    ax2.set_ylabel("月度盈亏 ($)")
    ax2.set_title("月度绝对盈亏", fontsize=14, fontweight="bold")
    ax2.axhline(y=0, color="black", linestyle="-", alpha=0.3)
    for i, v in enumerate(pnls):
        ax2.text(i, v + 100, f"${v:+,.0f}", ha="center", fontsize=9)

    plt.tight_layout()
    fig.savefig(out_dir / "04_monthly_returns.png")
    plt.close(fig)
    print(f"  📊 图表已保存: {out_dir / '04_monthly_returns.png'}")


# ============================================================
# 章节五：资金曲线
# ============================================================
def section_5_equity_curve(df: pd.DataFrame, out_dir: Path):
    print("\n" + "=" * 70)
    print("  五、资金曲线")
    print("=" * 70)

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 10), gridspec_kw={"height_ratios": [3, 1]})

    # 资金曲线
    initial = df.iloc[0]["余额"] - df.iloc[0]["盈亏金额"]
    equity = pd.concat([pd.Series([initial]), df["余额"]]).reset_index(drop=True)
    times = pd.concat([pd.Series([df.iloc[0]["建仓时间"]]), df["平仓时间"]]).reset_index(drop=True)

    ax1.plot(times, equity, color="#2c3e50", linewidth=1.2, label="余额")
    ax1.fill_between(times, equity, alpha=0.1, color="#3498db")

    # 标记最大回撤区间
    running_max = equity.cummax()
    drawdown = (running_max - equity) / running_max * 100
    max_dd_idx = drawdown.idxmax()
    peak_idx = equity[:max_dd_idx + 1].idxmax()
    ax1.axvspan(times.iloc[peak_idx], times.iloc[max_dd_idx], alpha=0.15, color="red", label="最大回撤区间")
    ax1.plot(times.iloc[peak_idx], equity.iloc[peak_idx], "v", color="red", markersize=10)
    ax1.plot(times.iloc[max_dd_idx], equity.iloc[max_dd_idx], "^", color="green", markersize=10)

    ax1.set_ylabel("余额 ($)")
    ax1.set_title("资金曲线", fontsize=14, fontweight="bold")
    ax1.legend(loc="upper left")
    ax1.yaxis.set_major_formatter(FuncFormatter(lambda x, _: f"${x:,.0f}"))
    ax1.grid(True, alpha=0.3)

    # 回撤曲线
    ax2.fill_between(times, -drawdown, 0, alpha=0.5, color="#e74c3c")
    ax2.set_ylabel("回撤 (%)")
    ax2.set_xlabel("时间")
    ax2.set_title("回撤曲线", fontsize=12, fontweight="bold")
    ax2.grid(True, alpha=0.3)

    plt.tight_layout()
    fig.savefig(out_dir / "05_equity_curve.png")
    plt.close(fig)

    # 关键节点
    print("  资金曲线关键节点:")
    peak_balance = equity.max()
    peak_time = times.iloc[equity.idxmax()]
    trough_balance = equity.iloc[max_dd_idx]
    trough_time = times.iloc[max_dd_idx]
    print(f"    历史最高: ${peak_balance:,.2f} @ {peak_time}")
    print(f"    最深回撤: ${trough_balance:,.2f} @ {trough_time} (回撤 {drawdown.max():.1f}%)")

    print(f"  📊 图表已保存: {out_dir / '05_equity_curve.png'}")


# ============================================================
# 章节六：最佳/最差交易 Top 10
# ============================================================
def section_6_best_worst(df: pd.DataFrame):
    print("\n" + "=" * 70)
    print("  六、最佳/最差交易 Top 10")
    print("=" * 70)

    cols = ["序号", "交易对", "盈亏金额", "盈亏百分比", "12小时判断", "平仓原因"]
    display_cols = [c for c in cols if c in df.columns]

    print("\n  🏆 最赚钱 Top 10:")
    top10 = df.nlargest(10, "盈亏金额")
    for _, row in top10.iterrows():
        print(f"    #{int(row['序号']):>4}  {row['交易对']:<15} "
              f"{row['盈亏金额']:>+10.2f}  {row['盈亏百分比']:>+7.2f}%  "
              f"{row.get('12小时判断', 'N/A'):<8} {row['平仓原因']}")

    print("\n  💀 最亏钱 Top 10:")
    bottom10 = df.nsmallest(10, "盈亏金额")
    for _, row in bottom10.iterrows():
        print(f"    #{int(row['序号']):>4}  {row['交易对']:<15} "
              f"{row['盈亏金额']:>+10.2f}  {row['盈亏百分比']:>+7.2f}%  "
              f"{row.get('12小时判断', 'N/A'):<8} {row['平仓原因']}")


# ============================================================
# 章节七：持仓时长分布
# ============================================================
def section_7_hold_duration(df: pd.DataFrame, out_dir: Path):
    print("\n" + "=" * 70)
    print("  七、持仓时长分布")
    print("=" * 70)

    hours = df["持仓小时数"]
    bins = [0, 6, 12, 24, 48, 71, 72, float("inf")]
    labels_b = ["0-6h", "7-12h", "13-24h", "25-48h", "49-71h", "72h", ">72h"]
    df["时长分段"] = pd.cut(hours, bins=bins, labels=labels_b, right=True)

    dist = df["时长分段"].value_counts().reindex(labels_b).fillna(0).astype(int)
    total = len(df)

    print(f"  {'区间':<10} {'数量':>6} {'占比':>8} {'平均盈亏':>12} {'胜率':>8}")
    print("  " + "-" * 48)
    for seg in labels_b:
        subset = df[df["时长分段"] == seg]
        count = len(subset)
        if count == 0:
            continue
        pct = count / total * 100
        avg_pnl = subset["盈亏金额"].mean()
        wr = (subset["盈亏金额"] > 0).sum() / count * 100
        print(f"  {seg:<10} {count:>6} {pct:>7.1f}% {avg_pnl:>+11.2f} {wr:>7.1f}%")

    print(f"\n  统计: 最短 {hours.min():.1f}h | 最长 {hours.max():.1f}h | "
          f"平均 {hours.mean():.1f}h | 中位 {hours.median():.1f}h")

    # 持仓时长直方图
    fig, ax = plt.subplots(figsize=(12, 5))
    ax.hist(hours, bins=72, color="#3498db", alpha=0.7, edgecolor="white")
    ax.axvline(x=hours.median(), color="orange", linestyle="--", linewidth=2, label=f"中位数 {hours.median():.0f}h")
    ax.axvline(x=hours.mean(), color="red", linestyle="--", linewidth=2, label=f"平均 {hours.mean():.0f}h")
    ax.set_xlabel("持仓小时数")
    ax.set_ylabel("交易数量")
    ax.set_title("持仓时长分布", fontsize=14, fontweight="bold")
    ax.legend()
    fig.savefig(out_dir / "07_hold_duration.png")
    plt.close(fig)
    print(f"  📊 图表已保存: {out_dir / '07_hold_duration.png'}")


# ============================================================
# 章节八：时间合理性分析
# ============================================================
def section_8_timing(df: pd.DataFrame, out_dir: Path):
    print("\n" + "=" * 70)
    print("  八、时间合理性分析")
    print("=" * 70)

    anomalies = []

    # --- 8.1 信号时间 vs 建仓时间 ---
    print("\n  8.1 信号时间 vs 建仓时间")
    print("  " + "-" * 40)

    df["信号建仓延迟"] = (df["建仓时间"] - df["信号时间"]).dt.total_seconds() / 3600
    zero_delay = (df["信号建仓延迟"] == 0).sum()
    nonzero_delay = (df["信号建仓延迟"] != 0).sum()
    entry_before_signal = (df["信号建仓延迟"] < 0).sum()
    delay_gt_24h = (df["信号建仓延迟"] > 24).sum()

    print(f"    零延迟:             {zero_delay} / {len(df)} ({zero_delay / len(df) * 100:.1f}%)")
    print(f"    非零延迟:           {nonzero_delay}")
    print(f"    建仓早于信号 (BUG): {entry_before_signal}")
    print(f"    延迟 > 24h:         {delay_gt_24h}")

    if nonzero_delay > 0:
        delayed = df[df["信号建仓延迟"] != 0][["序号", "交易对", "信号时间", "建仓时间", "信号建仓延迟"]]
        print("\n    ⚠️ 非零延迟交易明细:")
        for _, row in delayed.iterrows():
            print(f"      #{int(row['序号'])} {row['交易对']:<15} "
                  f"信号: {row['信号时间']}  建仓: {row['建仓时间']}  延迟: {row['信号建仓延迟']:.1f}h")
            anomalies.append(f"#{int(row['序号'])} {row['交易对']} 信号→建仓延迟 {row['信号建仓延迟']:.1f}h")

    if entry_before_signal > 0:
        print("    🚨 发现建仓早于信号的 BUG 交易!")
        buggy = df[df["信号建仓延迟"] < 0]
        for _, row in buggy.iterrows():
            print(f"      #{int(row['序号'])} {row['交易对']}: 信号 {row['信号时间']} → 建仓 {row['建仓时间']}")
            anomalies.append(f"#{int(row['序号'])} {row['交易对']} 建仓早于信号 (BUG)")

    # --- 8.2 平仓时间 vs 建仓时间 ---
    print("\n  8.2 平仓时间 vs 建仓时间")
    print("  " + "-" * 40)

    df["计算持仓小时"] = (df["平仓时间"] - df["建仓时间"]).dt.total_seconds() / 3600
    df["持仓时长偏差"] = abs(df["计算持仓小时"] - df["持仓小时数"])

    checks = {
        "hold_hours == 0 (瞬间平仓)": df[df["持仓小时数"] == 0],
        "平仓早于建仓 (BUG)": df[df["计算持仓小时"] < 0],
        "同一小时平仓": df[df["计算持仓小时"] == 0],
        "hold_hours > 72h": df[df["持仓小时数"] > 72],
        "max_hold_time 但 ≠ 72h": df[(df["平仓原因"] == "max_hold_time") & (df["持仓小时数"] != 72)],
        "early_stop_loss_12h 但 ≠ 12h": df[(df["平仓原因"] == "early_stop_loss_12h") & (df["持仓小时数"] != 12)],
        "计算时长偏差 > 0.01h": df[df["持仓时长偏差"] > 0.01],
    }

    for name, subset in checks.items():
        count = len(subset)
        status = "✅" if count == 0 else "⚠️"
        print(f"    {status} {name}: {count}")
        if count > 0 and count <= 20:
            for _, row in subset.iterrows():
                print(f"        #{int(row['序号'])} {row['交易对']} "
                      f"建仓: {row['建仓时间']} → 平仓: {row['平仓时间']} "
                      f"报告: {row['持仓小时数']:.1f}h  计算: {row['计算持仓小时']:.1f}h")
                anomalies.append(f"#{int(row['序号'])} {row['交易对']} {name}")

    # backtest_end 交易
    be = df[df["平仓原因"] == "backtest_end"]
    print(f"\n    backtest_end 交易: {len(be)} 笔（回测截止强制平仓，正常）")
    if len(be) > 0:
        for _, row in be.iterrows():
            print(f"      #{int(row['序号'])} {row['交易对']:<15} "
                  f"{row['建仓时间']} → {row['平仓时间']} ({row['持仓小时数']:.0f}h)")

    # --- 8.3 各平仓原因持仓一致性 ---
    print("\n  8.3 各平仓原因持仓时长:")
    for reason in df["平仓原因"].unique():
        subset = df[df["平仓原因"] == reason]
        h = subset["持仓小时数"]
        print(f"    {reason:<25} n={len(subset):>4}  "
              f"min={h.min():.1f}h  max={h.max():.1f}h  avg={h.mean():.1f}h")

    # --- 信号延迟分布图 ---
    if nonzero_delay > 0:
        fig, ax = plt.subplots(figsize=(10, 4))
        ax.hist(df["信号建仓延迟"], bins=50, color="#e67e22", alpha=0.7)
        ax.set_xlabel("延迟 (小时)")
        ax.set_ylabel("交易数量")
        ax.set_title("信号→建仓延迟分布", fontsize=14, fontweight="bold")
        fig.savefig(out_dir / "08_signal_delay.png")
        plt.close(fig)
        print(f"  📊 图表已保存: {out_dir / '08_signal_delay.png'}")

    # --- 8.4 总结 ---
    print(f"\n  8.4 时间分析结论:")
    if len(anomalies) == 0:
        print("    ✅ 数据质量干净，未发现任何时间相关的 bug 或不合理交易")
    else:
        print(f"    ⚠️ 发现 {len(anomalies)} 个异常:")
        for a in anomalies:
            print(f"      - {a}")


# ============================================================
# 章节九：每日交易热力图 + 额外统计
# ============================================================
def section_9_daily_analysis(df: pd.DataFrame, out_dir: Path):
    print("\n" + "=" * 70)
    print("  九、每日交易分析")
    print("=" * 70)

    df["交易日"] = df["建仓时间"].dt.date
    daily = df.groupby("交易日").agg(
        交易数=("序号", "count"),
        总盈亏=("盈亏金额", "sum"),
        胜率=("盈亏金额", lambda x: (x > 0).sum() / len(x) * 100),
    ).reset_index()

    # 每日最大交易数
    max_day = daily.loc[daily["交易数"].idxmax()]
    worst_day = daily.loc[daily["总盈亏"].idxmin()]
    best_day = daily.loc[daily["总盈亏"].idxmax()]

    print(f"  活跃交易天数:     {len(daily)} 天")
    print(f"  日均交易数:       {daily['交易数'].mean():.1f}")
    print(f"  最忙碌日:         {max_day['交易日']} ({int(max_day['交易数'])} 笔)")
    print(f"  最佳日:           {best_day['交易日']} (${best_day['总盈亏']:+,.2f})")
    print(f"  最差日:           {worst_day['交易日']} (${worst_day['总盈亏']:+,.2f})")

    # 连胜/连败分析
    df_sorted = df.sort_values("建仓时间")
    wins = (df_sorted["盈亏金额"] > 0).astype(int)
    streaks = wins.groupby((wins != wins.shift()).cumsum())

    max_win_streak = 0
    max_loss_streak = 0
    for _, group in streaks:
        if group.iloc[0] == 1:
            max_win_streak = max(max_win_streak, len(group))
        else:
            max_loss_streak = max(max_loss_streak, len(group))

    print(f"  最大连胜:         {max_win_streak} 笔")
    print(f"  最大连亏:         {max_loss_streak} 笔")

    # 每日盈亏柱状图
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(16, 8))

    dates = pd.to_datetime(daily["交易日"])
    colors_bar = ["#2ecc71" if p > 0 else "#e74c3c" for p in daily["总盈亏"]]

    ax1.bar(dates, daily["总盈亏"], color=colors_bar, alpha=0.8, width=0.8)
    ax1.axhline(y=0, color="black", linestyle="-", alpha=0.3)
    ax1.set_ylabel("盈亏 ($)")
    ax1.set_title("每日盈亏", fontsize=14, fontweight="bold")
    ax1.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    ax1.xaxis.set_major_locator(mdates.WeekdayLocator(interval=1))
    ax1.tick_params(axis="x", rotation=45)
    ax1.grid(True, alpha=0.3)

    ax2.bar(dates, daily["交易数"], color="#3498db", alpha=0.7, width=0.8)
    ax2.set_ylabel("交易数量")
    ax2.set_title("每日交易数量", fontsize=14, fontweight="bold")
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    ax2.xaxis.set_major_locator(mdates.WeekdayLocator(interval=1))
    ax2.tick_params(axis="x", rotation=45)
    ax2.grid(True, alpha=0.3)

    plt.tight_layout()
    fig.savefig(out_dir / "09_daily_analysis.png")
    plt.close(fig)
    print(f"  📊 图表已保存: {out_dir / '09_daily_analysis.png'}")

    # 建仓小时分布（UTC）
    fig, ax = plt.subplots(figsize=(10, 4))
    hour_counts = df["建仓时间"].dt.hour.value_counts().sort_index()
    ax.bar(hour_counts.index, hour_counts.values, color="#9b59b6", alpha=0.7)
    ax.set_xlabel("小时 (UTC)")
    ax.set_ylabel("交易数量")
    ax.set_title("建仓时间分布（按小时）", fontsize=14, fontweight="bold")
    ax.set_xticks(range(24))
    fig.savefig(out_dir / "09_entry_hour_dist.png")
    plt.close(fig)
    print(f"  📊 图表已保存: {out_dir / '09_entry_hour_dist.png'}")


# ============================================================
# 章节十：数据质量检查
# ============================================================
def section_10_data_quality(df: pd.DataFrame):
    print("\n" + "=" * 70)
    print("  十、数据质量检查")
    print("=" * 70)

    issues = []

    # 检查买卖量数据
    vol_cols = ["当日买量倍数", "当日卖量倍数", "买卖量比值", "买量加速度"]
    for col in vol_cols:
        if col in df.columns:
            nonzero = (df[col] != 0).sum()
            total = len(df)
            status = "✅" if nonzero > 0 else "⚠️"
            print(f"  {status} {col}: {nonzero}/{total} 有数据")
            if nonzero == 0:
                issues.append(f"{col} 全部为 0 — 风控过滤器可能未接入数据源")

    # 检查分析列
    analysis_cols = ["2h收盘价", "2h涨幅%", "12h收盘价", "12h涨幅%",
                     "24h收盘价", "24h涨幅%", "72h最大跌幅%", "最大跌幅%"]
    for col in analysis_cols:
        if col in df.columns:
            valid = df[col].notna() & (df[col] != 0)
            status = "✅" if valid.sum() > 0 else "⚠️"
            print(f"  {status} {col}: {valid.sum()}/{len(df)} 有数据")
            if valid.sum() == 0:
                issues.append(f"{col} 全部为空 — generate_report 未填充此字段")

    # 检查卖量暴涨倍数
    surge_col = "卖量暴涨倍数"
    if surge_col in df.columns:
        print(f"  ✅ {surge_col}: min={df[surge_col].min():.1f}x  "
              f"max={df[surge_col].max():.1f}x  avg={df[surge_col].mean():.1f}x")

    # 检查重复交易
    dupes = df.duplicated(subset=["交易对", "建仓时间"], keep=False)
    dupe_count = dupes.sum()
    if dupe_count > 0:
        print(f"  ⚠️ 发现 {dupe_count} 笔可能重复的交易（同币种同时间建仓）")
        issues.append(f"{dupe_count} 笔疑似重复交易")
    else:
        print(f"  ✅ 无重复交易")

    if issues:
        print(f"\n  ⚠️ 共 {len(issues)} 个数据问题:")
        for i, issue in enumerate(issues, 1):
            print(f"    {i}. {issue}")
    else:
        print("\n  ✅ 数据质量全部通过")


# ============================================================
# 综合图表: 多维仪表盘
# ============================================================
def generate_dashboard(df: pd.DataFrame, out_dir: Path, overview: dict):
    """生成综合仪表盘"""
    fig = plt.figure(figsize=(20, 14))
    fig.suptitle("Surge Short V2 回测分析仪表盘", fontsize=18, fontweight="bold", y=0.98)

    gs = fig.add_gridspec(3, 3, hspace=0.35, wspace=0.3)

    # 1. 资金曲线 (占 2 列)
    ax1 = fig.add_subplot(gs[0, :2])
    initial = df.iloc[0]["余额"] - df.iloc[0]["盈亏金额"]
    equity = pd.concat([pd.Series([initial]), df["余额"]]).reset_index(drop=True)
    times = pd.concat([pd.Series([df.iloc[0]["建仓时间"]]), df["平仓时间"]]).reset_index(drop=True)
    ax1.plot(times, equity, color="#2c3e50", linewidth=1)
    ax1.fill_between(times, equity, alpha=0.1, color="#3498db")
    ax1.set_title(f"资金曲线  |  ${initial:,.0f} → ${overview['final']:,.0f}  ({overview['total_return']:+.1f}%)")
    ax1.yaxis.set_major_formatter(FuncFormatter(lambda x, _: f"${x:,.0f}"))
    ax1.grid(True, alpha=0.3)

    # 2. KPI 卡片
    ax2 = fig.add_subplot(gs[0, 2])
    ax2.axis("off")
    kpi_text = (
        f"总交易: {overview['n']}\n"
        f"胜率: {overview['win_rate']:.1f}%\n"
        f"总收益: ${overview['total_pnl']:+,.0f}\n"
        f"最大回撤: {overview['max_dd']:.1f}%\n"
        f"峰值余额: ${overview['peak_balance']:,.0f}"
    )
    ax2.text(0.5, 0.5, kpi_text, transform=ax2.transAxes, fontsize=14,
             verticalalignment="center", horizontalalignment="center",
             bbox=dict(boxstyle="round,pad=0.5", facecolor="#ecf0f1", alpha=0.8),
             family="monospace")
    ax2.set_title("核心指标")

    # 3. 平仓原因饼图
    ax3 = fig.add_subplot(gs[1, 0])
    reasons = df["平仓原因"].value_counts()
    colors = [COLORS.get(r, "#999") for r in reasons.index]
    ax3.pie(reasons.values, labels=reasons.index, autopct="%1.0f%%",
            colors=colors, textprops={"fontsize": 8}, startangle=140)
    ax3.set_title("平仓原因")

    # 4. 盈亏分布直方图
    ax4 = fig.add_subplot(gs[1, 1])
    pnl_pct = df["盈亏百分比"]
    ax4.hist(pnl_pct, bins=50, color="#3498db", alpha=0.7, edgecolor="white")
    ax4.axvline(x=0, color="black", linestyle="--")
    ax4.axvline(x=pnl_pct.median(), color="orange", linestyle="--", label=f"中位数 {pnl_pct.median():.1f}%")
    ax4.set_title("盈亏百分比分布")
    ax4.set_xlabel("盈亏 (%)")
    ax4.legend(fontsize=8)

    # 5. 持仓时长直方图
    ax5 = fig.add_subplot(gs[1, 2])
    ax5.hist(df["持仓小时数"], bins=72, color="#9b59b6", alpha=0.7)
    ax5.set_title("持仓时长分布")
    ax5.set_xlabel("小时")

    # 6. 每日盈亏
    ax6 = fig.add_subplot(gs[2, :2])
    df_tmp = df.copy()
    df_tmp["交易日"] = df_tmp["建仓时间"].dt.date
    daily_pnl = df_tmp.groupby("交易日")["盈亏金额"].sum()
    dates = pd.to_datetime(daily_pnl.index)
    colors_daily = ["#2ecc71" if p > 0 else "#e74c3c" for p in daily_pnl.values]
    ax6.bar(dates, daily_pnl.values, color=colors_daily, alpha=0.8, width=0.8)
    ax6.axhline(y=0, color="black", linestyle="-", alpha=0.3)
    ax6.set_title("每日盈亏")
    ax6.set_ylabel("$")
    ax6.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    ax6.tick_params(axis="x", rotation=45)
    ax6.grid(True, alpha=0.3)

    # 7. 卖量暴涨倍数 vs 盈亏
    ax7 = fig.add_subplot(gs[2, 2])
    scatter_colors = ["#2ecc71" if p > 0 else "#e74c3c" for p in df["盈亏金额"]]
    ax7.scatter(df["卖量暴涨倍数"], df["盈亏百分比"], c=scatter_colors, alpha=0.4, s=15)
    ax7.axhline(y=0, color="black", linestyle="--", alpha=0.3)
    ax7.set_xlabel("卖量暴涨倍数")
    ax7.set_ylabel("盈亏 (%)")
    ax7.set_title("暴涨倍数 vs 盈亏")
    ax7.grid(True, alpha=0.3)

    fig.savefig(out_dir / "00_dashboard.png")
    plt.close(fig)
    print(f"\n  📊 综合仪表盘: {out_dir / '00_dashboard.png'}")


# ============================================================
# 主入口
# ============================================================
# 项目根目录 (duo/)
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
REPORTS_DIR = PROJECT_ROOT / "reports"
ANALYSIS_OUTPUT_DIR = PROJECT_ROOT / "analysis" / "output"


def main():
    if len(sys.argv) < 2:
        # 自动在 reports/ 目录找最新的 backtest_report CSV
        csvs = sorted(REPORTS_DIR.glob("backtest_report_*.csv"))
        if csvs:
            csv_path = str(csvs[-1])
            print(f"  自动选择最新报告: {csv_path}")
        else:
            print(f"用法: python analyze_backtest.py <backtest_report.csv>")
            print(f"  报告目录: {REPORTS_DIR}")
            sys.exit(1)
    else:
        csv_path = sys.argv[1]
        # 如果传入的是相对文件名，尝试在 reports/ 下查找
        if not os.path.exists(csv_path) and not os.path.isabs(csv_path):
            alt_path = REPORTS_DIR / csv_path
            if alt_path.exists():
                csv_path = str(alt_path)

    if not os.path.exists(csv_path):
        print(f"错误: 文件不存在 {csv_path}")
        sys.exit(1)

    # 输出目录: analysis/output/<report_stem>/
    stem = Path(csv_path).stem
    out_dir = ANALYSIS_OUTPUT_DIR / stem
    out_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 70)
    print(f"  📊 Surge Short V2 回测分析")
    print(f"  文件: {csv_path}")
    print(f"  输出: {out_dir}/")
    print("=" * 70)

    df = load_report(csv_path)
    print(f"  加载 {len(df)} 笔交易")

    # 运行所有分析章节
    overview = section_1_overview(df)
    section_2_exit_reasons(df, out_dir)
    section_3_strength(df, out_dir)
    section_4_monthly(df, out_dir)
    section_5_equity_curve(df, out_dir)
    section_6_best_worst(df)
    section_7_hold_duration(df, out_dir)
    section_8_timing(df, out_dir)
    section_9_daily_analysis(df, out_dir)
    section_10_data_quality(df)
    generate_dashboard(df, out_dir, overview)

    print("\n" + "=" * 70)
    print("  ✅ 分析完成!")
    print(f"  📁 所有图表已保存至: {out_dir}/")
    print("=" * 70)


if __name__ == "__main__":
    main()
