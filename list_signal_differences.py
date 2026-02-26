#!/usr/bin/env python3
"""详细列出两个版本的差异信号"""

import csv
from pathlib import Path
from datetime import datetime

# 自动找到最新的文件
reports_dir = Path("/Users/tony/Documents/crypto/duo/reports")

engine_files = sorted(reports_dir.glob("hm1l_signal_*.csv"), key=lambda x: x.stat().st_mtime, reverse=True)
standalone_files = sorted(reports_dir.glob("hm1l_standalone_signal_*.csv"), key=lambda x: x.stat().st_mtime, reverse=True)

if not engine_files or not standalone_files:
    print("❌ 未找到信号文件")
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

# 创建信号键
def get_signal_key(signal):
    symbol = signal.get('symbol', '')
    signal_time = signal.get('signal_time', '')
    return f"{symbol}@{signal_time}"

engine_dict = {get_signal_key(s): s for s in engine_signals}
standalone_dict = {get_signal_key(s): s for s in standalone_signals}

only_in_engine = set(engine_dict.keys()) - set(standalone_dict.keys())
only_in_standalone = set(standalone_dict.keys()) - set(engine_dict.keys())

print("=" * 100)
print("🔴 仅在 Engine 版本中的信号 (共 {} 个)".format(len(only_in_engine)))
print("=" * 100)
print()

if only_in_engine:
    print(f"{'序号':<4} {'交易对':<12} {'信号时间':<20} {'倍数':<8} {'信号价格':<12} {'状态':<30} {'备注':<20}")
    print("-" * 100)
    for i, key in enumerate(sorted(only_in_engine), 1):
        signal = engine_dict[key]
        symbol = signal.get('symbol', '')
        signal_time = signal.get('signal_time', '')
        surge = signal.get('buy_surge_ratio', 'N/A')
        price = signal.get('signal_price', 'N/A')
        status = signal.get('status', 'N/A')
        note = signal.get('note', '')
        
        try:
            surge_float = float(surge)
            surge_str = f"{surge_float:.2f}x"
        except:
            surge_str = surge
            
        print(f"{i:<4} {symbol:<12} {signal_time:<20} {surge_str:<8} {price:<12} {status:<30} {note:<20}")
else:
    print("  (无)")

print()
print("=" * 100)
print("🔵 仅在 Standalone 版本中的信号 (共 {} 个)".format(len(only_in_standalone)))
print("=" * 100)
print()

if only_in_standalone:
    print(f"{'序号':<4} {'交易对':<12} {'信号时间':<20} {'倍数':<8} {'信号价格':<12} {'状态':<30} {'备注':<40}")
    print("-" * 120)
    for i, key in enumerate(sorted(only_in_standalone), 1):
        signal = standalone_dict[key]
        symbol = signal.get('symbol', '')
        signal_time = signal.get('signal_time', '')
        surge = signal.get('buy_surge_ratio', 'N/A')
        price = signal.get('signal_price', 'N/A')
        status = signal.get('status', 'N/A')
        note = signal.get('note', '')
        
        try:
            surge_float = float(surge)
            surge_str = f"{surge_float:.2f}x"
        except:
            surge_str = surge
            
        print(f"{i:<4} {symbol:<12} {signal_time:<20} {surge_str:<8} {price:<12} {status:<30} {note:<40}")
else:
    print("  (无)")

print()
print("=" * 100)
print("📊 差异统计")
print("=" * 100)
print(f"仅在 Engine:     {len(only_in_engine)} 个信号")
print(f"仅在 Standalone: {len(only_in_standalone)} 个信号")
print(f"总差异:          {len(only_in_engine) + len(only_in_standalone)} 个信号")
print()

# 按状态分类差异信号
print("=" * 100)
print("📋 差异信号按状态分类")
print("=" * 100)
print()

# Engine 独有信号的状态分布
print("🔴 Engine 独有信号状态分布:")
engine_status_dist = {}
for key in only_in_engine:
    status = engine_dict[key].get('status', 'unknown')
    engine_status_dist[status] = engine_status_dist.get(status, 0) + 1

for status, count in sorted(engine_status_dist.items(), key=lambda x: -x[1]):
    print(f"  {status:<40} {count:>3} 个")

print()

# Standalone 独有信号的状态分布
print("🔵 Standalone 独有信号状态分布:")
standalone_status_dist = {}
for key in only_in_standalone:
    status = standalone_dict[key].get('status', 'unknown')
    standalone_status_dist[status] = standalone_status_dist.get(status, 0) + 1

for status, count in sorted(standalone_status_dist.items(), key=lambda x: -x[1]):
    print(f"  {status:<40} {count:>3} 个")

print()

# 高倍数信号分析
print("=" * 100)
print("🔥 高倍数差异信号 (surge >= 30x)")
print("=" * 100)
print()

high_surge_engine = []
high_surge_standalone = []

for key in only_in_engine:
    signal = engine_dict[key]
    try:
        surge = float(signal.get('buy_surge_ratio', 0))
        if surge >= 30:
            high_surge_engine.append((key, surge, signal))
    except:
        pass

for key in only_in_standalone:
    signal = standalone_dict[key]
    try:
        surge = float(signal.get('buy_surge_ratio', 0))
        if surge >= 30:
            high_surge_standalone.append((key, surge, signal))
    except:
        pass

if high_surge_engine:
    print("🔴 Engine 独有的高倍数信号:")
    for key, surge, signal in sorted(high_surge_engine, key=lambda x: -x[1]):
        print(f"  {key:<40} {surge:>6.2f}x  status: {signal.get('status', 'N/A')}")
    print()

if high_surge_standalone:
    print("🔵 Standalone 独有的高倍数信号:")
    for key, surge, signal in sorted(high_surge_standalone, key=lambda x: -x[1]):
        print(f"  {key:<40} {surge:>6.2f}x  status: {signal.get('status', 'N/A')}")
    print()

if not high_surge_engine and not high_surge_standalone:
    print("  (无高倍数差异信号)")
    print()
