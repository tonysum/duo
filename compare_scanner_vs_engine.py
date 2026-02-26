#!/usr/bin/env python3
"""
对比 Scanner 原始信号和 Engine 实际记录的信号
找出哪些信号被过滤掉了
"""

import csv
from pathlib import Path
from collections import defaultdict

def read_scanner_signals(csv_file):
    """读取 Scanner 原始信号"""
    signals = []
    with open(csv_file, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            signals.append(row)
    return signals

def read_engine_signals(csv_file):
    """读取 Engine 记录的信号"""
    signals = []
    with open(csv_file, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            signals.append(row)
    return signals

def get_signal_key(signal, is_scanner=False):
    """生成信号的唯一键"""
    symbol = signal.get('symbol', '')
    if is_scanner:
        signal_time = signal.get('signal_time', '')
    else:
        signal_time = signal.get('signal_time', '')
    return f"{symbol}@{signal_time}"

# 读取文件
scanner_csv = "reports/scanner_signals_raw.csv"
engine_csv = "reports/hm1l_signal_20260217_085556.csv"

print("📊 读取文件...")
scanner_signals = read_scanner_signals(scanner_csv)
engine_signals = read_engine_signals(engine_csv)

print(f"Scanner 原始信号: {len(scanner_signals)}")
print(f"Engine 记录信号: {len(engine_signals)}")
print()

# 创建字典
scanner_dict = {get_signal_key(s, is_scanner=True): s for s in scanner_signals}
engine_dict = {get_signal_key(s, is_scanner=False): s for s in engine_signals}

# 找出差异
only_in_scanner = set(scanner_dict.keys()) - set(engine_dict.keys())
only_in_engine = set(engine_dict.keys()) - set(scanner_dict.keys())
common = set(scanner_dict.keys()) & set(engine_dict.keys())

print("=" * 100)
print("📋 对比结果")
print("=" * 100)
print(f"Scanner 扫描到的信号:  {len(scanner_signals)}")
print(f"Engine 记录的信号:     {len(engine_signals)}")
print(f"共同信号:              {len(common)}")
print(f"仅在 Scanner:          {len(only_in_scanner)} (被 Engine 过滤掉)")
print(f"仅在 Engine:           {len(only_in_engine)} (不应该出现!)")
print()

# 计算过滤率
filter_rate = len(only_in_scanner) / len(scanner_signals) * 100 if scanner_signals else 0
print(f"⚠️  信号过滤率: {filter_rate:.1f}% ({len(only_in_scanner)}/{len(scanner_signals)})")
print()

# 分析被过滤的信号
if only_in_scanner:
    print("=" * 100)
    print("🔴 被 Engine 过滤掉的信号 (前30个,按倍数排序)")
    print("=" * 100)
    
    filtered_signals = [(key, scanner_dict[key]) for key in only_in_scanner]
    filtered_signals.sort(key=lambda x: float(x[1]['surge_ratio']), reverse=True)
    
    print(f"{'排名':<4} {'交易对':<12} {'信号时间':<20} {'倍数':<10}")
    print("-" * 60)
    for i, (key, sig) in enumerate(filtered_signals[:30], 1):
        symbol = sig['symbol']
        signal_time = sig['signal_time']
        surge = float(sig['surge_ratio'])
        print(f"{i:<4} {symbol:<12} {signal_time:<20} {surge:<10.2f}")
    
    if len(filtered_signals) > 30:
        print(f"... 还有 {len(filtered_signals) - 30} 个被过滤的信号")
    print()

# 按日期统计过滤情况
print("=" * 100)
print("📅 按日期统计过滤情况")
print("=" * 100)

scanner_by_date = defaultdict(int)
engine_by_date = defaultdict(int)

for sig in scanner_signals:
    date = sig['signal_time'][:10]
    scanner_by_date[date] += 1

for sig in engine_signals:
    date = sig['signal_time'][:10]
    engine_by_date[date] += 1

print(f"{'日期':<12} {'Scanner':<10} {'Engine':<10} {'过滤':<10} {'过滤率':<10}")
print("-" * 60)

for date in sorted(scanner_by_date.keys()):
    scanner_count = scanner_by_date[date]
    engine_count = engine_by_date.get(date, 0)
    filtered = scanner_count - engine_count
    filter_pct = (filtered / scanner_count * 100) if scanner_count > 0 else 0
    print(f"{date:<12} {scanner_count:<10} {engine_count:<10} {filtered:<10} {filter_pct:<10.1f}%")

print()

# 高倍数信号分析
print("=" * 100)
print("🔥 高倍数信号分析 (surge >= 30x)")
print("=" * 100)

high_surge_scanner = [(key, sig) for key, sig in scanner_dict.items() 
                      if float(sig['surge_ratio']) >= 30]
high_surge_engine = [(key, sig) for key, sig in engine_dict.items() 
                     if float(sig.get('buy_surge_ratio', 0)) >= 30]

print(f"Scanner 检测到的高倍数信号: {len(high_surge_scanner)}")
print(f"Engine 记录的高倍数信号:    {len(high_surge_engine)}")
print(f"丢失的高倍数信号:           {len(high_surge_scanner) - len(high_surge_engine)}")
print()

# 列出丢失的高倍数信号
high_surge_filtered = [item for item in high_surge_scanner if item[0] in only_in_scanner]
if high_surge_filtered:
    print("🚨 被过滤掉的高倍数信号:")
    high_surge_filtered.sort(key=lambda x: float(x[1]['surge_ratio']), reverse=True)
    for key, sig in high_surge_filtered[:20]:
        symbol = sig['symbol']
        signal_time = sig['signal_time']
        surge = float(sig['surge_ratio'])
        print(f"  {symbol:<12} @ {signal_time}  {surge:.2f}x")

print()
print("=" * 100)
print("✅ 对比完成!")
print("=" * 100)
