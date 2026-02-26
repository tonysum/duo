# Amplitude V2 回测平台完整技术文档

> 目标读者：AI 系统。本文档应当足够完整，使 AI 可以在不参考任何源代码的情况下，从头独立实施整个平台。

---

## 1. 项目背景与策略哲学

### 1.1 核心思路

**振幅策略（Amplitude Strategy）**基于一个核心观察：加密货币在经历大幅振幅波动（大起大落）后，往往会进入短暂的整固期，然后以较高概率发生方向性突破。

策略的完整逻辑链：

```
价格大幅振幅 → 触达振幅水位 → 价格缩量整固 → 方向突破确认 → 入场
```

- **BTC 模型**：实时检测 25h 滚动窗口内的振幅摆动完成（swing completion）
- **Weekly 模型（ETH/SOL 等）**：通过前 7 天高低点振幅决定当前级别，然后等待整固+突破

### 1.2 方向

- **两方向**：Long（向上突破）和 Short（向下突破）均支持
- **实盘 duo-amplitude-live**：当前仅做 Long（LONG 方向），因为策略回测显示 Long 侧表现更稳健
- 策略属于短线趋势跟踪，持仓时间通常 2-72 小时

---

## 2. 振幅水位定义（Amplitude Levels）

每个策略对象持有一组 [AmplitudeLevel](file:///Users/tony/Documents/crypto/duo/backend/strategies/btc_amplitude.py#45-61)，决定入场条件与 TP/SL。

### 2.1 数据结构

```python
@dataclass
class AmplitudeLevel:
    key: str              # 唯一标识：'micro' | 'small' | 'medium' | 'large' | 'huge'
    name: str             # 中文名：'微幅' | '小幅' | '中幅' | '大幅' | '巨幅'
    amplitude: float      # 触发阈值：25h 窗口振幅 >= 此值（%）才匹配
    confirm: float        # 突破确认阈值：距基准价变动 >= 此值（%）才入场
    target: float         # 止盈比（%），从入场价计算
    leverage: float       # 建议杠杆倍数
    stop_loss_pct: float  # 止损比（%），从入场价计算
    invest_ratio: float   # 投入资金比例（相对当前资金）

    # 可选附加条件（任一触发即匹配该水位）
    daily_amp_threshold: Optional[float]        # 日线振幅 >= 此值
    hourly_amp_threshold: Optional[float]       # 任意小时线振幅 >= 此值
    hourly_count_threshold: Optional[dict]      # N 根小时线振幅 >= X% 则触发
```

### 2.2 ETH 水位（ETH_AMPLITUDE_LEVELS，用于大多数币种）

| key | 中文 | amplitude | confirm | target | leverage | stop_loss |
|---|---|---|---|---|---|---|
| micro | 微幅 | 8.0% | 2.0% | 6.0% | 18x | 6.0% |
| small | 小幅 | 12.0% | 4.0% | 3.5% | 12x | 8.0% |
| medium | 中幅 | 22.0% | 10.0% | 12.0% | 10x | 10.0% |
| large | 大幅 | 35.0% | 15.0% | 20.0% | 8x | 14.0% |
| huge | 巨幅 | 55.0% | 20.0% | 30.0% | 5x | 18.0% |

### 2.3 BTC 水位（DEFAULT_AMPLITUDE_LEVELS）

| key | amplitude | confirm | target | leverage | stop_loss | 额外条件 |
|---|---|---|---|---|---|---|
| micro | 5.4% | 1.4% | 4.0% | 15x | 4.3% | 无 |
| small | 6.9% | 3.789% | 3.11% | 1x | 3.11% | 5根小时线振幅≥3% |
| medium | 8.7% | 8.0% | 0.7% | 12x | 7.0% | 单时线振幅≥5% |
| large | 17.0% | 4.5% | 6.0% | 13x | 6.0% | 日线振幅≥12% |
| huge | 45.0% | 17.0% | 28.0% | 5x | 17.0% | 无 |

> **注意**：水位匹配从最大振幅水位（huge）开始向下匹配，遇到第一个满足条件的水位即停止。

---

## 3. 策略变体（Strategy Classes）

三个策略类共享同一组核心方法，差别在于振幅水位和级别判断逻辑。

### 3.1 公共接口（所有策略类均实现）

```python
class [BTC/ETH/SOL]AmplitudeStrategy:
    # 构造函数参数
    amplitude_levels: list[AmplitudeLevel]  # 水位列表
    cooling_period_hours: int               # 冷却期（小时）
    consolidation_hours: int = 4            # 盘整确认窗口（小时）
    consolidation_threshold: float          # 盘整阈值（%）
    cycle_days: int = 15                    # 最大监控天数（超时返回冷却）
    weekly_lookback_days: int = 7           # 仅 ETH/SOL：前N天用于计算级别

    # 核心方法
    def detect_swing_completion(window, daily_amp) -> (key, direction, swing_pct) | None
    def check_consolidation(recent: list[Candle]) -> bool
    def breakout_pct(current_price, base_price) -> float
    def should_enter_long(change_pct, level_key) -> bool
    def should_enter_short(change_pct, level_key) -> bool
    def calculate_tp_sl(entry_price, direction, level_key) -> (tp, sl)
    def calculate_profit(invest_amount, result, level_key) -> float
    def invest_amount(capital, level_key) -> float
    def determine_weekly_level(weekly_high, weekly_low) -> str   # 仅 ETH/SOL
    @staticmethod resolve_5m_priority(candles_5m, tp, sl, direction) -> (result, exit_time)
    @staticmethod resolve_1h_priority(candles_1h, tp, sl, direction) -> (result, idx, time)
```

### 3.2 BTC 模型 vs Weekly 模型的关键区别

| 特性 | BTC 模型 | Weekly 模型（ETH/SOL） |
|---|---|---|
| 级别判断 | 实时检测 25h 窗口振幅 | 前 7 天高低点确定级别 |
| 状态机顺序 | searching → cooling → consolidating → monitoring | ready → consolidating → monitoring → cooling → ready |
| 冷却时机 | 在 searching 阶段完成后冷却 | 在 monitoring 阶段入场/超时后冷却 |
| 级别更新 | 每次新 swing 重新检测 | 每次冷却结束重新查询 7 日数据 |

---

## 4. 状态机详解

### 4.1 BTC 状态机

```mermaid
stateDiagram-v2
    [*] --> searching
    searching --> cooling : detect_swing_completion() 触发\n（25h 窗口振幅满足水位）
    cooling --> consolidating : 经过 cooling_period_hours 小时
    consolidating --> consolidating : 盘整未确认，继续等待
    consolidating --> monitoring : check_consolidation() = true\n记录 base_price
    monitoring --> searching : should_enter_long/short() 触发\n记录信号
    monitoring --> searching : 超时 > cycle_days × 24h
```

### 4.2 Weekly 状态机

```mermaid
stateDiagram-v2
    [*] --> ready
    ready --> consolidating : 立即（打印当前级别）
    consolidating --> consolidating : 盘整未确认
    consolidating --> monitoring : check_consolidation() = true\n记录 base_price
    monitoring --> cooling : should_enter_long/short() 触发\n记录信号
    monitoring --> cooling : 超时 > cycle_days × 24h
    cooling --> ready : 经过 cooling_period_hours 小时\n重新查询 7 日级别
```

### 4.3 信号检测逻辑（BTC 模型 detect_swing_completion）

```python
window = candles_1h[idx-24 : idx+1]  # 25根小时线
current_price = window[-1].close
max_price = max(c.high for c in window)
min_price = min(c.low for c in window)

up_swing = (max_price - min_price) / min_price * 100
down_from_high = (max_price - current_price) / max_price * 100
up_from_low = (current_price - min_price) / min_price * 100

for level in levels:  # 从最大级别开始
    matched = (
        up_swing >= level.amplitude OR
        (daily_amp and daily_amp >= level.daily_amp_threshold) OR
        (any hourly candle amplitude >= level.hourly_amp_threshold) OR
        (count of candles with amplitude >= X) >= N
    )
    if matched:
        if down_from_high < 2.0:   # 价格在高点附近 → 上升摆动完成
            return level.key, "up", up_swing
        elif up_from_low < 2.0:    # 价格在低点附近 → 下降摆动完成
            return level.key, "down", up_swing
```

### 4.4 盘整检测（check_consolidation）

```python
window = recent[-consolidation_hours:]  # 最近 4 根小时线
w_high = max(c.high for c in window)
w_low  = min(c.low  for c in window)
w_amp  = (w_high - w_low) / w_low * 100
return w_amp < consolidation_threshold   # 振幅 < 阈值则视为盘整
```

---

## 5. 交易解析系统（Trade Resolution）

状态机只生成信号（[AmplitudeTrade](file:///Users/tony/Documents/crypto/duo/backend/strategies/btc_amplitude.py#67-94) pending）。Runner 的 [_resolve_trades](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/runner.py#431-537) 负责两步解析：

### 5.1 Pass 1：确认入场时间 + 退出时间

**入场确认**（获取 filled_time）：
1. `execution.find_entry(trade.entry_time, entry_price, direction)`  
   → 在 entry_time 附近构造 5m K 线窗口，检查价格是否触碰 entry_price
2. 如果 5m 数据找不到（weekly 模型），降级到 1h 判断：  
   检查该小时线的 low/high 是否触碰 entry_price

**退出解析**（获取 result + exit_time）：
1. 用 `strategy.resolve_1h_priority(candles_1h, tp, sl, direction)` 快速定位哪根小时线最先触碰 TP 或 SL
2. 若 TP 和 SL 在**同一根小时线**（`same_hour`），则拉取该小时的 5m 数据，用 [resolve_5m_priority](file:///Users/tony/Documents/crypto/duo/backend/strategies/btc_amplitude.py#284-317) 精确判断谁先触发
3. [resolve_5m_priority](file:///Users/tony/Documents/crypto/duo/backend/strategies/btc_amplitude.py#284-317) 同一 5m 蜡烛内 TP 和 SL 同时触碰时，以蜡烛开盘价与 TP/SL 的距离决定（谁更近先触发）

### 5.2 Pass 2：资金结算（单仓限制）

```python
# 单仓约束：同一时间只允许一个仓位
if current_open_exit is not None and trade.entry_time < current_open_exit:
    account.cancel_position(trade)   # 跳过，防止重叠
    continue
```

- 开仓：`account.open_position(trade)` — 记录 invest_amount、扣除手续费
- 平仓：`account.close_position(trade, result_str, exit_time, holding)` — 计算盈亏、更新资金曲线

---

## 6. 手续费与滑点模型

```python
# CoinConfig 默认
commission_rate: float = 0.0005   # 0.05% 每侧，往返 = 0.1%
slippage_pct:    float = 0.0005   # 0.05% 市场冲击每侧

# 进场总费用（往返）= (commission_rate + slippage_pct) * 2
```

手续费在 `account.open_position` 时以实际 invest_amount 为基础扣除，计入 [total_fees_pct](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/portfolio_backtest.py#340-343)。

---

## 7. 数据层（DataFeed）

### 7.1 PostgreSQL 表命名约定

| 数据类型 | 表名规则 | 示例 |
|---|---|---|
| 1小时 K 线 | `K1h{SYMBOL}` | `K1hETHUSDT` |
| 5分钟 K 线 | `K5m{SYMBOL}` | `K5mETHUSDT` |
| 1日 K 线 | `K1d{SYMBOL}` | `K1dETHUSDT` |

### 7.2 表字段

```sql
-- 所有时间表通用字段
open_time  BIGINT PRIMARY KEY   -- Unix 毫秒时间戳
open       NUMERIC
high       NUMERIC
low        NUMERIC
close      NUMERIC
volume     NUMERIC               -- 5m 表可能无 volume
```

### 7.3 DataFeed 主要方法

```python
class DataFeed:
    def load_1h(symbol, start, end) -> list[Candle]
    def load_5m(symbol, start, end) -> list[Candle]
    def load_daily_amp(symbol, dt) -> float | None       # (high-low)/low*100 当天日线振幅
    def load_weekly_high_low(symbol, dt, lookback_days=7) -> (max_high, min_low) | None
```

### 7.4 Candle 数据结构

```python
@dataclass
class Candle:
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    @property
    def amplitude(self) -> float:  # (high - low) / low * 100
    @property
    def hour_pct(self) -> float:   # (close - open) / open * 100
```

---

## 8. 参数优化系统

### 8.1 优化目标参数

每个币种只优化 **2 个参数**：
- `cooling_period_hours`（冷却期，小时）：默认候选值 `[5, 10, 15, 20, 24, 36, 48]`
- `consolidation_threshold`（盘整振幅阈值，%）：默认候选值 `[0.5, 0.8, 1.0, 1.2, 1.5, 1.8, 2.0]`

网格搜索组合数 = 7 × 7 = **49 个组合**。

### 8.2 Composite Score 公式

```python
def score(result: RunResult) -> float:
    if result.active_trades < 3:
        return -999.0   # 惩罚样本太少的组合
    wr_bonus = (result.win_rate - 0.5) * 20.0   # 胜率每超过 50% 一个百分点奖励 20 分
    return result.total_return_pct + wr_bonus
```

例：胜率 70%（WR=0.7），回报 100% → score = 100 + (0.7-0.5)*20 = 100 + 4 = **104**

### 8.3 Walk-Forward（滚动验证）流程

```
Phase 1: 训练期网格搜索
        train_start ~ train_end（通常 2025-01-01 ~ 2025-09-30）
        49 个组合全部运行，按 score 排序
        取 top_n = 5 个候选

Phase 2: 测试期验证
        test_start ~ today（通常 2025-10-01 ~ 今天）
        对 top_n 候选各运行一次，记录测试期 score

Phase 3: 综合排名
        combo_score = (train_rank + test_rank) / 2    # 越小越好
        选择 combo_score 最低的参数组合为最优参数
```

**最优参数选择原则**：训练期排名 + 测试期排名最优的平均组合，避免过拟合。

### 8.4 CoinConfig 数据结构

```python
@dataclass
class CoinConfig:
    model: str                      # "weekly" | "btc"
    strategy: str                   # "eth" | "sol" | "btc"
    cooling_period_hours: int       # WF 选出的最优冷却期
    consolidation_threshold: float  # WF 选出的最优盘整阈值
    consolidation_hours: int = 4    # 盘整窗口（一般不改）
    cycle_days: int = 15            # 最长监控天数（超时进冷却）
    weekly_lookback_days: int = 7   # 计算振幅级别的前几天
    amplitude_levels: str = None    # "eth" | "sol" | "btc" | None
    commission_rate: float = 0.0005 # 手续费率（单侧）
    slippage_pct: float = 0.0005    # 滑点（单侧）
    note: str = ""                  # 优化记录
    last_optimized: str = ""        # 上次优化日期（ISO）
```

---

## 9. 绩效指标系统（RunResult）

[RunResult](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/runner.py#29-81) 是每次回测的完整输出，包含如下指标：

### 9.1 基础指标

| 字段 | 说明 |
|---|---|
| `total_signals` | 状态机生成的总信号数 |
| `active_trades` | 实际入场的信号数（排除取消） |
| `winning_trades` | 盈利交易数 |
| `losing_trades` | 亏损交易数 |
| `pending_trades` | 持仓中（未出场）数 |
| `win_rate` | 胜率（0.0~1.0） |
| `total_return_pct` | 总回报率（%） |
| [final_capital](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/account.py#75-78) | 期末资金 |
| [max_drawdown_pct](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/account.py#194-207) | 最大回撤（%） |
| `avg_holding_hours` | 平均持仓时间（小时） |

### 9.2 风险调整指标

| 字段 | 说明 |
|---|---|
| `profit_factor` | 总盈利 / 总亏损 |
| `expectancy_pct` | 期望收益（%）= WR × avgWin + (1-WR) × avgLoss |
| `avg_win_pct` | 平均盈利（%） |
| `avg_loss_pct` | 平均亏损（%） |
| `rr_ratio` | 盈亏比 \|avgWin/avgLoss\| |
| `sharpe_ratio` | 夏普比（均值/标准差，无风险利率=0） |

### 9.3 时间效率指标

| 字段 | 说明 |
|---|---|
| `trades_per_month` | 月均交易次数 |
| `avg_win_hold_h` | 赢单平均持仓小时 |
| `avg_loss_hold_h` | 输单平均持仓小时 |
| `capital_utilization_pct` | 资金利用率（持仓总时间 / 总时间） |
| `signal_conversion_pct` | 信号转化率（active / total_signals） |

### 9.4 连续亏损指标

| 字段 | 说明 |
|---|---|
| `max_consecutive_losses` | 最大连续亏损次数 |
| `max_consec_loss_pct` | 最大连续亏损期间累计损失（%） |

### 9.5 方向 & 级别分解

| 字段 | 说明 |
|---|---|
| `long_trades` / `short_trades` | 多/空交易数 |
| `long_win_rate` / `short_win_rate` | 多/空胜率 |
| `level_stats` | 各振幅级别的统计字典 `{"micro": {"trades":N, "wins":M, "wr":%, "avg_ret_pct":%}}` |
| [equity_curve](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/portfolio_backtest.py#344-347) | 资金曲线 `[(datetime, capital_value), ...]` |

---

## 10. 注册币种（coin_config.py）

当前注册了 **44 个交易对**，全部使用 [weekly](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/runner.py#282-418) 模型 + [eth](file:///Users/tony/Documents/crypto/duo/backend/cli/commands/backtest.py#1588-1603) 策略类。主要币种参数：

| 币种 | cooling (h) | consolidation (%) | 优化结论 |
|---|---|---|---|
| BTCUSDT | 48 | 1.2 | 全周期 WF rank=2 |
| ETHUSDT | 20 | 1.2 | train+980% test+715% |
| SOLUSDT | 20 | 1.8 | SOL 水位 |
| BNBUSDT | 24 | 0.8 | train+394% test+388% |
| XRPUSDT | 16 | 1.5 | test+30% 强泛化 |
| DOGEUSDT | 12 | 2.0 | test+18% 均衡 |
| SUIUSDT | 10 | 1.8 | test+175% |
| TRUMPUSDT | 5 | 0.8 | test+64% |
| ENAUSDT | 5 | 1.8 | test+343% |
| KASUSDT | 10 | 1.0 | test+222% |
| ETCUSDT | 36 | 1.0 | test+178% |
| FILUSDT | 10 | 2.0 | test+174% 均衡 |

> 添加新币：在 `COIN_CONFIGS` 字典中新增 [CoinConfig(model="weekly", strategy="eth", ...)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/coin_config.py#19-44) 即可。

---

## 11. 技术架构

### 11.1 目录结构

```
duo/
├── backend/
│   ├── strategies/
│   │   ├── btc_amplitude.py      # BTC 策略类 + Candle + AmplitudeLevel + AmplitudeTrade
│   │   ├── eth_amplitude.py      # ETH 策略类 (weekly model)
│   │   └── sol_amplitude.py      # SOL 策略类 (与 ETH 相同接口，不同水位)
│   ├── backtest/
│   │   └── engine_v2/
│   │       ├── __init__.py       # 导出 Runner, DataFeed, Execution, Account
│   │       ├── runner.py         # 核心状态机 + 交易解析 + RunResult
│   │       ├── data_feed.py      # PostgreSQL 数据访问层
│   │       ├── execution.py      # 入场确认 + 退出解析辅助
│   │       ├── account.py        # 资金管理 + PnL 计算
│   │       ├── coin_config.py    # 币种参数注册表 + resolve_strategy()
│   │       ├── param_optimizer.py # 网格搜索 + score()
│   │       └── walk_forward.py   # 滚动验证（train + test 两阶段）
│   └── data/
│       └── postgres.py           # DB 连接（get_postgres_db()）
```

### 11.2 组件依赖关系

```mermaid
graph TD
    CLI["CLI / Script"] --> WF["walk_forward\nrun_walk_forward()"]
    CLI --> OPT["param_optimizer\nrun_grid_search()"]
    CLI --> RUN
    WF --> OPT
    WF --> RUN
    OPT --> RUN

    RUN["Runner\nrun()"]
    RUN --> FEED["DataFeed\nload_1h / load_5m\nload_daily_amp\nload_weekly_high_low"]
    RUN --> STRAT["Strategy\ndetect_swing_completion()\ncheck_consolidation()\ndetermine_weekly_level()\nshould_enter_long/short()\ncalculate_tp_sl()"]
    RUN --> EXEC["Execution\nfind_entry()\nresolve_exit()"]
    RUN --> ACC["Account\nopen_position()\nclose_position()\nP&L / equity_curve"]
    RUN --> CFG["coin_config.py\nCoinConfig per symbol\nresolve_strategy()"]

    EXEC --> FEED
    EXEC --> STRAT
    CFG --> STRAT
    FEED --> PG[("PostgreSQL\nK1h / K5m / K1d")]
```

### 11.3 技术栈

| 组件 | 技术 |
|---|---|
| 语言 | Python 3.11+ |
| 数据库 | PostgreSQL（psycopg2） |
| ORM | 无，纯 SQL |
| 数据结构 | Python dataclasses（无 pandas 依赖） |
| 并发 | 无（单线程顺序回测） |
| 序列化 | 内置 csv 模块输出 CSV 报告 |
| CLI | argparse |
| 依赖 | psycopg2-binary, python-dotenv（DB 连接） |

### 11.4 设计原则

1. **无 pandas 依赖**：策略层和引擎层全程使用 Python list + dataclass，避免大内存开销
2. **无 DB 访问在策略层**：DataFeed 负责数据，Strategy 只做纯逻辑
3. **单仓限制**：Pass 2 资金结算时强制执行，防止时间重叠的仓位同时存在
4. **5m/1h 双重精度**：先用 1h 快速定位，再用 5m 精确解析同小时 TP/SL 冲突

---

## 12. CLI 命令

### 12.1 单币回测

```bash
# 使用 duo 项目的 CLI
python -m backend.scripts.backtest amplitude --symbol ETHUSDT \
    --start 2025-01-01 --end 2025-12-31

# 参数说明
# --symbol: ETHUSDT | BTCUSDT | ...（必须在 coin_config.py 注册）
# --start / --end: YYYY-MM-DD
```

### 12.2 参数优化（网格搜索）

```bash
python -m backend.backtest.engine_v2.param_optimizer \
    --symbol ETHUSDT \
    --start 2025-01-01 \
    --cooling 5 10 15 20 24 36 48 \
    --consolidation 0.5 0.8 1.0 1.2 1.5 1.8 2.0 \
    --output reports/eth_opt.csv
```

### 12.3 Walk-Forward 验证

```bash
# Python API（无独立 CLI，通过脚本调用）
from backend.backtest.engine_v2.walk_forward import run_walk_forward

result = run_walk_forward(
    symbol="ETHUSDT",
    train_start="2025-01-01",
    train_end="2025-09-30",
    test_start="2025-10-01",
    # test_end 默认今天
    cooling_values=[5, 10, 15, 20, 24, 36, 48],
    consolidation_values=[0.5, 0.8, 1.0, 1.2, 1.5, 1.8, 2.0],
    top_n=5,
    initial_capital=10_000.0,
)
result.print_table()
print(result.recommendation)
```

---

## 13. 实盘系统（duo-amplitude-live）

### 13.1 架构

完全独立的进程，位于 `duo-amplitude-live/`，不依赖 `duo` 后端项目。

```
duo-amplitude-live/
├── amplitude/
│   ├── config.py     # AmplitudeLiveConfig + 12 个选中币种 + COIN_PROFILES
│   ├── scanner.py    # AmplitudeScanner：每整点触发，镜像 BTCAmplitudeStrategy 信号逻辑
│   ├── trader.py     # AmplitudeTrader：主协程，并发 scanner + monitor + ws_stream
│   ├── monitor.py    # AmplitudePositionMonitor：跟踪 LONG 仓，入场成交后挂 TP/SL
│   ├── executor.py   # LiveOrderExecutor：Binance 下单（LIMIT 入场 + deferred TP/SL）
│   ├── binance_client.py  # Binance Futures REST API 客户端
│   ├── ws_stream.py  # BinanceUserStream：WebSocket ORDER_TRADE_UPDATE 监听
│   └── notifier.py   # TelegramNotifier：交易事件 Telegram 推送
├── data/             # SQLite 或运行时数据
├── logs/             # 日志文件
├── .env              # BINANCE_API_KEY, BINANCE_API_SECRET, TELEGRAM_*
└── ecosystem.config.js  # pm2 管理配置
```

### 13.2 选中的 12 个币（低相关性组合）

```
ETHUSDT, BNBUSDT, ENAUSDT, AAVEUSDT, LINKUSDT, KASUSDT,
TRXUSDT, XLMUSDT, ETCUSDT, SUIUSDT, FILUSDT, TRUMPUSDT
```

选择依据：Phase 3 Portfolio 优化结果，低相关性 + WF 验证收益为正。

### 13.3 实盘参数（AmplitudeLiveConfig 默认值）

```python
# 资金管理
margin_usdt: Decimal = 2000    # 每仓保证金（USDT）
leverage: int = 3               # 杠杆（实际仓位 = margin × leverage）
max_positions: int = 2          # 最大同时持仓数

# 安全
auto_trade_enabled: bool = False   # 默认关闭，手动开启
daily_loss_limit_usdt: Decimal = 500   # 日亏损限额
```

### 13.4 信号检测（scanner.py）

实盘不从 PostgreSQL 获取数据，改为调用 Binance REST API：
- `GET /fapi/v1/klines?interval=1h&limit=28` → 25h 窗口
- `GET /fapi/v1/klines?interval=1d&limit=2` → 日线振幅

扫描频率：每整点（UTC 00:00, 01:00, 02:00, ...），通过对齐下一整点计算 sleep 时间。

信号逻辑与 `BTCAmplitudeStrategy.detect_swing_completion()` 完全一致（硬编码 5 个水位：huge/large/medium/small，不含 micro 微幅）。

### 13.5 执行流程

```
AmplitudeScanner 检测到信号
    → signal_queue (asyncio.Queue) 入队
AmplitudeTrader._consume_signals 消费
    → 检查持仓数限制
    → 获取实时价格
    → 检查日亏损限额
    → LiveOrderExecutor.open_position(side="LONG")
        → 设置逐仓模式
        → 设置杠杆
        → 提交 LIMIT 入场单
        → 返回 deferred_tp_sl 参数
    → AmplitudePositionMonitor.track(symbol, entry_order_id, deferred_tp_sl)

AmplitudePositionMonitor（并发循环）：
    → WebSocket ORDER_TRADE_UPDATE 收到入场成交事件
        → 挂 TAKE_PROFIT_MARKET + STOP_MARKET 单
    → 如果 TP/SL 触发 → 停止跟踪，发送 Telegram 通知
    → REST 轮询（30s 间隔）作为 WebSocket 的 fallback
```

### 13.6 CLI 命令

```bash
python -m amplitude run                        # 观察模式（不下单）
python -m amplitude run --auto-trade           # 开启实盘
python -m amplitude run --auto-trade --margin 1000  # 自定义单仓保证金
python -m amplitude scan-now                   # 立即扫描（无需 API key）
python -m amplitude status                     # 账户状态
python -m amplitude positions                  # 当前持仓
python -m amplitude close ETHUSDT              # 手动平仓
python -m amplitude tp ETHUSDT 3500            # 手动更新止盈价
python -m amplitude sl ETHUSDT 2800            # 手动更新止损价
python -m amplitude test-notify               # 测试 Telegram
```

---

## 14. 从零实施 Checklist

如果 AI 需要从头独立实施本平台，按以下顺序：

### Phase 1：数据层
- [ ] 创建 PostgreSQL 连接模块（`postgres.py`）
- [ ] 确认 K 线表格式：`K1h{SYM}`, `K5m{SYM}`, `K1d{SYM}`（open_time as bigint ms）
- [ ] 实现 [Candle](file:///Users/tony/Documents/crypto/duo/backend/strategies/btc_amplitude.py#20-39) dataclass
- [ ] 实现 [DataFeed](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/data_feed.py#15-149)：[load_1h](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/data_feed.py#29-60), [load_5m](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/data_feed.py#65-94), [load_daily_amp](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/data_feed.py#99-118), [load_weekly_high_low](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/data_feed.py#123-149)

### Phase 2：策略层
- [ ] 实现 [AmplitudeLevel](file:///Users/tony/Documents/crypto/duo/backend/strategies/btc_amplitude.py#45-61) dataclass
- [ ] 定义 ETH 水位（5 个级别）
- [ ] 实现 [ETHAmplitudeStrategy](file:///Users/tony/Documents/crypto/duo/backend/strategies/eth_amplitude.py#105-308)，包含：
  - [determine_weekly_level(weekly_high, weekly_low)](file:///Users/tony/Documents/crypto/duo/backend/strategies/eth_amplitude.py#140-164)
  - [check_consolidation(recent)](file:///Users/tony/Documents/crypto/duo/backend/strategies/btc_amplitude.py#219-228)
  - `should_enter_long/short(change_pct, level_key)`
  - [calculate_tp_sl(entry_price, direction, level_key)](file:///Users/tony/Documents/crypto/duo/backend/strategies/btc_amplitude.py#245-260)
  - [resolve_1h_priority](file:///Users/tony/Documents/crypto/duo/backend/strategies/eth_amplitude.py#267-308) + [resolve_5m_priority](file:///Users/tony/Documents/crypto/duo/backend/strategies/btc_amplitude.py#284-317)

### Phase 3：引擎层
- [ ] 实现 [Account](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/account.py#23-207)：资金管理、PnL 计算、手续费扣除
- [ ] 实现 [Execution](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/execution.py#22-119)：[find_entry](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/execution.py#41-60), [resolve_exit](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/execution.py#65-119)（包含 5m 精度）
- [ ] 实现 [AmplitudeTrade](file:///Users/tony/Documents/crypto/duo/backend/strategies/btc_amplitude.py#67-94) dataclass
- [ ] 实现 `Runner.run(symbol, start, end, model)`：
  - [_run_btc](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/runner.py#164-277)（BTC 4 状态机）
  - [_run_weekly](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/runner.py#282-418)（ETH/SOL 4 状态机）
  - [_resolve_trades](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/runner.py#431-537)（两阶段解析）
  - [_build_result](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/runner.py#551-721)（所有绩效指标）

### Phase 4：优化层
- [ ] 实现 [score(result)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/param_optimizer.py#48-59) 公式
- [ ] 实现 [run_grid_search(symbol, cooling_values, consolidation_values, start, end)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/param_optimizer.py#104-194)
- [ ] 实现 [run_walk_forward(symbol, train_start, train_end, test_start)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/walk_forward.py#106-294)
- [ ] 实现 [CoinConfig](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/coin_config.py#19-44) + `COIN_CONFIGS` 注册表

### Phase 5：实盘层（可选）
- [ ] 实现 [BinanceFuturesClient](file:///Users/tony/Documents/crypto/duo-live/live/binance_client.py#62-491)（REST API，HMAC 签名）
- [ ] 实现 [BinanceUserStream](file:///Users/tony/Documents/crypto/duo-live/live/ws_stream.py#42-187)（WebSocket ORDER_TRADE_UPDATE）
- [ ] 实现 `LiveOrderExecutor.open_position`（LIMIT + deferred TP/SL）
- [ ] 实现 [AmplitudeScanner](file:///Users/tony/Documents/crypto/duo-amplitude-live/amplitude/scanner.py#62-344)（整点扫描，Binance klines API）
- [ ] 实现 [AmplitudePositionMonitor](file:///Users/tony/Documents/crypto/duo-amplitude-live/amplitude/monitor.py#38-240)（WS 主路 + REST 轮询辅路）
- [ ] 实现 [AmplitudeTrader](file:///Users/tony/Documents/crypto/duo-amplitude-live/amplitude/trader.py#36-342)（主协程，并发调度）
- [ ] 实现 [__main__.py](file:///Users/tony/Documents/crypto/duo-live/live/__main__.py)（CLI argparse）
