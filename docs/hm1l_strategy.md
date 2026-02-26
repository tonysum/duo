# HM1L 策略完整技术文档

> **策略全称**：卖量暴涨做空策略
> **策略方向**：做空（SHORT）
> **版本**：v4.0（精简版，移除补仓和观察者模式）
> **最后更新**：2026-02-09

---

## 1. 策略概述

HM1L 是一个基于**主动卖量暴涨信号**的做空策略。核心思想是：当某个加密货币合约在某个小时内出现远超历史平均水平的主动卖出量时，往往意味着大量资金正在出逃，价格大概率会继续下跌。策略在确认信号后立即做空，利用杠杆放大收益。

### 策略定位

```mermaid
graph LR
    A[卖量暴涨信号扫描] --> B{单小时触发?}
    B -->|是| C[入场过滤器]
    C -->|通过| D[3倍杠杆做空]
    D --> E[动态三档止盈]
    D --> F[多重止损保护]
    B -->|否| G[丢弃信号]
    C -->|拒绝| G
```

---

## 2. 系统架构

### 2.1 双轨实现

HM1L 策略有两套并行实现，功能等价：

| 组件 | 文件 | 角色 |
|------|------|------|
| 独立回测脚本 | [hm1l.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/hm1l.py) | 原始实现，6130 行，包含完整信号扫描 + 回测逻辑 |
| 策略接口 | [hm1l_signal.py](file:///Users/tony/Documents/crypto/duo/backend/strategies/hm1l_signal.py) | 提取的策略接口，250 行，供引擎调用 |
| 回测引擎 | [surge_short_engine.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/surge_short_engine.py) | 通用引擎，负责数据、资金、报告 |
| 信号扫描器 | [surge.py](file:///Users/tony/Documents/crypto/duo/backend/scanners/surge.py) | 独立信号扫描模块 |
| 策略基类 | [signal_strategy.py](file:///Users/tony/Documents/crypto/duo/backend/strategies/signal_strategy.py) | 抽象接口，定义策略/引擎分工边界 |

### 2.2 策略/引擎分工

```mermaid
graph TB
    subgraph Engine[引擎职责]
        E1[日期/小时循环]
        E2[信号扫描]
        E3[仓位管理 & 资金]
        E4[持仓大小计算]
        E5[报告生成]
    end
    subgraph Strategy[策略职责]
        S1["should_enter() — 入场过滤"]
        S2["check_exit() — 5m级 TP/SL"]
        S3["check_hourly_exit() — 小时级退出"]
        S4["update_position() — 动态止盈调整"]
        S5["create_position() — 创建仓位对象"]
    end
    Engine --> |EngineContext| Strategy
```

### 2.3 基础设施

- **数据库**：PostgreSQL (SQLAlchemy)
- **时间标准**：严格 UTC
- **K线数据表**：`K1d{symbol}`（日线）, `K1h{symbol}`（小时线）, `K5m{symbol}`（5分钟线）
- **报告输出**：`/reports/` 目录下 CSV 文件

---

## 3. 信号发现逻辑

### 3.1 核心指标

| 参数 | 值 | 说明 |
|------|-----|------|
| 指标 | 小时主动卖量 | `sell_volume = total_volume - active_buy_volume` |
| 基准线 | 昨日平均小时卖量 | `baseline = 昨日日K线卖量 / 24` |
| 触发阈值 | **10 倍** | 当小时卖量 ≥ baseline × 10 |
| 上限 | 14008 倍 | 过滤极端异常信号 |

### 3.2 信号触发流程（单小时触发）

```
小时 N  : 卖量 ≥ 10倍 → 立即标记为信号
```

> [!IMPORTANT]
> HM1L 信号为**单小时触发**（与 SurgeShort 相同）。扫描到第一个 >= 10倍的小时即记录信号。入场时检查连续2小时仅用于**12小时动态止盈保护**（保持止盈档位不降级），不是入场前置条件。

### 3.3 信号价格

使用信号小时的**收盘价**作为信号价格。原因：
- 收盘价 ≈ 下一小时开盘价
- 配合立即建仓（delay=0），价格偏离最小

### 3.4 扫描实现

```python
# SurgeScanner.scan_date() 流程
for symbol in all_usdt_pairs:
    y_sell_vol = yesterday_total_volume - yesterday_buy_volume
    baseline = y_sell_vol / 24.0
    for hour in today_hours:
        sell_vol = hour_volume - hour_buy_volume
        ratio = sell_vol / baseline
        if 10.0 <= ratio <= 14008.0:
            emit signal  # 第一个满足条件的小时
            break
```

---

## 4. 入场逻辑

### 4.1 入场过滤器（Entry Gain Filter）

HM1L 的**唯一入场过滤器**是建仓涨幅风控：

| 参数 | 值 |
|------|-----|
| `entry_gain_min` | **-3.0%** |
| `entry_gain_max` | **+1.6%** |

计算公式：
```
entry_gain_pct = (entry_price - signal_price) / signal_price × 100%
```

- 涨幅 > +1.6%：追高风险，容易触发止损 → **拒绝**
- 涨幅 < -3.0%：已下跌过多，反弹空间有限 → **拒绝**
- 在 [-3.0%, +1.6%] 区间内 → **允许入场**

### 4.2 入场时机

信号确认后的**下一个小时**的第一根 5 分钟 K 线收盘价作为建仓价。

```
信号时间: 第 N 小时的 close
确认时间: 第 N+1 小时开始
建仓时间: 第 N+1 小时内第一根 5m 收盘价
```

> [!NOTE]
> 入场过滤的关键在于：信号确认到实际建仓之间存在时间差（至少 5 分钟），这段时间的价格变动构成了 entry_gain_pct 的来源。如果价格已经大幅下跌（< -3%），说明可能已经错过最佳做空时机。

### 4.3 建仓方式

- **立即建仓**：`signal_delay_minutes = 0`，不等待反弹
- **等待下跌**：`wait_drop_pct = 0%`（熊市适配，不等待）

### 4.4 其他风控（全部默认禁用）

以下风控在 `hm1l.py` 中存在但均**默认禁用**，策略依赖动态止盈/止损进行风控：

| 风控 | 状态 | 说明 |
|------|------|------|
| 顶级交易者过滤 | ❌ 禁用 | 账户多空比检查 |
| Premium Index 基差 | ❌ 禁用 | 负基差过大拒绝建仓 |
| 买量加速度 | ❌ 禁用 | 买卖比变化率 |
| 连续买量倍数 | ❌ 禁用 | 连续买量 > 2.5x |
| 买卖量比值 | ❌ 禁用 | 买卖同步增长 |
| 未平仓量比率 | ❌ 禁用 | OI 异常波动 |
| CVD 创新低 | ❌ 禁用 | 累积成交量差创新低 |
| 24h 基差变动 | ❌ 禁用 | 基差 24h 变化率 |

---

## 5. 仓位管理

### 5.1 资金参数

| 参数 | 值 | 说明 |
|------|-----|------|
| 初始资金 | $10,000 | `initial_capital` |
| 杠杆倍数 | **3x** | `leverage` |
| 单仓比例 | **10%** | 当前资金 × 10% |
| 单仓上限 | 30% | 不超过总资金的 30% |
| 资金缓冲 | 95% | 保留 5% 缓冲 |
| 最大并发持仓 | **10 个** | `max_daily_positions` |
| 每日最多建仓 | **6 个** | `max_entries_per_day` |
| 爆仓保护 | 20% | 资金低于初始的 20% 停止交易 |

### 5.2 复利模式

每次盈利后资金增长，下次建仓金额随之增长：
```
margin = current_capital × 10%
size = margin × 3 / entry_price
```

---

## 6. 动态止盈机制（三档梯度）

### 6.1 三档概览

| 档位 | 止盈幅度 | 实际收益(3x) | 判定时机 |
|------|----------|--------------|----------|
| **强势币** | 33% | 99% | 默认 / 2h确认 / 12h确认 |
| **中等币** | 21% | 63% | 2h 降档 |
| **弱势币** | 10% | 30% | 12h 降档 |

### 6.2 判定流程

```mermaid
graph TD
    A[建仓 T=0] --> B["0-2h: 固定强势 TP=33%"]
    B --> C{"T=2h 判定"}
    C -->|"5m下跌占比 ≥ 60%"| D["强势币 TP=33%"]
    C -->|"5m下跌占比 < 60%"| E["中等币 TP=21%"]
    D --> F{"T=12h 判定"}
    E --> F
    F -->|"5m下跌占比 ≥ 60%"| G["强/升级回强 TP=33%"]
    F -->|"signal+entry都满足暴涨"| H["保持当前档位"]
    F -->|"下跌占比 < 60%"| I["弱势币 TP=10%"]
```

### 6.3 判定算法详解

#### 2 小时判定（第一次分化）

```python
# 数据源：建仓后 2 小时内的 5 分钟 K 线
closes_2h = query_5m_closes(entry_time, entry_time + 2h)
returns = [(close - entry_price) / entry_price for close in closes_2h]

# 统计下跌 > 5.5% 的 K 线占比
drop_count = count(r for r in returns if r < -0.055)
pct_drop = drop_count / len(closes_2h)

if pct_drop >= 0.60:   # 60% 的 K 线跌幅超过 5.5%
    → 强势币 TP=33%
else:
    → 中等币 TP=21%
```

#### 12 小时判定（第二次分化）

```python
# 数据源：建仓后 12 小时内的 5 分钟 K 线
closes_12h = query_5m_closes(entry_time, entry_time + 12h)
returns = [(close - entry_price) / entry_price for close in closes_12h]

# 统计下跌 > 7.5% 的 K 线占比
drop_count = count(r for r in returns if r < -0.075)
pct_drop = drop_count / len(closes_12h)

if pct_drop >= 0.60:
    → 强势币 TP=33%（可从中等升级回强势）
elif is_consecutive_surge:
    → 保持当前档位（连续确认信号有保护）
else:
    → 弱势币 TP=10%
```

### 6.4 止盈价格计算

做空止盈价 = 建仓价 × (1 - TP%) → 价格**下跌**到目标时止盈

```
强势: tp_price = entry_price × 0.67    # 价格跌 33%
中等: tp_price = entry_price × 0.79    # 价格跌 21%
弱势: tp_price = entry_price × 0.90    # 价格跌 10%
```

### 6.5 连续确认保护

如果 signal hour 和 entry hour **都**满足卖量暴涨阈值（>=10倍），12 小时判定时即使下跌占比不足 60%，也不会降为弱势币，而是保持 2 小时判定的结果。

---

## 7. 止损机制

### 7.1 止损一览

| 类型 | 触发条件 | 实际亏损 | 状态 |
|------|----------|----------|------|
| **常规止损** | 价格↑ ≥ 18% | 54% (18%×3) | ✅ 启用 |
| **12h 提前止损** | 12h 收盘涨幅 > 3.7% | ~11% | ✅ 启用 |
| **72h 强制平仓** | 持仓超 72 小时 | 市价平仓 | ✅ 启用 |
| 2h 提前止损 | 2h 涨幅 > 3.6% | — | ❌ 禁用（导致收益暴跌 -249%） |
| 24h 收盘涨幅止损 | 24h 涨幅 > 6.3% | — | ❌ 禁用 |

### 7.2 常规止损（-18%）

```python
sl_price = entry_price × 1.18   # 做空：价格上涨 18% 触发
loss = 18% × 3x = 54%           # 实际亏损
```

### 7.3 12h 提前止损

```python
# 建仓后 12 小时检查一次
price_12h = get_5m_close(symbol, entry_time + 12h)
change = (price_12h - entry_price) / entry_price
if change > 0.037:   # 价格涨了 3.7%
    → 立即平仓（趋势反转信号）
```

### 7.4 72h 强制平仓

持仓超过 72 小时（3 天）无条件平仓，避免资金长期占用。

### 7.5 TP/SL 检查精度

| 场景 | 精度 | 说明 |
|------|------|------|
| 入场小时 | **5 分钟 K 线** | 跳过入场那根 K 线，用后续 5m 检查 |
| 非入场小时 | **1 小时 K 线** | 用小时线 high/low 快速检查 |
| 同时触发 TP+SL | **向下钻取 5m** | 逐根 5m 确认哪个先触发 |

> [!IMPORTANT]
> **SL 优先原则**：在高精度 5m 回测中，如果单根 K 线同时触发 TP 和 SL，必须优先执行止损，保持保守估计。

---

## 8. 策略配置汇总

### 核心参数一览

```python
# === 信号 ===
surge_threshold = 10         # 卖量暴涨倍数阈值
surge_max = 14008            # 倍数上限

# === 入场 ===
entry_gain_min = -3.0        # 建仓涨幅下限 (%)
entry_gain_max = 1.6         # 建仓涨幅上限 (%)
signal_delay_minutes = 0     # 立即建仓

# === 仓位 ===
leverage = 3                 # 杠杆倍数
position_size_ratio = 0.10   # 单仓 10%
max_positions = 10           # 最大并发持仓
max_entries_per_day = 6      # 每日最多建仓

# === 止盈（三档） ===
strong_tp_pct = 33.0         # 强势币
medium_tp_pct = 21.0         # 中等币
weak_tp_pct = 10.0           # 弱势币

# === 2h 判定 ===
dynamic_tp_2h_ratio = 0.60           # 60% 占比阈值
dynamic_tp_2h_growth_threshold = 0.055  # 5.5% 跌幅阈值

# === 12h 判定 ===
dynamic_tp_12h_ratio = 0.60          # 60% 占比阈值
dynamic_tp_12h_growth_threshold = 0.075 # 7.5% 跌幅阈值

# === 止损 ===
stop_loss_pct = -18.0        # 常规止损 (-18%)
max_hold_hours = 72          # 最大持仓 72h
enable_12h_early_stop = True # 12h 提前止损
early_stop_12h_threshold = 0.037  # 3.7% 涨幅阈值
enable_2h_early_stop = False # 2h 提前止损（禁用）
```

---

## 9. 交易生命周期

### 完整流程

```mermaid
sequenceDiagram
    participant Scanner as 信号扫描器
    participant Engine as 回测引擎
    participant Strategy as HM1L策略

    Note over Scanner: 每日扫描所有 USDT 合约
    Scanner->>Engine: 发现卖量暴涨信号
    Engine->>Engine: 信号加入 signal_pool
    Engine->>Engine: 等待下一小时（确认时间）

    Note over Engine: 确认时间到达
    Engine->>Engine: 查找 5m 入场价格
    Engine->>Strategy: should_enter(signal, entry_price)
    Strategy->>Strategy: 计算 entry_gain_pct
    Strategy-->>Engine: EntryDecision(accept/reject)

    alt 接受入场
        Engine->>Engine: 扣减保证金，创建仓位
        Engine->>Strategy: create_position(...)
        Strategy-->>Engine: PositionStateV2(tp_pct=33%)

        loop 每小时检查
            Engine->>Strategy: update_position(pos, hold_hours)
            Note over Strategy: 2h/12h 动态止盈调整
            Engine->>Strategy: check_exit(pos, candle_data)
            Note over Strategy: 检查 TP/SL
            Engine->>Strategy: check_hourly_exit(pos, price)
            Note over Strategy: 检查 12h提前止损, 72h超时
        end

        Strategy-->>Engine: ExitDecision(price, reason)
        Engine->>Engine: 平仓，计算 PnL，归还保证金
    end
```

---

## 10. 与 SurgeShort 策略的关键差异

| 维度 | HM1L | SurgeShort |
|------|------|------------|
| 信号确认 | 单小时触发（入场时检查连续性） | 单小时即可触发 |
| 入场过滤 | Entry Gain Filter [-3%, +1.6%] | Risk Filters (多重风控) |
| 杠杆 | 3x | 4x |
| 仓位大小 | 10% | 5% |
| 最大持仓 | 10 | 20 |
| 2h 提前止损 | ❌ 禁用 | 可选 |
| 12h 提前止损 | ✅ 3.7% | ✅ 3.7% |
| 连续确认保护 | ✅ 12h 不降档 | ❌ 无 |
| 观察者模式 | ❌ 移除 | ✅ 可选 |

---

## 11. 历史优化记录

| 日期 | 变更 | 影响 |
|------|------|------|
| 2026-02-02 | 止盈阈值优化为 33/21/10% | 提升止盈效率 |
| 2026-02-03 | 2h 提前止损测试→禁用 | 避免 -249% 收益损失 |
| 2026-02-04 | 新增 Entry Gain Filter | 核心入场过滤 |
| 2026-02-05 | 新增 CVD 创新低风控（默认禁用） | 可选风控 |
| 2026-02-07 | Premium 风控切换到绝对值 | 更准确的基差判断 |
| 2026-02-09 | v4.0 精简版发布 | 移除补仓、观察者模式 |

---

## 12. 运行方式

### CLI 命令

```bash
# 使用引擎运行 HM1L 回测
duo backtest --strategy hm1l --start 2025-11-01 --end 2026-02-01

# 使用独立脚本
python -m backend.backtest.hm1l --start-time 2025-11-01 --end-time 2026-02-01
```

### 关键 CLI 参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--start-time` | 回测开始日期 | 2025-11-01 |
| `--end-time` | 回测结束日期 | 2026-01-20 |
| `--leverage` | 杠杆倍数 | 3 |
| `--position-size` | 单仓比例 | 0.10 |
| `--max-positions` | 最大持仓 | 10 |
