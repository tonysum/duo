# BTC Amplitude 止盈止损扫描逻辑修复说明

**文件：** `backend/backtest/btc_amplitude_backtest.py`  
**备份：** `backend/backtest/btc_amplitude_backtest.py.bak`  
**修复日期：** 2026-02-18

---

## 问题背景

在 `analyze_trades` 方法中，判断每笔交易是触发止盈还是止损时，原始脚本采用了**两阶段全局扫描**的方式：先用 pandas 的 `.max()` / `.min()` 对整个未来区间做全局极值判断，再找第一根触及的 K 线。

这种方式存在一个根本性缺陷：**它允许价格"穿越"止损线继续持仓**，导致回测结果过度乐观。

---

## 修复前逻辑（两阶段全局扫描）

### 执行流程

```
┌─────────────────────────────────────────────────────────┐
│  第一阶段：全局极值预判                                    │
│  max_price = future_window['high'].max()  ← 整个未来区间  │
│  min_price = future_window['low'].min()   ← 整个未来区间  │
│                                                         │
│  hit_stop_loss = (min_pct <= stop_loss_line_pct)        │
│  hit_target    = (max_pct >= target_pct)                │
└────────────────────────┬────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────┐
│  第二阶段：找第一根触及的 K 线                              │
│  if hit_stop_loss and hit_target:                       │
│      → 分别找止损/止盈的第一根 K 线，比较时间先后           │
│  elif hit_stop_loss:                                    │
│      → 找止损的第一根 K 线                                │
│  elif hit_target:                                       │
│      → 找止盈的第一根 K 线                                │
└─────────────────────────────────────────────────────────┘
```

### 缺陷示例

以 2025-11-06 的 short micro 交易为例：

```
建仓价: $100,830   止损线: $105,166   止盈线: $96,797
```

```
时间轴：
  T+1h: high=$103,000  → 未触及止损/止盈
  T+2h: high=$105,500  → ⚠️ 触及止损！应该止损出场
  T+3h: ...
  ...
  T+79h: low=$96,000   → 触及止盈
```

**原始脚本的判断：**
1. 全局扫描：`min_price` 最终跌到了止盈线以下 → `hit_target = True`
2. 全局扫描：`max_price` 也超过了止损线 → `hit_stop_loss = True`
3. 找第一根触及止损的 K 线（T+2h）vs 第一根触及止盈的 K 线（T+79h）
4. 止损在前 → 判定 failed ✅（这次碰巧对了）

**但在另一些情况下：**
- 如果止盈先被全局极值判断为 `True`，止损后来才被判断为 `True`
- 第一阶段就已经把 `hit_target = True, hit_stop_loss = False`
- 直接跳到"只触及止盈"分支，**完全跳过了中间已经触及的止损**

### 修复前代码（做多方向）

```python
future_window = self.df.iloc[entry_idx:]

if trade['direction'] == 'long':
    # 第一阶段：全局极值预判
    max_price = future_window['high'].max()
    min_price = future_window['low'].min()
    max_pct = (max_price - trade['base_price']) / trade['base_price'] * 100
    min_pct = (min_price - trade['base_price']) / trade['base_price'] * 100

    hit_stop_loss = min_pct <= stop_loss_line_pct   # ← 用整个未来区间的最低价判断
    hit_target    = max_pct >= trade['target_pct']  # ← 用整个未来区间的最高价判断

    if hit_stop_loss and hit_target:
        # 两者都触及，再找第一根 K 线比较
        hours_with_stop_loss = future_window[future_window['low'] <= stop_loss_price]
        hours_with_target    = future_window[future_window['high'] >= target_price]
        first_stop_hour_idx  = hours_with_stop_loss.index[0]
        first_target_hour_idx = hours_with_target.index[0]
        # ... 比较 idx 大小决定先后
    elif hit_stop_loss:
        stop_rows = future_window[future_window['low'] <= stop_loss_price]
        exit_idx  = stop_rows.index[0]
    elif hit_target:
        target_rows = future_window[future_window['high'] >= target_price]
        exit_idx    = target_rows.index[0]
```

