#!/usr/bin/env python3
"""详细对比 Engine 和 Standalone 的信号报告"""

import csv
from pathlib import Path
from collections import defaultdict

# 使用最新的CSV文件
engine_csv = sorted(Path("/Users/tony/Documents/crypto/duo/reports").glob("hm1l_signal_*.csv"), 
                    key=lambda x: x.stat().st_mtime, reverse=True)[0]
standalone_csv = Path("/Users/tony/Documents/crypto/duo/reports/hm1l_standalone_signal_20260217_072659.csv")

print(f"📊 对比文件:")
print(f"  Engine: {engine_csv.name}")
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
print(f"差异:        {abs(len(engine_signals) - len(standalone_signals))} signals")
print()

# 创建信号键 (symbol + signal_time)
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
    print("⚠️  仅在 Engine 版本中的信号:")
    for key in sorted(only_in_engine)[:10]:
        signal = engine_dict[key]
        surge = signal.get('buy_surge_ratio', 'N/A')
        status = signal.get('status', 'N/A')
        print(f"  • {key} (surge: {surge}, status: {status})")
    if len(only_in_engine) > 10:
        print(f"  ... 还有 {len(only_in_engine) - 10} 个信号")
    print()

if only_in_standalone:
    print("⚠️  仅在 Standalone 版本中的信号:")
    for key in sorted(only_in_standalone)[:10]:
        signal = standalone_dict[key]
        surge = signal.get('buy_surge_ratio', 'N/A')
        status = signal.get('status', 'N/A')
        print(f"  • {key} (surge: {surge}, status: {status})")
    if len(only_in_standalone) > 10:
        print(f"  ... 还有 {len(only_in_standalone) - 10} 个信号")
    print()

# 对比共同信号的详细信息
print("=" * 80)
print("🔬 共同信号的详细对比")
print("=" * 80)

price_diffs = []
status_diffs = []

for key in common:
    engine_sig = engine_dict[key]
    standalone_sig = standalone_dict[key]
    
    # 对比信号价格
    try:
        engine_price = float(engine_sig.get('signal_price', 0))
        standalone_price = float(standalone_sig.get('signal_price', 0))
        if abs(engine_price - standalone_price) > 0.000001:
            price_diffs.append({
                'key': key,
                'engine': engine_price,
                'standalone': standalone_price,
                'diff': abs(engine_price - standalone_price)
            })
    except:
        pass
    
    # 对比状态
    engine_status = engine_sig.get('status', '')
    standalone_status = standalone_sig.get('status', '')
    if engine_status != standalone_status:
        status_diffs.append({
            'key': key,
            'engine': engine_status,
            'standalone': standalone_status
        })

print(f"信号价格差异: {len(price_diffs)} 个")
if price_diffs:
    print("  前10个价格差异:")
    for diff in price_diffs[:10]:
        print(f"    • {diff['key']}: Engine={diff['engine']:.6f}, Standalone={diff['standalone']:.6f}, Diff={diff['diff']:.6f}")
    print()

print(f"状态差异: {len(status_diffs)} 个")
if status_diffs:
    print("  前10个状态差异:")
    for diff in status_diffs[:10]:
        print(f"    • {diff['key']}: Engine={diff['engine']}, Standalone={diff['standalone']}")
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

print(f"{'状态':<30} {'Engine':>10} {'Standalone':>12} {'差异':>8}")
print("-" * 80)
for status in all_statuses:
    e_count = engine_status_count[status]
    s_count = standalone_status_count[status]
    diff = e_count - s_count
    diff_str = f"{diff:+d}" if diff != 0 else "0"
    print(f"{status:<30} {e_count:>10} {s_count:>12} {diff_str:>8}")

print()
print("=" * 80)

# 最终结论
if len(engine_signals) == len(standalone_signals) and len(only_in_engine) == 0 and len(only_in_standalone) == 0:
    print("✅ 完美! 两个版本的信号完全一致!")
    if len(price_diffs) == 0 and len(status_diffs) == 0:
        print("✅ 信号价格和状态也完全一致!")
    else:
        print(f"⚠️  但有 {len(price_diffs)} 个价格差异和 {len(status_diffs)} 个状态差异")
elif abs(len(engine_signals) - len(standalone_signals)) <= 2:
    print(f"✅ 非常接近! 差异仅 {abs(len(engine_signals) - len(standalone_signals))} 个信号 (< 1%)")
else:
    print(f"⚠️  仍有差异: {abs(len(engine_signals) - len(standalone_signals))} 个信号")
