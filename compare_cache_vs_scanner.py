#!/usr/bin/env python3
"""
对比缓存的信号和 Scanner 新扫描的信号
验证缓存是否正确
"""

import sys
sys.path.insert(0, '/Users/tony/Documents/crypto/duo')

import json
from pathlib import Path
from datetime import datetime

from backend.scanners.surge import SurgeScanner

def compare_cached_vs_fresh(date_str: str):
    """对比指定日期的缓存信号和新扫描的信号"""
    
    # 1. 读取缓存
    cache_dir = Path("/Users/tony/Documents/crypto/duo/signals_cache")
    cache_file = cache_dir / f"surge_signals_{date_str}_10.0.json"
    
    if not cache_file.exists():
        print(f"❌ 缓存文件不存在: {cache_file}")
        return None
    
    with open(cache_file, 'r', encoding='utf-8') as f:
        cached_data = json.load(f)
    
    # 2. 新扫描
    scanner = SurgeScanner(threshold=10.0, max_multiple=14008.0)
    scan_result = scanner.scan_date(date_str, show_progress=False)
    fresh_signals = scan_result.signals
    
    # 3. 对比
    print(f"📅 日期: {date_str}")
    print(f"   缓存信号数: {len(cached_data)}")
    print(f"   新扫描信号数: {len(fresh_signals)}")
    
    if len(cached_data) != len(fresh_signals):
        print(f"   ⚠️  数量不一致! 差异: {abs(len(cached_data) - len(fresh_signals))}")
        return False
    
    # 4. 详细对比每个信号
    cached_dict = {f"{s['symbol']}@{s['signal_date']}": s for s in cached_data}
    fresh_dict = {f"{s.symbol}@{s.signal_date.strftime('%Y-%m-%d %H:%M:%S')}": s for s in fresh_signals}
    
    only_in_cache = set(cached_dict.keys()) - set(fresh_dict.keys())
    only_in_fresh = set(fresh_dict.keys()) - set(cached_dict.keys())
    
    if only_in_cache or only_in_fresh:
        print(f"   ⚠️  信号不匹配!")
        if only_in_cache:
            print(f"      仅在缓存: {len(only_in_cache)} 个")
            for key in list(only_in_cache)[:5]:
                print(f"        - {key}")
        if only_in_fresh:
            print(f"      仅在新扫描: {len(only_in_fresh)} 个")
            for key in list(only_in_fresh)[:5]:
                print(f"        - {key}")
        return False
    
    print(f"   ✅ 信号完全一致!")
    return True


if __name__ == "__main__":
    # 测试几个日期
    test_dates = [
        "2025-12-01",
        "2025-12-11",  # YALAUSDT 和 CROSSUSDT 的日期
        "2025-12-15",
        "2025-12-31",
    ]
    
    print("🔍 对比缓存信号 vs 新扫描信号\n")
    print("=" * 60)
    
    results = []
    for date in test_dates:
        result = compare_cached_vs_fresh(date)
        results.append((date, result))
        print()
    
    print("=" * 60)
    print("\n📊 总结:")
    
    consistent = sum(1 for _, r in results if r is True)
    inconsistent = sum(1 for _, r in results if r is False)
    missing = sum(1 for _, r in results if r is None)
    
    print(f"   一致: {consistent}")
    print(f"   不一致: {inconsistent}")
    print(f"   缺失: {missing}")
    
    if inconsistent > 0 or missing > 0:
        print("\n⚠️  建议清空缓存并重新运行回测!")
    else:
        print("\n✅ 缓存数据正确,可以继续使用!")