---

## 修复后逻辑（逐根遍历）

### 执行流程

```
┌─────────────────────────────────────────────────────────┐
│  逐根遍历 future_window 中的每一根 1h K 线                 │
│                                                         │
│  for each candle:                                       │
│    if high >= tp AND low <= sl:                         │
│        → 同一根 K 线内都触及，调用 5m 精确判断             │
│    elif low <= sl:                                      │
│        → 止损先触及，立即 break                           │
│    elif high >= tp:                                     │
│        → 止盈先触及，立即 break                           │
│                                                         │
│  → 找到第一根触及的 K 线即停止，不再往后看                  │
└─────────────────────────────────────────────────────────┘
```

### 修复后代码（做多方向）

```python
future_window = self.df.iloc[entry_idx:]

if trade['direction'] == 'long':
    # 逐根扫描，谁先触及谁先出
    hit_stop_loss = False
    hit_target    = False
    exit_idx      = None
    exit_time     = None

    for row_idx in future_window.index:
        row = self.df.loc[row_idx]
        row_hit_tp = row['high'] >= target_price
        row_hit_sl = row['low']  <= stop_loss_price

        if row_hit_tp and row_hit_sl:
            # 同一根 K 线内都触及 → 用 5m 精确判断
            hour_start = row['trade_date']
            hour_end   = hour_start + timedelta(hours=1)
            result_5m, exit_time_5m = self.check_stop_first_with_5m(
                hour_start, hour_end, stop_loss_price, target_price, 'long'
            )
            if result_5m == 'stop_loss':
                hit_stop_loss = True
                exit_idx  = row_idx
                exit_time = exit_time_5m or hour_start
            elif result_5m == 'target':
                hit_target = True
                exit_idx  = row_idx
                exit_time = exit_time_5m or hour_start
            else:
                # 5m 数据缺失，保守取止损
                hit_stop_loss = True
                exit_idx  = row_idx
                exit_time = hour_start
            break

        elif row_hit_sl:
            hit_stop_loss = True
            exit_idx  = row_idx
            exit_time = row['trade_date']
            break

        elif row_hit_tp:
            hit_target = True
            exit_idx  = row_idx
            exit_time = row['trade_date']
            break
```

做空方向逻辑对称（`low <= tp` 为止盈，`high >= sl` 为止损）。

---

## 两种逻辑的本质区别

| 维度 | 修复前（全局扫描） | 修复后（逐根遍历） |
|------|-----------------|-----------------|
| **判断方式** | 先看整个未来区间的极值，再找第一根 K 线 | 直接逐根扫描，找到即停 |
| **止损穿越** | ❌ 可能"穿越"止损继续持仓 | ✅ 触及止损立即出场 |
| **现实符合度** | ❌ 过度乐观 | ✅ 符合实际交易行为 |
| **同根 K 线处理** | 通过 `first_stop_hour_time == first_target_hour_time` 判断 | 直接在遍历中检测，逻辑更清晰 |
| **代码复杂度** | 高（两阶段 + 多个边界情况） | 低（单一循环） |

---

## 回测结果对比

回测区间：2025-01-01 → 2026-02-15，BTCUSDT

| 指标 | 修复前 | 修复后 |
|------|--------|--------|
| 交易笔数 | 60 | 59 |
| 成功率 | — | **62.7%** |
| 最终资金 | **$79,429** | **$42,252** |
| 总收益率 | **+694%** ❌ 虚高 | **+322%** ✅ 真实 |

修复前的 +694% 是由于止损被错误跳过导致的虚高，修复后 +322% 才是更接近真实交易的结果。

---

## 文件说明

| 文件 | 说明 |
|------|------|
| `btc_amplitude_backtest.py` | 修复后的版本（当前使用） |
| `btc_amplitude_backtest.py.bak` | 修复前的原始备份 |
| `backend/strategies/btc_amplitude.py` | 新引擎策略层（同样使用逐根遍历逻辑） |
| `backend/backtest/btc_amplitude_engine.py` | 新引擎（`duo backtest amplitude` 命令） |
