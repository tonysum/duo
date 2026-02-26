#!/usr/bin/env python3
"""直接测试 Scanner 在 2025-12-11 扫描到了哪些信号"""

import sys
sys.path.insert(0, '/Users/tony/Documents/crypto/duo')

from backend.scanners.surge import SurgeScanner
from backend.data.postgres import PostgresDatabase

# 创建 Scanner
scanner = SurgeScanner(threshold=10.0, max_multiple=14008.0)

# 扫描 2025-12-11
print("🔍 Scanner 扫描 2025-12-11...")
result = scanner.scan_date("2025-12-11", show_progress=False)

print(f"\n扫描结果:")
print(f"  扫描的交易对数: {result.symbols_scanned}")
print(f"  检测到的信号数: {len(result.signals)}")
print(f"  错误数: {result.errors}")

print(f"\n检测到的信号:")
for sig in sorted(result.signals, key=lambda x: x.surge_ratio, reverse=True):
    print(f"  {sig.symbol:<12} @ {sig.signal_date.strftime('%H:%M')}  surge: {sig.surge_ratio:.2f}x  price: {sig.price}")

# 检查 YALAUSDT 和 CROSSUSDT
yala_found = any(s.symbol == 'YALAUSDT' for s in result.signals)
cross_found = any(s.symbol == 'CROSSUSDT' for s in result.signals)

print(f"\n关键检查:")
print(f"  YALAUSDT 被检测到? {'✅' if yala_found else '❌'}")
print(f"  CROSSUSDT 被检测到? {'✅' if cross_found else '❌'}")
