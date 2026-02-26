#!/usr/bin/env python3
"""
独立运行 Scanner 并输出 CSV 文件
用于对比 Scanner 扫描到的信号和 Engine 实际记录的信号
"""

import sys
sys.path.insert(0, '/Users/tony/Documents/crypto/duo')

import csv
from datetime import datetime, timedelta
from pathlib import Path

from backend.scanners.surge import SurgeScanner

def export_scanner_signals_to_csv(start_date: str, end_date: str, output_file: str):
    """
    运行 Scanner 并将结果导出为 CSV
    
    Args:
        start_date: 开始日期 (YYYY-MM-DD)
        end_date: 结束日期 (YYYY-MM-DD)
        output_file: 输出 CSV 文件路径
    """
    scanner = SurgeScanner(threshold=10.0, max_multiple=14008.0)
    
    # 收集所有信号
    all_signals = []
    
    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
    end_dt = datetime.strptime(end_date, "%Y-%m-%d")
    
    current = start_dt
    total_days = (end_dt - start_dt).days + 1
    day_count = 0
    
    print(f"🔍 Scanner 扫描 {start_date} 到 {end_date}...")
    
    while current <= end_dt:
        day_count += 1
        date_str = current.strftime("%Y-%m-%d")
        
        # 扫描当天
        result = scanner.scan_date(date_str, show_progress=False)
        
        # 收集信号
        for sig in result.signals:
            all_signals.append({
                'symbol': sig.symbol,
                'signal_date': sig.signal_date.strftime("%Y-%m-%d %H:%M:%S"),
                'signal_time': sig.signal_date.strftime("%Y-%m-%d %H:00:00"),
                'surge_ratio': sig.surge_ratio,
                'price': sig.price,
                'yesterday_avg_sell_vol': sig.yesterday_avg_sell_vol,
                'hourly_sell_vol': sig.hourly_sell_vol,
            })
        
        print(f"  [{day_count}/{total_days}] {date_str}: {len(result.signals)} signals")
        
        current += timedelta(days=1)
    
    # 写入 CSV
    output_path = Path(output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        if all_signals:
            fieldnames = ['symbol', 'signal_date', 'signal_time', 'surge_ratio', 'price', 
                         'yesterday_avg_sell_vol', 'hourly_sell_vol']
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(all_signals)
    
    print(f"\n✅ 导出完成!")
    print(f"   总信号数: {len(all_signals)}")
    print(f"   输出文件: {output_path}")
    
    return all_signals


if __name__ == "__main__":
    # 使用与回测相同的日期范围
    start_date = "2025-12-01"
    end_date = "2025-12-31"
    output_file = "reports/scanner_signals_raw.csv"
    
    signals = export_scanner_signals_to_csv(start_date, end_date, output_file)
