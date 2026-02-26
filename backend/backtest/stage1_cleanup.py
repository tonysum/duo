#!/usr/bin/env python3
"""
阶段1清理：删除所有注释掉的函数调用块
"""
import re

def clean_commented_function_calls(filepath):
    """删除所有 '🔴 已删除函数调用' 标记的注释块"""
    
    with open(filepath, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    
    new_lines = []
    i = 0
    removed_blocks = 0
    
    while i < len(lines):
        line = lines[i]
        
        # 检测 '🔴 已删除函数调用' 标记
        if '🔴 已删除函数调用' in line or '🔴 已删除：' in line:
            indent = len(line) - len(line.lstrip())
            
            # 跳过这一行
            i += 1
            removed_blocks += 1
            
            # 跳过后续的空行和注释行（同一缩进级别）
            while i < len(lines):
                next_line = lines[i]
                next_indent = len(next_line) - len(next_line.lstrip())
                
                # 如果是空行或注释行，继续跳过
                if next_line.strip() == '':
                    i += 1
                    continue
                elif next_line.strip().startswith('#'):
                    # 检查是否是同一缩进级别的注释
                    if next_indent >= indent:
                        i += 1
                        continue
                    else:
                        break
                else:
                    # 遇到非注释行，停止跳过
                    break
        else:
            new_lines.append(line)
            i += 1
    
    # 写回文件
    with open(filepath, 'w', encoding='utf-8') as f:
        f.writelines(new_lines)
    
    print(f"✅ 删除了 {removed_blocks} 个注释块")
    print(f"文件从 {len(lines)} 行减少到 {len(new_lines)} 行（-{len(lines) - len(new_lines)} 行）")
    
    return removed_blocks, len(lines) - len(new_lines)

if __name__ == "__main__":
    filepath = "/Users/tony/Documents/crypto/duo/backend/backtest/hm1l-bak.py"
    clean_commented_function_calls(filepath)
