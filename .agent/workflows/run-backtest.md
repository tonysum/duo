---
description: 运行 HM1L 回测并自动统计结果
---

// turbo-all

# 运行回测

## 参数说明

用户可能会指定以下参数，否则使用默认值：
- `--start` 起始日期（默认 2025-11-01）
- `--end` 结束日期（默认 2026-01-30）
- `--capital` 初始资金（默认 10000）
- `--leverage` 杠杆倍数（默认 3）
- `--max-positions` 最大持仓数（默认 10）

## 执行步骤

1. 运行回测：
```bash
cd /Users/tony/Documents/crypto/duo && .venv/bin/duo backtest hm1l --start 2025-11-01 --end 2026-01-30
```

2. 找到最新生成的 CSV 报告：
```bash
ls -lt /Users/tony/Documents/crypto/duo/reports/backtest_report_*.csv | head -1
```

3. 统计交易结果：
```python
cd /Users/tony/Documents/crypto/duo && .venv/bin/python3 << 'PYEOF'
import csv, glob, os
from collections import Counter

# 找最新报告
reports = sorted(glob.glob('reports/backtest_report_*.csv'), key=os.path.getmtime)
if not reports:
    print("❌ 没有找到报告文件")
    exit()

path = reports[-1]
print(f"📊 报告: {path}")

count = 0
reasons = Counter()
total_pnl = 0.0

with open(path, encoding='utf-8-sig') as f:
    for row in csv.DictReader(f):
        count += 1
        reasons[row.get('平仓原因', '')] += 1
        pnl_str = row.get('盈亏百分比', '0').replace('%', '')
        try:
            total_pnl += float(pnl_str)
        except:
            pass

print(f"\n总交易数: {count}")
print(f"平均盈亏: {total_pnl/count:.2f}%" if count else "")
print(f"\n退出原因分布:")
for reason, cnt in reasons.most_common():
    print(f"  {reason}: {cnt} ({cnt/count*100:.1f}%)")
PYEOF
```

## 对比独立脚本（可选）

如果需要与独立脚本 hm1l.py 的结果对比：

4. 确认独立脚本报告的位置（通常在 `backend/backtest/sell_surge_backtest_report_*.csv`）

5. 运行对比脚本：
```python
cd /Users/tony/Documents/crypto/duo && .venv/bin/python3 << 'PYEOF'
import csv, glob, os
from collections import Counter

def count_trades(path):
    count, reasons = 0, Counter()
    with open(path, encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            count += 1
            reasons[row.get('平仓原因', '')] += 1
    return count, reasons

eng_reports = sorted(glob.glob('reports/backtest_report_*.csv'), key=os.path.getmtime)
std_reports = sorted(glob.glob('backend/backtest/sell_surge_backtest_report_*.csv'), key=os.path.getmtime)

if not eng_reports or not std_reports:
    print("❌ 缺少报告文件")
    exit()

eng_count, eng_reasons = count_trades(eng_reports[-1])
std_count, std_reasons = count_trades(std_reports[-1])

print(f"引擎: {eng_count} 笔 | 独立脚本: {std_count} 笔 | 差异: {eng_count-std_count}")
print()
all_reasons = sorted(set(list(eng_reasons.keys()) + list(std_reasons.keys())))
for r in all_reasons:
    e, s = eng_reasons.get(r, 0), std_reasons.get(r, 0)
    print(f"  {r}: 引擎={e} 独立={s} (差{e-s:+d})")
PYEOF
```
