#!/usr/bin/env python3
"""
阶段2清理：删除所有禁用的风控代码块
"""
import re

def remove_disabled_risk_blocks(filepath):
    """删除所有 if self.enable_xxx: 块（其中 enable_xxx = False）"""
    
    # 禁用的风控列表
    disabled_controls = [
        'enable_trader_filter',
        'enable_premium_filter', 
        'enable_buy_accel_filter',
        'enable_intraday_buy_ratio_filter',
        'enable_consecutive_buy_ratio_filter',
        'enable_buy_sell_ratio_filter',
        'enable_oi_ratio_filter',
        'enable_intraday_sell_ratio_filter',
        'enable_account_ratio_change_filter',
        'enable_premium_change_filter',
        'enable_cvd_new_low_filter',
        'enable_2h_early_stop',
        'enable_max_gain_24h_exit',
        'enable_add_position',
        'enable_weak_24h_exit',
    ]
    
    with open(filepath, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    
    new_lines = []
    i = 0
    removed_blocks = 0
    removed_lines = 0
    
    while i < len(lines):
        line = lines[i]
        
        # 检测禁用的风控块
        is_disabled_block = False
        for control in disabled_controls:
            # 匹配 if self.enable_xxx: 或 if self.enable_xxx and ...
            if f'if self.{control}' in line and 'if' in line:
                is_disabled_block = True
                break
        
        if is_disabled_block:
            # 记录起始缩进
            start_indent = len(line) - len(line.lstrip())
            block_start = i
            
            # 跳过整个if块
            i += 1
            while i < len(lines):
                next_line = lines[i]
                
                # 空行继续
                if next_line.strip() == '':
                    i += 1
                    continue
                
                next_indent = len(next_line) - len(next_line.lstrip())
                
                # 如果缩进回到原级别或更小，说明块结束
                if next_indent <= start_indent:
                    break
                
                i += 1
            
            removed_blocks += 1
            removed_lines += (i - block_start)
            print(f"删除块 #{removed_blocks}: 行 {block_start+1}-{i} ({i - block_start} 行)")
        else:
            new_lines.append(line)
            i += 1
    
    # 写回文件
    with open(filepath, 'w', encoding='utf-8') as f:
        f.writelines(new_lines)
    
    print(f"\n✅ 删除了 {removed_blocks} 个禁用风控块")
    print(f"文件从 {len(lines)} 行减少到 {len(new_lines)} 行（-{len(lines) - len(new_lines)} 行）")
    
    return removed_blocks, len(lines) - len(new_lines)

if __name__ == "__main__":
    filepath = "/Users/tony/Documents/crypto/duo/backend/backtest/hm1l-bak.py"
    remove_disabled_risk_blocks(filepath)
