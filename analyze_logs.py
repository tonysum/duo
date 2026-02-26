#!/usr/bin/env python3
"""对比日志文件的关键信息"""

import re
from pathlib import Path

logs_dir = Path("/Users/tony/Documents/crypto/duo/logs")

# 找到所有hm1l日志文件
log_files = sorted(logs_dir.glob("hm1l_backtest_*.log"))

print("=" * 80)
print("📋 日志文件列表")
print("=" * 80)

for log_file in log_files:
    size = log_file.stat().st_size
    size_mb = size / (1024 * 1024)
    print(f"\n{log_file.name}")
    print(f"  大小: {size_mb:.2f} MB ({size:,} bytes)")
    
    if size == 0:
        print("  ⚠️  空文件")
        continue
    
    # 读取前100行获取关键信息
    try:
        with open(log_file, 'r', encoding='utf-8') as f:
            lines = [f.readline() for _ in range(100)]
        
        # 提取关键信息
        for line in lines:
            if "开始卖量暴涨策略回测" in line or "start_date" in line or "end_date" in line:
                print(f"  {line.strip()}")
            elif "找到" in line and "交易对" in line:
                print(f"  {line.strip()}")
                break
    except Exception as e:
        print(f"  ❌ 读取错误: {e}")

print("\n" + "=" * 80)
print("✅ 分析完成")
print("=" * 80)
