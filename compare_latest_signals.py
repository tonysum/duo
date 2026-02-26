#!/usr/bin/env python3
"""对比最新的Engine和Standalone CSV报告"""

import csv
from pathlib import Path

# 使用最新的CSV文件
engine_csv = Path("/Users/tony/Documents/crypto/duo/reports/hm1l_signal_20260217_075548.csv")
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
print("📊 最新对比结果 (修改后)")
print("=" * 80)

print(f"\n📋 信号数量:")
print(f"  Engine (修改后): {len(engine_signals)} signals")
print(f"  Standalone: {len(standalone_signals)} signals")
print(f"  差异: {abs(len(engine_signals) - len(standalone_signals))} signals")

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

if only_in_engine:
    print(f"\n⚠️  仅在 Engine 版本中的信号 (前10个):")
    for i, key in enumerate(sorted(only_in_engine)[:10], 1):
        signal = engine_keys[key]
        surge = signal.get('buy_surge_ratio', 'N/A')
        status = signal.get('status', 'N/A')
        print(f"  {i}. {key} (surge: {surge}, status: {status})")

if only_in_standalone:
    print(f"\n⚠️  仅在 Standalone 版本中的信号 (前10个):")
    for i, key in enumerate(sorted(only_in_standalone)[:10], 1):
        signal = standalone_keys[key]
        surge = signal.get('buy_surge_ratio', 'N/A')
        status = signal.get('status', 'N/A')
        print(f"  {i}. {key} (surge: {surge}, status: {status})")

print("\n" + "=" * 80)

# 如果差异很小,显示成功信息
if abs(len(engine_signals) - len(standalone_signals)) <= 5:
    print("✅ 成功! 两个版本的信号数量基本一致 (差异 ≤ 5)")
else:
    print(f"⚠️  仍有差异: {abs(len(engine_signals) - len(standalone_signals))} 个信号")
