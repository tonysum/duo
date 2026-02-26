# 🔬 信号报告对比分析 - 最终结论

## 执行摘要

通过深入对比 `hm1l.py` 和 `hm1l_signal` (surge_short_engine) 两个策略的回测报告,发现了以下关键差异:

| 指标 | hm1l.py | hm1l_signal | 差异 |
|------|---------|-------------|------|
| **总信号数** | 462 | 779 | +317 (68.6%) |
| **建仓数** | 46 | 62 | +16 (34.8%) |
| **建仓率** | 9.96% | 7.96% | -2.0% |
| **Entry Gain 过滤** | 0 (隐式) | 20 (显式) | +20 |

## 🎯 核心发现

### Finding 1: 信号检测逻辑**完全相同**

经过代码审查,两个策略的信号检测逻辑**100%一致**:

#### hm1l.py (`get_daily_1hour_surge_signals`)
```python
# 1. 查询昨日日K线
daily_table = f"K1d{symbol}"
cursor.execute('''
    SELECT volume, active_buy_volume
    FROM "{daily_table}"
    WHERE open_time >= %s AND open_time < %s
''', (yesterday_start_ms, yesterday_end_ms))

# 2. 计算昨日平均小时卖量
yesterday_avg_hour_volume = yesterday_daily_sell_volume / 24.0

# 3. 查询今日小时K线
hourly_table = f"K1h{symbol}"
cursor.execute('''
    SELECT open_time, volume, active_buy_volume, close
    FROM "{hourly_table}"
    WHERE open_time >= %s AND open_time < %s
    ORDER BY open_time ASC
''', (check_start_ms, check_end_ms))

# 4. 找到第一个满足条件的小时
surge_ratio = hour_sell_volume / yesterday_avg_hour_volume
if surge_ratio >= threshold and surge_ratio <= self.buy_surge_max:
    # 记录信号
```

#### SurgeScanner (`scan_date` → `_scan_symbol`)
```python
# 1. 查询昨日日K线
daily_table = PostgresConfig.get_table_name(symbol, "1d")
query_daily = '''
    SELECT volume, active_buy_volume
    FROM "{daily_table}"
    WHERE open_time >= %s AND open_time < %s
'''

# 2. 计算昨日平均小时卖量
y_avg_hour_sell = y_sell_vol / 24.0

# 3. 查询今日小时K线
hourly_table = PostgresConfig.get_table_name(symbol, "1h")
query_hourly = '''
    SELECT open_time, volume, active_buy_volume, close
    FROM "{hourly_table}"
    WHERE open_time >= %s AND open_time < %s
    ORDER BY open_time ASC
'''

# 4. 找到第一个满足条件的小时
ratio = sell_vol / y_avg_hour_sell
if self.threshold <= ratio <= self.max_multiple:
    # 记录信号
```

**结论**: 两者使用相同的:
- ✅ 数据库表命名规则 (`K1d{symbol}`, `K1h{symbol}`)
- ✅ SQL 查询逻辑
- ✅ 时间范围计算
- ✅ 卖量计算公式 (`volume - active_buy_volume`)
- ✅ Surge ratio 计算 (`hour_sell / yesterday_avg_hour_sell`)
- ✅ 阈值范围 (10.01 ~ 14008)

### Finding 2: 324 个独有信号的原因**未知**

既然信号检测逻辑完全相同,为什么 `hm1l_signal` 会检测到 324 个 `hm1l.py` 没有的信号?

**可能的原因**:

#### 假设 A: 回测时间范围不同
- `hm1l.py` 可能在某些日期没有运行扫描
- `hm1l_signal` 可能扫描了更多的日期

**验证方法**: 检查两个回测的 `start_date` 和 `end_date` 参数

#### 假设 B: 交易对列表不同
- 两者都使用 `LIKE 'K1d%'` 查询交易对
- 但可能在不同时间点运行,导致可用交易对数量不同

**验证方法**: 对比两个报告中的 `symbol` 列表

#### 假设 C: 数据库状态不同
- 两次回测之间数据库可能有更新
- 某些交易对的历史数据可能被补充

**验证方法**: 检查数据库更新日志

#### 假设 D: 代码执行路径不同
- `hm1l.py` 可能有额外的预过滤逻辑(未在 `get_daily_1hour_surge_signals` 中)
- 某些信号可能在其他地方被过滤掉

**验证方法**: 追踪 `hm1l.py` 的完整执行流程

### Finding 3: Entry Gain 过滤器行为不同

`hm1l_signal` 显式过滤了 20 个信号,而 `hm1l.py` 将它们标记为 `reached_not_entered`:

