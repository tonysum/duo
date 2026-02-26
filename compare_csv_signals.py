#!/usr/bin/env python3
"""比较两个CSV信号报告的差异"""

import csv
from pathlib import Path
from collections import defaultdict

# CSV文件路径
engine_csv = Path("/Users/tony/Documents/crypto/duo/reports/hm1l_signal_20260217_072500.csv")
standalone_csv = Path("/Users/tony/Documents/crypto/duo/reports/hm1l_standalone_signal_20260217_072659.csv")

print("=" * 80)
print("📊 比较两个CSV信号报告")
print("=" * 80)

# 读取CSV文件
def read_signals(csv_file):
    signals = []
    with open(csv_file, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            signals.append(row)
    return signals

engine_signals = read_signals(engine_csv)
standalone_signals = read_signals(standalone_csv)

print(f"\n📋 Engine 版本: {len(engine_signals)} 个信号")
print(f"📋 Standalone 版本: {len(standalone_signals)} 个信号")
print(f"📊 差异: {abs(len(engine_signals) - len(standalone_signals))} 个信号")

# 提取信号的关键信息用于比较
def get_signal_key(signal):
    """生成信号的唯一标识"""
    symbol = signal.get('symbol', signal.get('交易对', ''))
    signal_time = signal.get('signal_time', signal.get('signal_date', signal.get('信号时间', '')))
    return f"{symbol}@{signal_time}"

# 创建信号集合
engine_keys = {get_signal_key(s): s for s in engine_signals}
standalone_keys = {get_signal_key(s): s for s in standalone_signals}

# 找出差异
only_in_engine = set(engine_keys.keys()) - set(standalone_keys.keys())
only_in_standalone = set(standalone_keys.keys()) - set(engine_keys.keys())
common = set(engine_keys.keys()) & set(standalone_keys.keys())

print(f"\n🔹 共同信号: {len(common)}")
print(f"🔹 仅在 Engine: {len(only_in_engine)}")
print(f"🔹 仅在 Standalone: {len(only_in_standalone)}")

if only_in_engine:
    print(f"\n⚠️  仅在 Engine 版本中的信号 (前10个):")
    for i, key in enumerate(sorted(only_in_engine)[:10], 1):
        signal = engine_keys[key]
        surge = signal.get('buy_surge_ratio', signal.get('卖量暴涨倍数', 'N/A'))
        print(f"  {i}. {key} (surge: {surge})")

if only_in_standalone:
    print(f"\n⚠️  仅在 Standalone 版本中的信号 (前10个):")
    for i, key in enumerate(sorted(only_in_standalone)[:10], 1):
        signal = standalone_keys[key]
        surge = signal.get('buy_surge_ratio', signal.get('卖量暴涨倍数', 'N/A'))
        print(f"  {i}. {key} (surge: {surge})")

# 检查时间范围
print(f"\n📅 时间范围检查:")
if engine_signals:
    first_engine = engine_signals[0]
    last_engine = engine_signals[-1]
    print(f"  Engine: {get_signal_key(first_engine).split('@')[1]} ~ {get_signal_key(last_engine).split('@')[1]}")

if standalone_signals:
    first_standalone = standalone_signals[0]
    last_standalone = standalone_signals[-1]
    print(f"  Standalone: {get_signal_key(first_standalone).split('@')[1]} ~ {get_signal_key(last_standalone).split('@')[1]}")

print("\n" + "=" * 80)
