#!/usr/bin/env python3
"""对比 2025-12-11 这一天的信号差异"""

import csv
from pathlib import Path

engine_csv = Path("/Users/tony/Documents/crypto/duo/reports/hm1l_signal_20260217_085556.csv")
standalone_csv = Path("/Users/tony/Documents/crypto/duo/reports/hm1l_standalone_signal_20260217_090316.csv")

def read_signals_for_date(csv_file, date_str):
    signals = []
    with open(csv_file, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get('signal_time', '').startswith(date_str):
                signals.append(row)
    return signals

date = "2025-12-11"
engine_signals = read_signals_for_date(engine_csv, date)
standalone_signals = read_signals_for_date(standalone_csv, date)

print(f"=" * 100)
print(f"📅 {date} 信号对比")
print(f"=" * 100)
print(f"Engine:      {len(engine_signals)} signals")
print(f"Standalone:  {len(standalone_signals)} signals")
print(f"差异:        {len(standalone_signals) - len(engine_signals)} signals")
print()

# 创建信号字典
def get_signal_dict(signals):
    return {s['symbol']: s for s in signals}

engine_dict = get_signal_dict(engine_signals)
standalone_dict = get_signal_dict(standalone_signals)

only_in_engine = set(engine_dict.keys()) - set(standalone_dict.keys())
only_in_standalone = set(standalone_dict.keys()) - set(engine_dict.keys())
common = set(engine_dict.keys()) & set(standalone_dict.keys())

print(f"共同信号:        {len(common)}")
print(f"仅在 Engine:     {len(only_in_engine)}")
print(f"仅在 Standalone: {len(only_in_standalone)}")
print()

if only_in_standalone:
    print("🔵 仅在 Standalone 版本中的信号:")
    print(f"{'交易对':<12} {'信号时间':<20} {'倍数':<10} {'状态':<20}")
    print("-" * 70)
    for symbol in sorted(only_in_standalone):
        signal = standalone_dict[symbol]
        signal_time = signal.get('signal_time', '')
        surge = float(signal.get('buy_surge_ratio', 0))
        status = signal.get('status', '')
        print(f"{symbol:<12} {signal_time:<20} {surge:<10.2f} {status:<20}")
    print()

if only_in_engine:
    print("🔴 仅在 Engine 版本中的信号:")
    print(f"{'交易对':<12} {'信号时间':<20} {'倍数':<10} {'状态':<20}")
    print("-" * 70)
    for symbol in sorted(only_in_engine):
        signal = engine_dict[symbol]
        signal_time = signal.get('signal_time', '')
        surge = float(signal.get('buy_surge_ratio', 0))
        status = signal.get('status', '')
        print(f"{symbol:<12} {signal_time:<20} {surge:<10.2f} {status:<20}")
    print()

print("=" * 100)
print("📊 按倍数排序 (Standalone)")
print("=" * 100)
standalone_sorted = sorted(standalone_signals, key=lambda x: float(x.get('buy_surge_ratio', 0)), reverse=True)
print(f"{'排名':<4} {'交易对':<12} {'倍数':<10} {'状态':<20} {'在Engine?':<10}")
print("-" * 70)
for i, signal in enumerate(standalone_sorted[:15], 1):
    symbol = signal['symbol']
    surge = float(signal.get('buy_surge_ratio', 0))
    status = signal.get('status', '')
    in_engine = "✅" if symbol in engine_dict else "❌"
    print(f"{i:<4} {symbol:<12} {surge:<10.2f} {status:<20} {in_engine:<10}")
