#!/usr/bin/env python3
"""
阶段3清理：删除所有禁用的参数定义
"""

def remove_disabled_parameters(filepath):
    """删除所有 self.enable_xxx = False 和相关配置参数"""
    
    with open(filepath, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    
    # 要删除的参数模式
    disabled_params = [
        'self.enable_trader_filter = False',
        'self.min_account_ratio',
        'self.enable_premium_filter = False',
        'self.premium_min_threshold',
        'self.enable_buy_accel_filter = False',
        'self.buy_accel_threshold',
        'self.enable_intraday_buy_ratio_filter = False',
        'self.intraday_buy_ratio_danger_ranges',
        'self.enable_consecutive_buy_ratio_filter = False',
        'self.consecutive_buy_ratio_hours',
        'self.consecutive_buy_ratio_threshold',
        'self.enable_buy_sell_ratio_filter = False',
        'self.buy_sell_ratio_danger_ranges',
        'self.enable_oi_ratio_filter = False',
        'self.oi_ratio_danger_ranges',
        'self.enable_intraday_sell_ratio_filter = False',
        'self.intraday_sell_ratio_danger_ranges',
        'self.enable_account_ratio_change_filter = False',
        'self.account_ratio_change_danger_ranges',
        'self.enable_premium_change_filter = False',
        'self.premium_change_danger_ranges',
        'self.enable_cvd_new_low_filter = False',
        'self.cvd_lookback_hours',
        'self.enable_2h_early_stop = False',
        'self.early_stop_2h_threshold',
        'self.enable_max_gain_24h_exit = False',
        'self.max_gain_24h_threshold',
        'self.enable_add_position = False',
        'self.add_position_threshold',
        'self.enable_weak_24h_exit = False',
        'self.weak_24h_exit_threshold',
    ]
    
    new_lines = []
    removed_lines = 0
    
    for line in lines:
        should_remove = False
        
        # 检查是否包含要删除的参数
        for param in disabled_params:
            if param in line:
                should_remove = True
                removed_lines += 1
                print(f"删除: {line.strip()}")
                break
        
        if not should_remove:
            new_lines.append(line)
    
    # 写回文件
    with open(filepath, 'w', encoding='utf-8') as f:
        f.writelines(new_lines)
    
    print(f"\n✅ 删除了 {removed_lines} 行参数定义")
    print(f"文件从 {len(lines)} 行减少到 {len(new_lines)} 行（-{len(lines) - len(new_lines)} 行）")
    
    return removed_lines

if __name__ == "__main__":
    filepath = "/Users/tony/Documents/crypto/duo/backend/backtest/hm1l-bak.py"
    remove_disabled_parameters(filepath)
