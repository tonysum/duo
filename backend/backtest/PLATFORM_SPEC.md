# Backtest Platform — 接口规范 v0.1

> 目标：构建一个**策略可插拔、资产类型无关**的模块化回测平台。  
> 用户只需实现 `Strategy` 接口，引擎负责时间轴推进、资金管理、撮合和结果统计。

---

## 1. 核心数据类型

### 1.1 `Bar` — 通用 K 线

```python
@dataclass(frozen=True)
class Bar:
    symbol:    str
    timeframe: str       # "1m" | "5m" | "1h" | "1d" | ...
    timestamp: datetime  # bar 的开盘时间（UTC）
    open:      float
    high:      float
    low:       float
    close:     float
    volume:    float
    # 可选扩展字段（策略可无视）
    extra:     dict = field(default_factory=dict)
```

### 1.2 `Order` — 策略发出的信号

```python
@dataclass
class Order:
    symbol:     str
    side:       Literal["long", "short"]
    order_type: Literal["market", "limit", "stop"]  # 默认 market
    size_pct:   float        # 占当前可用资金的百分比，0.0~1.0
    price:      float | None = None   # limit/stop 时必填
    take_profit: float | None = None  # 止盈价（None = 不设）
    stop_loss:   float | None = None  # 止损价（None = 不设）
    tag:        str = ""     # 策略自定义标签，方便分析
    expires_bars: int | None = None   # N 根 bar 后未成交自动撤销
    leverage:   int = 1      # 合约杠杆倍数（1 = 现货/无杠杆）
```

### 1.3 `Trade` — 已成交的一笔交易（引擎维护）

```python
@dataclass
class Trade:
    id:          str
    symbol:      str
    side:        Literal["long", "short"]
    entry_time:  datetime
    entry_price: float
    size:        float       # 名义头寸大小
    invest:      float       # 实际投入保证金
    tag:         str
    leverage:    int = 1     # 合约杠杆（从 Order 继承）

    # 以下字段在平仓时填写
    exit_time:   datetime | None = None
    exit_price:  float | None = None
    pnl:         float | None = None    # 净盈亏（扣费后）
    pnl_pct:     float | None = None    # pnl / invest * 100
    status:      str = "open"           # "open" | "closed" | "cancelled"
    exit_reason: str = ""               # "tp" | "sl" | "signal" | "eob" | "cancelled"
```

### 1.4 `AccountView` — 策略只读账户视图

策略的 `on_bar()` 拿到的是只读快照，不能直接修改资金状态。

```python
@dataclass(frozen=True)
class AccountView:
    equity:      float       # 当前总权益
    cash:        float       # 可用现金
    open_trades: list[Trade] # 当前持仓（只读）
    closed_trades: list[Trade]
    
    def position(self, symbol: str) -> Trade | None:
        """返回该 symbol 当前持仓，None 表示空仓"""
```

---

## 2. Strategy 接口（用户实现层）

```python
class Strategy(ABC):
    """
    用户继承此类，实现 on_bar() 即可完成一个完整的策略。
    
    最小实现示例：
        class MyStrategy(Strategy):
            def on_bar(self, bar, account):
                if bar.close > bar.open * 1.02:
                    return [Order(symbol=bar.symbol, side="long", size_pct=0.1)]
                return []
    """

    # ── 必须实现 ──────────────────────────────────────────────────────
    @abstractmethod
    def on_bar(self, bar: Bar, account: AccountView) -> list[Order]:
        """
        每根 K 线回调。
        - 返回空列表表示不操作
        - 返回 Order 列表，引擎会依次执行
        """
        ...

    # ── 可选钩子 ──────────────────────────────────────────────────────
    def on_start(self, context: "BacktestContext") -> None:
        """回测开始时调用，可用于初始化指标、加载外部数据等"""

    def on_end(self, context: "BacktestContext") -> None:
        """回测结束时调用"""

    def on_trade_closed(self, trade: Trade) -> None:
        """每笔交易平仓后调用"""

    # ── 参数声明（用于网格搜索 / Walk-Forward）────────────────────────
    @classmethod
    def param_space(cls) -> dict[str, list]:
        """
        声明可优化的参数及候选值，供 param_optimizer 自动网格搜索。
        
        示例:
            return {
                "fast_period": [5, 10, 20],
                "slow_period": [20, 50, 100],
                "threshold":   [0.01, 0.02, 0.03],
            }
        返回空字典表示不支持自动优化。
        """
        return {}
```

---

## 3. DataFeed 接口（数据层）

```python
class DataFeed(ABC):
    """
    数据源抽象，与资产类型无关。
    只需实现 load()，引擎即可驱动任意数据源。
    """

    @abstractmethod
    def load(
        self,
        symbol: str,
        start: datetime,
        end: datetime,
        timeframe: str = "1h",
    ) -> list[Bar]:
        """加载指定区间的 OHLCV 数据，按 timestamp 升序返回"""

    def available_symbols(self) -> list[str]:
        """返回该数据源支持的交易对列表（可选）"""
        return []
```

