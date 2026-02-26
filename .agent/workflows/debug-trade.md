---
description: 调试特定交易对在引擎和独立脚本之间的差异
---

# 调试交易差异

用户会提供一个交易对名称（例如 BIDUSDT）。以下简称为 `{SYMBOL}`。

## 第 1 步：定位差异

// turbo
1. 从引擎和独立脚本的 CSV 报告中提取 `{SYMBOL}` 的交易记录：
```python
cd /Users/tony/Documents/crypto/duo && .venv/bin/python3 << 'PYEOF'
import csv, glob, os

SYMBOL = "{SYMBOL}"  # 替换为实际交易对

def find_trade(path, symbol):
    with open(path, encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            if row.get('交易对') == symbol:
                return row
    return None

eng_reports = sorted(glob.glob('reports/backtest_report_*.csv'), key=os.path.getmtime)
std_reports = sorted(glob.glob('backend/backtest/sell_surge_backtest_report_*.csv'), key=os.path.getmtime)

if eng_reports:
    eng = find_trade(eng_reports[-1], SYMBOL)
    if eng:
        print(f"=== 引擎 ({eng_reports[-1]}) ===")
        for k, v in eng.items():
            if v and v.strip():
                print(f"  {k}: {v}")
    else:
        print(f"❌ 引擎报告中未找到 {SYMBOL}")

if std_reports:
    std = find_trade(std_reports[-1], SYMBOL)
    if std:
        print(f"\n=== 独立脚本 ({std_reports[-1]}) ===")
        for k, v in std.items():
            if v and v.strip():
                print(f"  {k}: {v}")
    else:
        print(f"❌ 独立脚本报告中未找到 {SYMBOL}")
PYEOF
```

## 第 2 步：对比关键字段

2. 对比以下字段找出分歧点：
   - 建仓时间、建仓价 — 是否入场一致？
   - 平仓原因 — TP / SL / max_hold_time / early_stop？
   - 平仓时间/持仓小时数 — 退出时间是否一致？
   - 止盈阈值% — 动态止盈是否一致？
   - 2小时判断、12小时判断 — 强弱评估是否一致？
   - 连续爆 — 是否为连续确认交易对？

## 第 3 步：验证 K 线数据

3. 查询该交易对在持仓期间的 1h K线数据（重点关注分歧时间点附近）：
```python
cd /Users/tony/Documents/crypto/duo && PYTHONPATH=. .venv/bin/python3 << 'PYEOF'
from backend.data.postgres import get_postgres_db
from datetime import datetime, timezone
import pandas as pd

SYMBOL = "{SYMBOL}"
ENTRY_DATE = "YYYY-MM-DD"   # 替换为建仓日期
EXIT_DATE = "YYYY-MM-DD"    # 替换为平仓日期

db = get_postgres_db()
db.connect()
cur = db.conn.cursor()

start_dt = datetime.strptime(ENTRY_DATE, '%Y-%m-%d').replace(tzinfo=timezone.utc)
end_dt = datetime.strptime(EXIT_DATE, '%Y-%m-%d').replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
start_ms = int(start_dt.timestamp() * 1000)
end_ms = int(end_dt.timestamp() * 1000)

cur.execute(f'''
    SELECT open_time, open, high, low, close
    FROM "K1h{SYMBOL}"
    WHERE open_time >= %s AND open_time <= %s
    ORDER BY open_time
''', (start_ms, end_ms))

for row in cur.fetchall():
    t = datetime.fromtimestamp(row[0]/1000, tz=timezone.utc)
    print(f"{t.strftime('%m-%d %H:%M')} O={float(row[1]):.6f} H={float(row[2]):.6f} L={float(row[3]):.6f} C={float(row[4]):.6f}")

db.close()
PYEOF
```

## 第 4 步：模拟退出检查

4. 用引擎和独立脚本的逻辑模拟该交易对的退出检查过程，找到首次分歧的具体 K 线

## 第 5 步：定位代码差异

5. 根据分歧点，对比引擎（`backend/strategies/hm1l_signal.py` + `backend/backtest/surge_short_engine.py`）和独立脚本（`backend/backtest/hm1l.py`）的相关代码逻辑

## 常见分歧原因

- **止盈阈值不同**：检查动态止盈的 2h/12h 评估和连续确认逻辑
- **退出检查粒度不同**：引擎用 1h candle OHLC（非入场时段），独立脚本同理
- **入场时段退出顺序**：引擎在入场 5m candle 后检查 TP→SL 顺序
- **持仓小时数为负**：检查 Phase 2.5 是否在入场前检查了退出条件
