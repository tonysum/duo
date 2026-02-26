#!/usr/bin/env python3
"""比较两个日志文件中的信号生成差异"""

import re
from pathlib import Path
from collections import defaultdict

# 定义日志文件路径 - 使用之前分析的两个CSV对应的日志
# 根据CSV时间戳,我们需要找到对应的日志文件

logs_dir = Path("/Users/tony/Documents/crypto/duo/logs")

# 列出所有日志文件
print("=" * 80)
print("📋 可用的日志文件")
print("=" * 80)

standalone_logs = sorted(logs_dir.glob("hm1l_standalone_*.log"))
engine_logs = sorted(logs_dir.glob("hm1l_engine_*.log"))
backtest_logs = sorted(logs_dir.glob("hm1l_backtest_*.log"))

print("\n🔹 Standalone 版本:")
for log in standalone_logs[-5:]:
    size = log.stat().st_size
    print(f"  {log.name} ({size:,} bytes)")

print("\n🔹 Engine 版本:")
for log in engine_logs[-5:]:
    size = log.stat().st_size
    print(f"  {log.name} ({size:,} bytes)")

print("\n🔹 Backtest 版本 (旧命名):")
for log in backtest_logs[-5:]:
    size = log.stat().st_size
    print(f"  {log.name} ({size:,} bytes)")

# 提取信号信息的函数
def extract_signals_from_log(log_file):
    """从日志文件中提取信号信息"""
    signals = []
    
    if not log_file.exists():
        print(f"⚠️  文件不存在: {log_file}")
        return signals
    
    with open(log_file, 'r', encoding='utf-8') as f:
        for line in f:
            # 匹配信号发现的日志
            # 例如: "🔥 发现卖量暴涨信号: BTCUSDT @ 2025-12-01 10:00:00, surge: 15.5x"
            if "发现卖量暴涨信号" in line or "发现信号" in line:
                signals.append(line.strip())
            elif "surge:" in line.lower() and "signal" in line.lower():
                signals.append(line.strip())
    
    return signals

print("\n" + "=" * 80)
print("📊 请指定要比较的两个日志文件")
print("=" * 80)
print("\n提示: 根据之前的分析,我们需要比较:")
print("  - hm1l_signal_20260217_050540.csv (779 signals)")
print("  - hm1l_signal_20260217_060655.csv (462 signals)")
print("\n但是这些CSV对应的日志文件可能已经被删除或重命名。")
print("最新的日志文件是:")
print(f"  - {standalone_logs[-1].name if standalone_logs else 'None'}")
print(f"  - {engine_logs[-1].name if engine_logs else 'None'}")