**内置实现（计划）**：

| 类 | 数据源 | 说明 |
|----|--------|------|
| `PostgresDataFeed` | PostgreSQL | 现有加密货币历史数据 ✅ |
| `CSVDataFeed` | CSV 文件 | 股票、期货、任意资产 |
| `YFinanceDataFeed` | Yahoo Finance | 股票（需 `yfinance` 包）|
| `BinanceFeed` | Binance API | 实时/历史 K 线 |

---

## 4. Broker 接口（撮合层）

```python
class Broker(ABC):
    """
    模拟交易所撮合。引擎将 Order 传入，Broker 决定是否成交及成交价格。
    不同策略可选择不同精度的撮合模型。
    """

    @abstractmethod
    def try_fill(
        self,
        order: Order,
        bar: Bar,
        next_bar: Bar | None,
    ) -> tuple[bool, float]:
        """
        尝试成交。返回 (filled, fill_price)。
        - filled=False 表示本 bar 未成交（limit/stop 未触发）
        - fill_price 包含滑点
        """

    @abstractmethod
    def check_exits(
        self,
        open_trades: list[Trade],
        bar: Bar,
    ) -> list[tuple[Trade, str, float]]:
        """
        检查持仓是否触发 TP/SL。
        返回 [(trade, exit_reason, exit_price), ...]
        """
```

**内置实现**：

| 类 | 撮合精度 | 适用场景 |
|----|---------|---------|
| `BarBroker` | 1 bar 精度，以 open 成交 | 低频策略，速度快 |
| `OHLCBroker` | 用 bar 内 high/low 检测 TP/SL | 日线/小时线策略 |
| `TickBroker` | 逐笔 tick 撮合 | 高精度，需 tick 数据 |
| `FiveMinBroker` | 1h bar + 5m 钻取（现有逻辑）| amplitude 策略 ✅ |

---

## 5. BacktestEngine — 编排层

```python
class BacktestEngine:
    """
    组装各层并推进时间轴。用户通常不需要直接接触此类。
    """

    def __init__(
        self,
        feed:      DataFeed,
        strategy:  Strategy,
        broker:    Broker,
        account:   Account,
        timeframe: str = "1h",
    ): ...

    def run(
        self,
        symbol: str,
        start:  datetime,
        end:    datetime,
    ) -> RunResult: ...

    def run_multi(
        self,
        symbols: list[str],
        start:   datetime,
        end:     datetime,
    ) -> dict[str, RunResult]:
        """多标的并行回测（每个标的独立账户）"""
```

**时间轴推进逻辑**（已实现）：

```
for each bar in feed.load(symbol, start, end):
    1. broker.check_exits(open_trades, bar)  # 检查 TP/SL
    2. strategy.on_bar(bar, account.view())  # 策略生成信号（策略不感知持仓）
    3. for order in orders:
           if account.has_position(order.symbol):   # ← 单仓位守卫（对应 v2 Pass-2）
               record cancelled Trade
               continue
           broker.try_fill(order, bar, next_bar)
    4. account.update_equity(bar.close)
```

> **设计要点**：策略的 `on_bar()` 不负责判断是否有持仓，引擎层统一做单仓位过滤。  
> 这与 engine_v2 的两阶段（Pass-1 信号生成 / Pass-2 资本过滤）架构等效。  
> 被过滤的信号以 `status="cancelled"` 写入 closed_trades，可在 CSV 中看到。

**Account 手续费模型**（已实现，与 engine_v2 一致）：

```
开仓：cash -= invest                 # 只锁定保证金，不提前扣费
平仓：fee_rate = (comm + slip) × 2   # 一次结算双边手续费
      net_pnl  = gross_pnl - invest × fee_rate
      cash    += invest + net_pnl
```

**含杠杆的 PnL 公式**：
```
gross_pnl = invest × leverage × (exit - entry) / entry   # 多头
gross_pnl = invest × leverage × (entry - exit) / entry   # 空头
```

---

## 6. RunResult — 标准化结果

与现有 engine_v2 的 `RunResult` 保持一致，额外添加：

```python
@dataclass
class RunResult:
    # 现有字段（保持兼容）
    trades: list[Trade]
    initial_capital: float
    final_capital: float
    total_return_pct: float
    win_rate: float
    max_drawdown_pct: float
    profit_factor: float
    sharpe_ratio: float
    # ...

    # 新增：策略元信息
    strategy_name: str = ""
    strategy_params: dict = field(default_factory=dict)
    symbol: str = ""
    timeframe: str = ""
    data_source: str = ""
```

