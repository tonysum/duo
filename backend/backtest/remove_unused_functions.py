#!/usr/bin/env python3
"""
删除 hm1l-bak.py 中的无用风控函数
"""

def remove_functions_from_file(filepath, functions_to_remove):
    """
    从文件中删除指定的函数
    
    Args:
        filepath: 文件路径
        functions_to_remove: 要删除的函数名列表
    """
    with open(filepath, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    
    # 找到所有函数的起始和结束行
    function_ranges = {}
    current_function = None
    function_start = None
    indent_level = None
    
    for i, line in enumerate(lines):
        # 检测函数定义
        for func_name in functions_to_remove:
            if f"def {func_name}(" in line:
                current_function = func_name
                function_start = i
                # 获取函数的缩进级别
                indent_level = len(line) - len(line.lstrip())
                break
        
        # 如果正在跟踪一个函数，检测函数结束
        if current_function is not None:
            # 检测下一个同级或更高级的定义（函数结束）
            if i > function_start:
                stripped = line.lstrip()
                current_indent = len(line) - len(stripped)
                
                # 如果遇到同级或更高级的 def，说明前一个函数结束了
                if (stripped.startswith('def ') and current_indent <= indent_level):
                    function_ranges[current_function] = (function_start, i - 1)
                    current_function = None
                    function_start = None
                    indent_level = None
    
    # 处理最后一个函数（如果有）
    if current_function is not None:
        function_ranges[current_function] = (function_start, len(lines) - 1)
    
    # 从后往前删除（避免行号变化）
    sorted_ranges = sorted(function_ranges.items(), key=lambda x: x[1][0], reverse=True)
    
    for func_name, (start, end) in sorted_ranges:
        print(f"删除函数 {func_name}: 行 {start+1} 到 {end+1} ({end-start+1} 行)")
        del lines[start:end+1]
    
    # 写回文件
    with open(filepath, 'w', encoding='utf-8') as f:
        f.writelines(lines)
    
    print(f"\n✅ 成功删除 {len(function_ranges)} 个函数")
    print(f"文件剩余 {len(lines)} 行")
    
    return len(function_ranges), len(lines)

if __name__ == "__main__":
    filepath = "/Users/tony/Documents/crypto/duo/backend/backtest/hm1l-bak.py"
    
    # 要删除的函数列表（最后1个）
    functions = [
        "get_open_interest_at_time",
    ]
    
    remove_functions_from_file(filepath, functions)