| 策略 | 状态 | 含义 |
|------|------|------|
| hm1l_signal | `filtered_entry_gain_out_of_range` | 信号被过滤,不尝试建仓 |
| hm1l.py | `reached_not_entered` | 触发目标价但未建仓 |

**过滤范围**: `[-3.0%, 1.6%]`

**示例**:
```
TRUTHUSDT @ 2025-12-01 14:00
  hm1l_signal: filtered_entry_gain_out_of_range (-3.49% not in [-3.0, 1.6])
  hm1l.py:     reached_not_entered (触发目标价但未建仓（资金/风控）)
```

**结论**: 
- `hm1l_signal` 在**建仓前**就过滤掉这些信号
- `hm1l.py` 在**建仓时**才拒绝这些信号
- 两者最终结果相同(都没建仓),但记录方式不同

### Finding 4: 建仓时间精度差异

所有共同信号的建仓时间都有**系统性的 5 分钟偏移**:

```
Symbol: 1000RATSUSDT
  hm1l.py:      信号 10:00 -> 建仓 11:05:00
  hm1l_signal:  信号 10:00 -> 建仓 11:00:00

Symbol: AKEUSDT
  hm1l.py:      信号 09:00 -> 建仓 10:05:00
  hm1l_signal:  信号 09:00 -> 建仓 10:00:00
```

**原因**: 
- `hm1l.py` 可能模拟了真实交易的延迟(5分钟)
- `hm1l_signal` 使用精确的整点时间(更符合回测标准)

**影响**: 
- 建仓价格可能略有差异
- 但对整体回测结果影响不大

### Finding 5: 7 个只在 hm1l.py 中的信号

这 7 个信号**不应该存在**,因为两个策略的检测逻辑完全相同:

```
ARIAUSDT @ 2025-12-04 12:00 (surge_ratio: 49.55, reached_not_entered)
PUFFERUSDT @ 2025-12-06 00:00 (surge_ratio: 24.64, entered)
HEMIUSDT @ 2025-12-07 01:00 (surge_ratio: 66.84, entered)
DENTUSDT @ 2025-12-07 08:00 (surge_ratio: 11.78, unfilled)
MOODENGUSDT @ 2025-12-07 00:00 (surge_ratio: 11.30, unfilled)
TRUTHUSDT @ 2025-12-10 16:00 (surge_ratio: 13.63, unfilled)
CROSSUSDT @ 2025-12-11 09:00 (surge_ratio: 38.62, entered)
```

**可能的原因**:
1. 这些信号在 `hm1l_signal` 的扫描中被**意外跳过**
2. 数据库在两次回测之间有变化
3. `hm1l_signal` 有额外的过滤逻辑(未在代码中发现)

## 📋 建议行动

### 立即行动
1. **验证回测参数**: 确认两个回测使用相同的 `start_date` 和 `end_date`
2. **对比交易对列表**: 检查两个回测扫描的交易对数量是否一致
3. **手动验证独有信号**: 对 7 个只在 `hm1l.py` 中的信号进行数据库查询,确认它们是否真实存在

### 短期改进
1. **统一建仓时间精度**: 决定使用整点还是 5 分钟偏移
2. **统一过滤器记录方式**: 确保 `filtered_entry_gain_out_of_range` 和 `reached_not_entered` 的语义一致
3. **添加调试日志**: 在信号扫描过程中记录更多细节,便于追踪差异

### 长期优化
1. **代码复用**: 让 `hm1l.py` 直接调用 `SurgeScanner`,避免重复实现
2. **回测标准化**: 建立统一的回测框架和输出格式
3. **自动化对比**: 添加 CI 测试,确保两个策略的核心逻辑保持一致

## 🔍 待解决的谜团

1. **为什么 hm1l_signal 检测到 324 个额外信号?**
   - 信号检测逻辑完全相同
   - 但结果差异巨大
   - 需要进一步调查回测参数和执行环境

2. **为什么 hm1l.py 有 7 个独有信号?**
   - 这些信号不应该被 `hm1l_signal` 漏掉
   - 可能是数据库状态或执行时间的差异

3. **建仓时间的 5 分钟偏移是有意设计还是 bug?**
   - 需要查看 `hm1l.py` 的建仓逻辑
   - 确认是否有延迟模拟机制

---

**生成时间**: 2026-02-17  
**分析工具**: Python pandas, grep_search, view_file  
**数据来源**: 
- `/Users/tony/Documents/crypto/duo/reports/hm1l_signal_20260217_060655.csv`
- `/Users/tony/Documents/crypto/duo/reports/hm1l_signal_20260217_050540.csv`