**CSV 导出列**（已实现）：

```
symbol, side, entry_time, exit_time, holding_hours,
entry_price, exit_price, invest, pnl, pnl_pct, exit_reason, tag
```

- `holding_hours`：`(exit_time - entry_time)` 整小时数，cancelled 为 0
- `exit_reason`：`tp` | `sl` | `eob` | `cancelled`
- 最后一行为 `SUMMARY` 汇总行（初始资金、最终资金、胜率、最大回撤等）
- cancelled 行按 `entry_time` 排序，始终晚于同期的真实持仓行


---

## 7. 参数优化接口

```python
class ParamOptimizer:
    """
    通用网格搜索 + Walk-Forward，对任意实现了 param_space() 的 Strategy 生效。
    """

    def grid_search(
        self,
        strategy_cls: type[Strategy],
        feed: DataFeed,
        symbol: str,
        start: datetime,
        end: datetime,
        scoring_fn: Callable[[RunResult], float] | None = None,
    ) -> list[dict]:
        """
        遍历 strategy_cls.param_space() 的笛卡尔积，
        返回按 score 倒序排列的结果列表。
        """

    def walk_forward(
        self,
        strategy_cls: type[Strategy],
        feed: DataFeed,
        symbol: str,
        train_start: str,
        train_end: str,
        test_start: str,
        top_n: int = 10,
    ) -> WalkForwardResult: ...
```

---

## 8. 目录结构（目标）

```
backend/backtest/
├── PLATFORM_SPEC.md          ← 本文档
├── core/                     ← 核心接口（无业务逻辑）
│   ├── __init__.py
│   ├── bar.py                # Bar
│   ├── order.py              # Order, Trade
│   ├── account.py            # Account, AccountView
│   ├── strategy.py           # Strategy (ABC)
│   ├── broker.py             # Broker (ABC)
│   ├── feed.py               # DataFeed (ABC)
│   ├── engine.py             # BacktestEngine
│   └── result.py             # RunResult
├── feeds/                    ← DataFeed 实现
│   ├── postgres_feed.py      # ✅ 现有加密货币数据
│   ├── csv_feed.py
│   └── yfinance_feed.py
├── brokers/                  ← Broker 实现
│   ├── bar_broker.py         # 低精度，快速
│   ├── ohlc_broker.py        # 高/低检测 TP/SL
│   └── fivemin_broker.py     # ✅ 现有 5m 钻取逻辑
├── strategies/               ← Strategy 实现（示例 + 现有策略）
│   ├── amplitude/            # ✅ 现有振幅策略（迁移适配）
│   └── examples/             # 入门示例（MA 金叉等）
├── optimizer/                ← 通用参数优化
│   ├── grid_search.py
│   └── walk_forward.py
└── engine_v2/                ← ✅ 现有引擎（保持不动，逐步迁移）
```

---

## 9. 与现有 engine_v2 的兼容策略

> 不破坏现有功能，新平台并行建设。

1. **现有 engine_v2 照常运行**，`coins_extra.json` / `bulk_scan` / `walk_forward` 不动
2. **新 `core/` 目录**放接口定义，先实现 `PostgresFeed` + `OHLCBroker`
3. **把 amplitude 策略包装**成 `Strategy` 子类，跑结果与 engine_v2 对比验证
4. 验证一致后，`param_optimizer` / `walk_forward` 迁移到新通用框架
5. 最终 engine_v2 可作为"amplitude 专用快捷命令"继续存在，底层切换到新平台

---

## 10. engine_v2 已知参数传递规范

> **重要**：以下参数必须从 `coins_extra.json`（`CoinConfig`）完整传入 `Runner`，遗漏会导致回测结果与优化时使用的参数不符。

| 参数 | Runner 默认值 | coins_extra 字段 | 影响 |
|------|-------------|-----------------|------|
| `cooling_period_hours` | 20 | `cooling_period_hours` | 冷却期长度 |
| `consolidation_threshold` | 1.5 | `consolidation_threshold` | 整理区振幅阈值 |
| `weekly_lookback_days` | **7** | `weekly_lookback_days` | 周振幅级别（影响 level 分配）|

`weekly_lookback_days` 是最容易遗漏的参数。各调用入口的修复状态：

| 文件 | 状态 |
|------|------|
| `weekly_backtest.py` | ✅ 已修复 (2026-02-21) |
| `bulk_scan.py` | ✅ 已修复 (2026-02-21) |
| `portfolio_backtest.py` (`_collect_symbol_trades`) | ✅ 已修复 (2026-02-21) |
| `walk_forward.py` | ✅ 原本正确 |
| `param_optimizer.py` | ✅ 原本正确 |
| `btc_backtest.py` | 不适用（BTC model 无 weekly level 查询）|

---

*最后更新：2026-02-21*
