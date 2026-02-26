#!/usr/bin/env python3
"""深入调查信号差异的根本原因"""

import pandas as pd
from datetime import datetime

# 读取两个CSV文件
hm1l_py = pd.read_csv('/Users/tony/Documents/crypto/duo/reports/hm1l_signal_20260217_060655.csv')
hm1l_signal = pd.read_csv('/Users/tony/Documents/crypto/duo/reports/hm1l_signal_20260217_050540.csv')

print("=" * 80)
print("🔬 深入调查: 为什么 hm1l_signal 检测到更多信号?")
print("=" * 80)

# 创建唯一标识符
hm1l_py['key'] = hm1l_py['symbol'] + '_' + hm1l_py['signal_date']
hm1l_signal['key'] = hm1l_signal['symbol'] + '_' + hm1l_signal['signal_date']

# 找出只在 hm1l_signal 中的信号
only_in_signal = hm1l_signal[~hm1l_signal['key'].isin(hm1l_py['key'])]

print(f"\n只在 hm1l_signal 中的信号: {len(only_in_signal)} 个")
print("\n按日期分布:")
only_in_signal['date'] = pd.to_datetime(only_in_signal['signal_date']).dt.date
date_dist = only_in_signal['date'].value_counts().sort_index()
for date, count in date_dist.items():
    print(f"  {date}: {count} 个信号")

print("\n" + "=" * 80)
print("🔬 调查: 独有信号的 surge_ratio 分布")
print("=" * 80)

# 对比 surge_ratio 分布
print("\nhm1l.py 的 surge_ratio 统计:")
print(hm1l_py['buy_surge_ratio'].describe())

print("\nhm1l_signal 的 surge_ratio 统计:")
print(hm1l_signal['buy_surge_ratio'].describe())

print("\n只在 hm1l_signal 中的信号的 surge_ratio 统计:")
print(only_in_signal['buy_surge_ratio'].describe())

# 检查是否有 surge_ratio 阈值差异
print("\n" + "=" * 80)
print("🔬 调查: 是否存在 surge_ratio 阈值差异?")
print("=" * 80)

min_ratio_hm1l = hm1l_py['buy_surge_ratio'].min()
min_ratio_signal = hm1l_signal['buy_surge_ratio'].min()

print(f"\nhm1l.py 最小 surge_ratio: {min_ratio_hm1l:.2f}")
print(f"hm1l_signal 最小 surge_ratio: {min_ratio_signal:.2f}")

if min_ratio_signal < min_ratio_hm1l:
    print(f"\n⚠️  hm1l_signal 的最小阈值更低,可能使用了不同的过滤条件!")
    low_ratio_signals = only_in_signal[only_in_signal['buy_surge_ratio'] < min_ratio_hm1l]
    print(f"   有 {len(low_ratio_signals)} 个信号的 surge_ratio 低于 hm1l.py 的最小值")

print("\n" + "=" * 80)
print("🔬 调查: Entry Gain 过滤器的影响")
print("=" * 80)

# 统计被过滤的信号
filtered_signals = hm1l_signal[hm1l_signal['status'].str.startswith('filtered', na=False)]
print(f"\n被 entry_gain 过滤的信号: {len(filtered_signals)} 个")

# 检查这些信号在 hm1l.py 中的状态
for idx, row in filtered_signals.iterrows():
    key = row['key']
    matching = hm1l_py[hm1l_py['key'] == key]
    if not matching.empty:
        hm1l_status = matching.iloc[0]['status']
        print(f"\n{row['symbol']} @ {row['signal_date']}")
        print(f"  hm1l_signal: {row['status']}")
        print(f"  hm1l.py:     {hm1l_status}")
    else:
        print(f"\n{row['symbol']} @ {row['signal_date']}")
        print(f"  hm1l_signal: {row['status']}")
        print(f"  hm1l.py:     (信号不存在)")

print("\n" + "=" * 80)
print("🔬 调查: 只在 hm1l.py 中的 7 个信号")
print("=" * 80)

only_in_hm1l = hm1l_py[~hm1l_py['key'].isin(hm1l_signal['key'])]
print(f"\n只在 hm1l.py 中的信号: {len(only_in_hm1l)} 个\n")

for idx, row in only_in_hm1l.iterrows():
    print(f"{row['symbol']} @ {row['signal_date']}")
    print(f"  surge_ratio: {row['buy_surge_ratio']:.2f}")
    print(f"  status: {row['status']}")
    print(f"  note: {row['note']}")
    print()

print("=" * 80)
print("✅ 调查完成")
print("=" * 80)
