#!/usr/bin/env python3
"""对比两个回测信号报告的差异"""

import pandas as pd
from collections import Counter

# 读取两个CSV文件
hm1l_py = pd.read_csv('/Users/tony/Documents/crypto/duo/reports/hm1l_signal_20260217_060655.csv')
hm1l_signal = pd.read_csv('/Users/tony/Documents/crypto/duo/reports/hm1l_signal_20260217_050540.csv')

print("=" * 80)
print("📊 基本统计对比")
print("=" * 80)
print(f"hm1l.py (060655.csv):      {len(hm1l_py)} 个信号")
print(f"hm1l_signal (050540.csv):  {len(hm1l_signal)} 个信号")
print(f"差异:                      {len(hm1l_signal) - len(hm1l_py)} 个信号")
print()

# 状态统计
print("=" * 80)
print("📈 信号状态分布")
print("=" * 80)
print("\nhm1l.py 状态:")
print(hm1l_py['status'].value_counts())
print("\nhm1l_signal 状态:")
print(hm1l_signal['status'].value_counts())
print()

# 建仓信号对比
entered_hm1l = hm1l_py[hm1l_py['status'] == 'entered']
entered_signal = hm1l_signal[hm1l_signal['status'] == 'entered']

print("=" * 80)
print("🎯 建仓信号对比")
print("=" * 80)
print(f"hm1l.py 建仓数:      {len(entered_hm1l)}")
print(f"hm1l_signal 建仓数:  {len(entered_signal)}")
print()

# 找出只在一个文件中出现的信号
hm1l_symbols = set(zip(hm1l_py['symbol'], hm1l_py['signal_date']))
signal_symbols = set(zip(hm1l_signal['symbol'], hm1l_signal['signal_date']))

only_in_hm1l = hm1l_symbols - signal_symbols
only_in_signal = signal_symbols - hm1l_symbols

print("=" * 80)
print("🔍 独有信号分析")
print("=" * 80)
print(f"只在 hm1l.py 中的信号: {len(only_in_hm1l)}")
if len(only_in_hm1l) > 0 and len(only_in_hm1l) <= 10:
    for sym, date in sorted(only_in_hm1l):
        print(f"  - {sym} @ {date}")

print(f"\n只在 hm1l_signal 中的信号: {len(only_in_signal)}")
if len(only_in_signal) > 0 and len(only_in_signal) <= 10:
    for sym, date in sorted(only_in_signal):
        print(f"  - {sym} @ {date}")
print()

# 检查过滤原因
print("=" * 80)
print("🚫 过滤原因分析")
print("=" * 80)

# hm1l_signal 中被过滤的信号
filtered_signal = hm1l_signal[hm1l_signal['status'].str.startswith('filtered', na=False)]
print(f"\nhm1l_signal 被过滤的信号: {len(filtered_signal)}")
if len(filtered_signal) > 0:
    print("\n过滤原因分布:")
    for reason in filtered_signal['status'].value_counts().head(5).items():
        print(f"  {reason[0]}: {reason[1]} 次")

# 检查建仓时间差异
print("\n" + "=" * 80)
print("⏰ 建仓时间对比 (前10个共同信号)")
print("=" * 80)

# 找到共同的建仓信号
common_entered = set(entered_hm1l['symbol']) & set(entered_signal['symbol'])
for i, symbol in enumerate(sorted(common_entered)[:10]):
    hm1l_entry = entered_hm1l[entered_hm1l['symbol'] == symbol].iloc[0]
    signal_entry = entered_signal[entered_signal['symbol'] == symbol].iloc[0]
    
    print(f"\n{symbol}:")
    print(f"  hm1l.py:      信号 {hm1l_entry['signal_date']} -> 建仓 {hm1l_entry['entry_time']}")
    print(f"  hm1l_signal:  信号 {signal_entry['signal_date']} -> 建仓 {signal_entry['entry_time']}")

print("\n" + "=" * 80)
print("✅ 分析完成")
print("=" * 80)
