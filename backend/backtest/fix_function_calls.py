#!/usr/bin/env python3
"""
注释掉所有对已删除函数的调用
"""
import re

def comment_out_function_calls(filepath):
    """注释掉对已删除函数的所有调用"""
    
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # 要处理的函数调用模式
    patterns = [
        # get_top_trader_account_ratio 调用
        (r'(\s+)(trader_data = self\.get_top_trader_account_ratio\([^)]+\))',
         r'\1# 🔴 已删除函数调用\n\1# \2\n\1trader_data = None'),
        
        # check_long_short_ratio_risk 调用
        (r'(\s+)(ls_result = self\.check_long_short_ratio_risk\([^)]+\))',
         r'\1# 🔴 已删除函数调用\n\1# \2\n\1ls_result = {"should_trade": True, "reason": "", "ratio": None}'),
        
        # get_open_interest_at_time 调用
        (r'(\s+)(\w+_open_interest = self\.get_open_interest_at_time\([^)]+\))',
         r'\1# 🔴 已删除函数调用\n\1# \2\n\1\2'.replace('self.get_open_interest_at_time', '# self.get_open_interest_at_time') + '\n\1' + r'\2'.split('=')[0].strip() + ' = 0.0'),
        
        # check_consecutive_buy_ratio_risk 调用
        (r'(\s+)(consecutive_result = self\.check_consecutive_buy_ratio_risk\([^)]+\))',
         r'\1# 🔴 已删除函数调用\n\1# \2\n\1consecutive_result = {"should_trade": True, "reason": ""}'),
        
        # check_buy_acceleration_risk 调用
        (r'(\s+)(buy_accel_result = self\.check_buy_acceleration_risk\([^)]+\))',
         r'\1# 🔴 已删除函数调用\n\1# \2\n\1buy_accel_result = {"should_trade": True, "reason": ""}'),
        
        # check_premium_24h_change_risk 调用
        (r'(\s+)(premium_change_result = self\.check_premium_24h_change_risk\([^)]+\))',
         r'\1# 🔴 已删除函数调用\n\1# \2\n\1premium_change_result = {"should_trade": True, "reason": ""}'),
        
        # check_trader_stop_loss 调用
        (r'(\s+)(should_stop, stop_reason = self\.check_trader_stop_loss\([^)]+\))',
         r'\1# 🔴 已删除函数调用\n\1# \2\n\1should_stop, stop_reason = False, ""'),
    ]
    
    # 应用所有替换
    for pattern, replacement in patterns:
        content = re.sub(pattern, replacement, content)
    
    # 写回文件
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    
    print("✅ 已注释掉所有对已删除函数的调用")

if __name__ == "__main__":
    filepath = "/Users/tony/Documents/crypto/duo/backend/backtest/hm1l-bak.py"
    comment_out_function_calls(filepath)
