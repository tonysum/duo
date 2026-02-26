#!/usr/bin/env python3
"""重新分析信号差异 - 正确版本"""

import csv
from pathlib import Path
from collections import defaultdict, Counter

engine_csv = Path("/Users/tony/Documents/crypto/duo/reports/hm1l_signal_20260217_072500.csv")
standalone_csv = Path("/Users/tony/Documents/crypto/duo/reports/hm1l_standalone_signal_20260217_072659.csv")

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
print("📊 信号差异分析 - 修正版")
print("=" * 80)

print(f"\n📋 基本统计:")
print(f"  Engine: {len(engine_signals)} signals")
print(f"  Standalone: {len(standalone_signals)} signals")
print(f"  差异: {len(engine_signals) - len(standalone_signals)} signals")

# 按状态分组
def count_by_status(signals):
    return Counter(s.get('status', '') for s in signals)

engine_status = count_by_status(engine_signals)
standalone_status = count_by_status(standalone_signals)

print(f"\n📊 按状态分组:")
print(f"  Engine:")
for status, count in engine_status.most_common():
    print(f"    {status}: {count}")

print(f"  Standalone:")
for status, count in standalone_status.most_common():
    print(f"    {status}: {count}")

# 创建信号键
def get_signal_key(signal):
    symbol = signal.get('symbol', '')
    signal_time = signal.get('signal_time', '')
    return f"{symbol}@{signal_time}"

engine_keys = {get_signal_key(s): s for s in engine_signals}
standalone_keys = {get_signal_key(s): s for s in standalone_signals}

only_in_engine = set(engine_keys.keys()) - set(standalone_keys.keys())
only_in_standalone = set(standalone_keys.keys()) - set(engine_keys.keys())
common = set(engine_keys.keys()) & set(standalone_keys.keys())

print(f"\n🔍 信号对比:")
print(f"  共同信号: {len(common)}")
print(f"  仅在 Engine: {len(only_in_engine)}")
print(f"  仅在 Standalone: {len(only_in_standalone)}")

# 分析仅在Engine中的信号
if only_in_engine:
    print(f"\n⚠️  仅在 Engine 版本中的信号 (前20个):")
    for i, key in enumerate(sorted(only_in_engine)[:20], 1):
        signal = engine_keys[key]
        surge = signal.get('buy_surge_ratio', 'N/A')
        status = signal.get('status', 'N/A')
        note = signal.get('note', '')[:50]
        print(f"  {i}. {key}")
        print(f"      surge: {surge}, status: {status}")
        if note:
            print(f"      note: {note}")

# 分析仅在Standalone中的信号
if only_in_standalone:
    print(f"\n⚠️  仅在 Standalone 版本中的信号:")
    for i, key in enumerate(sorted(only_in_standalone), 1):
        signal = standalone_keys[key]
        surge = signal.get('buy_surge_ratio', 'N/A')
        status = signal.get('status', 'N/A')
        note = signal.get('note', '')[:50]
        print(f"  {i}. {key}")
        print(f"      surge: {surge}, status: {status}")
        if note:
            print(f"      note: {note}")

# 检查时间分布
print(f"\n📅 时间分布:")
def get_hour_distribution(signals):
    hours = defaultdict(int)
    for s in signals:
        signal_time = s.get('signal_time', '')
        if signal_time:
            hour = signal_time.split(' ')[1].split(':')[0] if ' ' in signal_time else ''
            if hour:
                hours[hour] += 1
    return hours

engine_hours = get_hour_distribution(engine_signals)
standalone_hours = get_hour_distribution(standalone_signals)

print(f"  Engine 小时分布 (前5):")
for hour, count in sorted(engine_hours.items(), key=lambda x: -x[1])[:5]:
    print(f"    {hour}:00 - {count} signals")

print(f"  Standalone 小时分布 (前5):")
for hour, count in sorted(standalone_hours.items(), key=lambda x: -x[1])[:5]:
    print(f"    {hour}:00 - {count} signals")

print("\n" + "=" * 80)
