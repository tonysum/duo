#!/usr/bin/env python3
"""对比最新的 Engine 和 Standalone 信号报告"""

import csv
from pathlib import Path
from collections import defaultdict
import glob

# 自动找到最新的文件
reports_dir = Path("/Users/tony/Documents/crypto/duo/reports")

engine_files = sorted(reports_dir.glob("hm1l_signal_*.csv"), key=lambda x: x.stat().st_mtime, reverse=True)
standalone_files = sorted(reports_dir.glob("hm1l_standalone_signal_*.csv"), key=lambda x: x.stat().st_mtime, reverse=True)

if not engine_files:
    print("❌ 未找到 Engine 信号文件")
    exit(1)

if not standalone_files:
    print("❌ 未找到 Standalone 信号文件")
    print("请先运行 Standalone 版本的回测")
    exit(1)

engine_csv = engine_files[0]
standalone_csv = standalone_files[0]

print(f"📊 对比文件:")
print(f"  Engine:     {engine_csv.name}")
print(f"  Standalone: {standalone_csv.name}")
print()

def read_signals(csv_file):
    signals = []
    with open(csv_file, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            signals.append(row)
    return signals

engine_signals = read_signals(engine_csv)
standalone_signals = read_signals(standalone_csv)

print("=" * 80)
print("📋 信号数量对比")
print("=" * 80)
print(f"Engine:      {len(engine_signals)} signals")
print(f"Standalone:  {len(standalone_signals)} signals")
diff = len(engine_signals) - len(standalone_signals)
print(f"差异:        {diff:+d} signals ({abs(diff)/max(len(engine_signals), len(standalone_signals))*100:.1f}%)")
print()

# 创建信号键
def get_signal_key(signal):
    symbol = signal.get('symbol', '')
    signal_time = signal.get('signal_time', '')
    return f"{symbol}@{signal_time}"

engine_dict = {get_signal_key(s): s for s in engine_signals}
standalone_dict = {get_signal_key(s): s for s in standalone_signals}

only_in_engine = set(engine_dict.keys()) - set(standalone_dict.keys())
only_in_standalone = set(standalone_dict.keys()) - set(engine_dict.keys())
common = set(engine_dict.keys()) & set(standalone_dict.keys())

print("=" * 80)
print("🔍 信号对比")
print("=" * 80)
print(f"共同信号:        {len(common)} ({len(common)/max(len(engine_signals), len(standalone_signals))*100:.1f}%)")
print(f"仅在 Engine:     {len(only_in_engine)}")
print(f"仅在 Standalone: {len(only_in_standalone)}")
print()

if only_in_engine:
    print(f"⚠️  仅在 Engine 版本中的信号 (前20个):")
    for i, key in enumerate(sorted(only_in_engine)[:20], 1):
        signal = engine_dict[key]
        surge = signal.get('buy_surge_ratio', 'N/A')
        status = signal.get('status', 'N/A')
        print(f"  {i:2d}. {key:<40} surge: {surge:>6}, status: {status}")
    if len(only_in_engine) > 20:
        print(f"  ... 还有 {len(only_in_engine) - 20} 个信号")
    print()

if only_in_standalone:
    print(f"⚠️  仅在 Standalone 版本中的信号 (前20个):")
    for i, key in enumerate(sorted(only_in_standalone)[:20], 1):
        signal = standalone_dict[key]
        surge = signal.get('buy_surge_ratio', 'N/A')
        status = signal.get('status', 'N/A')
        print(f"  {i:2d}. {key:<40} surge: {surge:>6}, status: {status}")
    if len(only_in_standalone) > 20:
        print(f"  ... 还有 {len(only_in_standalone) - 20} 个信号")
    print()

# 统计状态分布
print("=" * 80)
print("📊 状态分布对比")
print("=" * 80)

engine_status_count = defaultdict(int)
standalone_status_count = defaultdict(int)

for sig in engine_signals:
    engine_status_count[sig.get('status', 'unknown')] += 1

for sig in standalone_signals:
    standalone_status_count[sig.get('status', 'unknown')] += 1

all_statuses = sorted(set(engine_status_count.keys()) | set(standalone_status_count.keys()))

print(f"{'状态':<40} {'Engine':>10} {'Standalone':>12} {'差异':>8}")
print("-" * 80)
for status in all_statuses:
    e_count = engine_status_count[status]
    s_count = standalone_status_count[status]
    diff = e_count - s_count
    diff_str = f"{diff:+d}" if diff != 0 else "0"
    print(f"{status:<40} {e_count:>10} {s_count:>12} {diff_str:>8}")

print()
print("=" * 80)

# 最终结论
if abs(len(engine_signals) - len(standalone_signals)) <= 5:
    print(f"✅ 非常接近! 差异仅 {abs(len(engine_signals) - len(standalone_signals))} 个信号 (< 2%)")
elif abs(diff) / max(len(engine_signals), len(standalone_signals)) < 0.05:
    print(f"✅ 基本一致! 差异 {abs(diff)} 个信号 ({abs(diff)/max(len(engine_signals), len(standalone_signals))*100:.1f}%)")
else:
    print(f"⚠️  有明显差异: {abs(diff)} 个信号 ({abs(diff)/max(len(engine_signals), len(standalone_signals))*100:.1f}%)")
