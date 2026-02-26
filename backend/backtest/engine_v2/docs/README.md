# Engine V2 — 模块化振幅回测引擎

## 概述

`engine_v2` 是振幅策略的模块化回测引擎，支持 BTC、Weekly（ETH/SOL 等）和 Hourly 三种模型，内置参数优化、批量验证与多币组合回测工具。

```
backend/backtest/engine_v2/
├── models.py              # ★ 核心数据类（Candle / AmplitudeLevel / AmplitudeTrade）
├── _amplitude_strategy.py # ★ 统一策略类 AmplitudeStrategy + load_levels()
├── _btc_amplitude.py      # legacy BTC 策略（向后兼容）
├── strategies.py          # re-export 层 + AmplitudeEngineConfig + derive_exit_reason
├── data_feed.py           # 数据层（PostgreSQL）
├── execution.py           # 撮合层（5m/1h 精度，支持超时平仓）
├── account.py             # 账户层（资金 / PnL）
├── runner.py              # 编排层（状态机 + 交易解析）
├── portfolio_backtest.py  # ★ 多币组合回测（共享资金池）
├── coin_config.py         # 币种配置加载器 + CLI
├── coins.json             # ★ 唯一配置文件（币种参数 + 振幅级别，内联）
├── weekly_backtest.py     # 入口：weekly model 回测
├── hourly_backtest.py     # 入口：hourly model 回测
├── param_optimizer.py     # 单币网格搜索
├── walk_forward.py        # 单币 Walk-Forward 验证
├── bulk_scan.py           # 多币快速扫描
├── bulk_walk_forward.py   # 多币批量 Walk-Forward 优化
├── verify_csv.py          # ★ CSV 结果自动校验（9 项检查）
├── visualization.py       # 图表输出
└── bak/                   # legacy 文件备份
    ├── _eth_amplitude.py
    ├── _sol_amplitude.py
    └── btc_backtest.py
```

---

## 架构

```mermaid
graph TD
    CLI["CLI / Script"] --> WF["walk_forward"]
    CLI --> OPT["param_optimizer"]
    CLI --> RUN
    CLI --> PORT["PortfolioRunner"]
    WF --> OPT
    WF --> RUN
    OPT --> RUN

    RUN["Runner.run()"]
    RUN --> FEED["DataFeed\nload_1h / load_5m\nload_weekly_high_low"]
    RUN --> STRAT["Strategy\nETH / SOL / BTC Amplitude"]
    RUN --> EXEC["Execution\nfind_entry / resolve_exit\n(支持 max_holding_hours 超时)"]
    RUN --> ACC["Account\nopen / close position\n(timeout 市价平仓)"]

    PORT --> |"Phase 1: 逐币采集"| RUN
    PORT --> |"Phase 2: 时序回放"| PA["PortfolioAccount\n共享资金池"]

    CFG["coins.json"] -->|"_load_extra_coins()"| COIN_CONFIGS
    COIN_CONFIGS -->|"resolve_strategy(cfg, symbol)"| STRAT
    COIN_CONFIGS --> RUN
    FEED --> PG[("PostgreSQL")]
```

---

## 币种管理（coins.json）

**所有币种参数（含振幅级别）保存在 `coins.json`，无需修改任何 Python 代码。**

### 命令速查

```bash
# 添加新币种（levels 自动从模板内嵌）
python -m backend.backtest.engine_v2.coin_config add NEWUSDT

# 添加时指定参数
python -m backend.backtest.engine_v2.coin_config add NEWUSDT \
    --cooling 20 --consolidation 1.5 --lookback 7

# 仅修改指定字段（其余保留）
python -m backend.backtest.engine_v2.coin_config update SOLUSDT --cooling 20

# 同时修改多个币（相同参数批量应用）
python -m backend.backtest.engine_v2.coin_config update ETHUSDT BNBUSDT XRPUSDT --cooling 24

# 激活币种（设为 activate:true，纳入 --use-coin-config 默认扫描）
python -m backend.backtest.engine_v2.coin_config update XRPUSDT --activate

# 停用币种（设为 activate:false）
python -m backend.backtest.engine_v2.coin_config update XRPUSDT --deactivate

# 查看所有注册币种
python -m backend.backtest.engine_v2.coin_config list

# 删除
python -m backend.backtest.engine_v2.coin_config remove NEWUSDT
```

### JSON 格式参考

```json
"ETHUSDT": {
  "model": "weekly",
  "strategy": "eth",
  "cooling_period_hours": 20,
  "consolidation_threshold": 1.5,
  "weekly_lookback_days": 5,
  "levels": [
    {"key": "micro", "name": "微幅", "amplitude": 8.0, "confirm": 0.8,
     "take_profit_pct": 3.7, "leverage": 18.0, "stop_loss_pct": 3.3, "invest_ratio": 0.25, ...},
    {"key": "small", ...},
    ...
  ],
  "note": "WF 2026-02-20: ...",
  "last_optimized": "2026-02-20",
  "active": true
}
```

> 每个币种的 `levels` 数组直接内嵌，可独立优化。`_templates` 段保留 eth/sol/btc 默认模板供新币初始化。

---

## 两种交易模型

| 项目 | BTC 模型 | Weekly 模型（ETH / SOL）|
|------|---------|------------------------|
| 级别判断 | 实时 25h 窗口摆动振幅 | 前 N 天最高/最低振幅（`weekly_lookback_days`）|
| 状态机 | searching → cooling → consolidating → monitoring | ready → consolidating → monitoring → cooling |
| 入场确认 | 5m K 线 | 5m（失败后 1h fallback）|
| cycle_days 超时 | 无 | 有（默认 15 天）|

---

## 超时平仓（Max Holding Hours）

当持仓时间超过设定上限时，按当时市价强制平仓：

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--max-hold-hours` | 最大持仓小时数 | `0`（不限制）|

**盈亏计算方式**：实际价格变动 × 杠杆（非固定 TP/SL 百分比）

```bash
# 7 天超时
duo backtest amplitude-portfolio --max-hold-hours 168

# 14 天超时
duo backtest amplitude-portfolio --max-hold-hours 336
```

CSV 和终端中超时交易标记：
- 结果列：`timeout`
- exit_reason：`超时平仓: timeout`
- 终端图标：⏰

---

## 多币组合回测（Portfolio）

Portfolio 模式在共享资金池下回测多币种，模拟真实多仓位并行交易。

### 两阶段架构

```
Phase 1 — 逐币采集交易信号
  每个币独立运行 Runner（用大额虚拟资金），收集所有 success/failed/timeout 交易

Phase 2 — 时序回放
  所有交易按入场时间排序，依次投入 PortfolioAccount 共享资金池
  超出仓位限制或资金不足的交易记为 skipped
```

### 仓位模式

| 模式 | 说明 | CLI 开关 |
|------|------|---------|
| **固定比例**（默认）| 每仓 = 初始资金 × `per_position_pct` | `--per-position-pct 0.20` |
| **策略级别** | 每仓 = 当前资金 × `invest_ratio`（按 amplitude level） | `--strategy-sizing` |
| **固定金额** | 每仓 = 固定 USD 金额 | `--per-position-usd 2000` |
| **自适应** | min(当前, 初始) × pct — 亏损缩量，盈利不加量 | `--adaptive` |
| **复利** | 当前资金 × pct — 盈利加量 | `--reinvest` |

> `--strategy-sizing` 模式下，单币 + 单仓组合回测结果与 `weekly_backtest` 完全一致（$0.00 差异已验证）。

### 命令速查

```bash
# 基础多币回测
duo backtest amplitude-portfolio \
    -s ETHUSDT,SOLUSDT,BTCUSDT \
    --capital 30000 -n 3

# 策略级别仓位（等同单币回测逻辑）
duo backtest amplitude-portfolio \
    -s ETHUSDT,SOLUSDT,BTCUSDT \
    --strategy-sizing -n 3

# 限制每币最多1仓 + 7天超时
duo backtest amplitude-portfolio \
    -s ETHUSDT,SOLUSDT,BTCUSDT \
    --max-per-symbol 1 --max-hold-hours 168

# 固定每仓 $2000
duo backtest amplitude-portfolio \
    -s ETHUSDT,SOLUSDT \
    --per-position-usd 2000 -n 5
```

### CSV 输出

Portfolio CSV 与单币回测 CSV 列格式完全一致（多一列 `symbol`）：

```
信号ID, symbol, 信号时间, 挂单价格, 实际建仓价格, 信号价格, 方向, 级别,
目标(%), 目标价格, 杠杆, 状态, 结果, 5分钟验证价格, 建仓时间, 平仓时间,
实际涨跌(%), exit_reason, 盈亏(%), 盈亏金额, 建仓前资金, 平仓后资金,
stop_loss_pct, stop_loss_price, 建仓时长(小时), 预取消原因
```

CSV 包含三部分：`PORTFOLIO SUMMARY` → `ACTIVE TRADES` → `SKIPPED TRADES`

### 取消原因（预取消原因列）

| 原因 | 场景 |
|------|------|
| `5m未触及入场价` | Hourly 模型：信号小时内 5m K线 未触及挂单价 |
| `5m/1h未触及入场价` | Weekly 模型：5m 和 1h 都未触及挂单价 |
| `已有持仓` | 单仓位约束：当前已有未平仓交易 |

### 资金列说明

| 列 | 含义 |
|----|------|
| `建仓前资金` | 开仓前的可用资金（首笔 = 初始资金）|
| `平仓后资金` | 平仓后更新的资金余额 |

### 持仓时长

`建仓时长(小时) = floor((平仓时间 - 建仓时间) / 3600)`

注意：从 **建仓时间**（5m 确认时间）算起，不是信号时间。

---

## CSV 结果校验

`verify_csv.py` 从数据库加载实际 K 线数据，逐笔校验 CSV 是否合理。

```bash
# 组合回测 — 自动读取 symbol + initial_capital
python -m backend.backtest.engine_v2.verify_csv reports/portfolio_*.csv

# 单币种 — 需指定 --symbol
python -m backend.backtest.engine_v2.verify_csv reports/btc_*.csv -s BTCUSDT
```

**9 项检查：**

| # | 检查项 | 验证方式 |
|---|--------|----------|
| 1 | 建仓价格 | 5m K线 high/low 覆盖 entry_price |
| 2 | 平仓价格 | 1h K线 high/low 覆盖 exit_price |.
| 3 | 资金流水 | before + pnl ≈ after |
| 4 | 持仓时长 | ≈ floor((exit - filled) / 3600) |
| 5 | 盈亏一致 | profit_pct 与 profit_amount 符号不矛盾 |
| 6 | TP/SL 价格 | entry × (1 ± target%/sl%) |
| 7 | 单仓位约束 | 同币种无持仓重叠 |
| 8 | 时序正确 | 信号递增，filled ∈ [signal, signal+1h] |
| 9 | Timeout 价格 | exit_price = 1h K线 close |

---

## 可优化参数

### 贝叶斯统一优化（level_optimizer）

所有参数可通过 `level_optimizer` 在一个 Optuna study 中联合优化：

| 类型 | 参数 key | 说明 | 维度 |
|------|---------|------|------|
| 级别参数 | `tp` | 止盈百分比 | × N 级 |
| 级别参数 | `sl` | 止损百分比 | × N 级 |
| 级别参数 | `confirm` | 确认突破幅度 | × N 级 |
| 级别参数 | `leverage` | 杠杆倍数 | × N 级 |
| 级别参数 | `invest` | 仓位比例 | × N 级 |
| 环境参数 | `cooling` | 冷却期 (4-48h) | 1 |
| 环境参数 | `consolidation` | 盘整阈值 (0.5-5.0%) | 1 |
| 环境参数 | `lookback` | 回望天数 (3-21d, weekly 模型) | 1 |

```bash
# 快速：只优化 TP/SL
python -m backend.backtest.engine_v2.level_optimizer -s ETHUSDT --params tp,sl --trials 100

# 标准：TP/SL + confirm
python -m backend.backtest.engine_v2.level_optimizer -s ETHUSDT --trials 300

# 全参数统一优化
python -m backend.backtest.engine_v2.level_optimizer -s ETHUSDT --params all --trials 500

# 只优化环境参数（等价于原 param_optimizer 的贝叶斯版）
python -m backend.backtest.engine_v2.level_optimizer -s ETHUSDT --params cooling,consolidation,lookback --trials 200

# Walk-Forward
python -m backend.backtest.engine_v2.level_optimizer -s ETHUSDT --trials 300 \
    --train-start 2025-01-01 --train-end 2025-09-30 --test-start 2025-10-01

# 写入 coins.json（级别 + 环境参数一次性保存）
python -m backend.backtest.engine_v2.level_optimizer -s ETHUSDT --trials 300 --update
```

### 网格搜索（param_optimizer）

环境参数的穷举搜索（适合精确对比少量组合）：

| 参数 | 说明 | 默认候选值 |
|------|------|------------|
| `cooling_period_hours` | 冷却期 (h) | `[5, 10, 15, 20, 24, 36, 48]` |
| `consolidation_threshold` | 盘整阈值 (%) | `[0.8, 1.0, 1.2, 1.5, 1.8, 2.0, 2.5]` |
| `weekly_lookback_days` | 回望天数 | `[5, 7, 10, 14]` |

**评分公式**：
```
Score = 收益率%
      + (胜率 - 50%) × 20          ← 胜率奖励
      + min((PF - 1.0) × 5, 10)    ← Profit Factor 奖励（上限 +10）
      - max(0, (MaxDD - 60%)^1.5 × 0.3)  ← 最大回撤惩罚（>60% 起步）
```
活跃交易数 < 3 的组合自动排除（得分 = -999）。

---

## Walk-Forward 方法论

```
训练期（如 2025-01-01 ~ 2025-09-30）
  └── Grid Search 196 组 → 取 top-10 候选

测试期（如 2025-10-01 ~ 今天）
  └── top-10 各跑一次，记录测试成绩

综合排名：combo_score = (训练排名 + 测试排名 × 2) / 3   ← 越小越好
                        测试期权重 2/3，训练期权重 1/3
```

> 这样训练期排名很高但测试期差的参数会被压低；测试期实际表现优秀才能获得高排名。

---

## 命令速查

### 单币回测
```bash
python -m backend.backtest.engine_v2.weekly_backtest --symbol ETHUSDT --start 2025-01-01
```

### 多币组合回测
```bash
duo backtest amplitude-portfolio \
    -s ETHUSDT,SOLUSDT,BTCUSDT \
    --capital 30000 -n 3 --strategy-sizing
```

### 单币网格搜索
```bash
python -m backend.backtest.engine_v2.param_optimizer \
    --symbol ETHUSDT \
    --cooling 5 10 20 --consolidation 1.0 1.5 2.0 --lookback 5 7 10 14
```

### 单币 Walk-Forward + 自动写入 JSON
```bash
python -m backend.backtest.engine_v2.walk_forward \
    --symbol ETHUSDT \
    --train-start 2025-01-01 --train-end 2025-09-30 \
    --test-start 2025-10-01 \
    --lookback 5 7 10 14 \
    --update          # ← 最优参数自动写入 coins.json
```

### 批量 Walk-Forward + 自动写入 JSON
```bash
python -m backend.backtest.engine_v2.bulk_walk_forward \
    --symbols ETHUSDT BNBUSDT SOLUSDT \
    --lookback 5 7 10 14 \
    --update          # ← 所有币种结果一次性写入
```

### 多币快速扫描
```bash
# 1. 固定参数扫描 top-100
python -m backend.backtest.engine_v2.bulk_scan \
    --cooling 20 --consolidation 1.5 --start 2025-01-01

# 2. 用每个币自己的优化参数（仅跑 activate:true 的币）
python -m backend.backtest.engine_v2.bulk_scan \
    --use-coin-config --start 2025-01-01

# 3. 跑 coins.json 中全部币种
python -m backend.backtest.engine_v2.bulk_scan \
    --use-coin-config --all --start 2025-01-01

# 4. 同时输出每个币的详细交易记录 CSV（reports/trades/）
python -m backend.backtest.engine_v2.bulk_scan \
    --use-coin-config --trades --start 2025-01-01
```

---

## 典型工作流

```
1. 发现新币 → coin_config add NEWUSDT（levels 自动内嵌）
2. 快速扫描确认有数据 → bulk_scan --symbols NEWUSDT
3. Walk-Forward 优化 → walk_forward --symbol NEWUSDT --update
4. 级别参数优化 → level_optimizer -s NEWUSDT --params all --update
5. 参数自动写入 coins.json ✅
6. 组合回测验证 → duo backtest amplitude-portfolio -s NEWUSDT,ETHUSDT --strategy-sizing
7. 同步到实盘 → 将 coins.json 复制到 duo-amplitude-live/data/
                  并 pm2 restart amplitude
```

---

## 与实盘的关系

`coins.json` 同时被回测引擎和实盘系统（`duo-amplitude-live`）读取：

| 项目 | 读取路径 |
|------|---------|
| 回测（本项目）| `engine_v2/coins.json` |
| 实盘（服务器）| `duo-amplitude-live/data/coins.json`（本地副本）|

实盘侧也有对应的币种管理命令：

```bash
python -m amplitude coins list
python -m amplitude coins add NEWUSDT --cooling 20 --consolidation 1.5
python -m amplitude coins update SOLUSDT --cooling 20
python -m amplitude coins remove SOLUSDT
```

---

## TODO：独立化

> 以下为未来将 engine_v2 拆为独立项目/repo 时的待办事项。

- [ ] **数据库**：将 `backend.data.postgres`（`PostgresConfig` / `PostgresDatabase` / `get_postgres_db()`）复制到 `engine_v2/db.py`，消除对 `backend.data` 的依赖
- [ ] **报告路径**：入口脚本默认输出改为 `engine_v2/reports/`（相对自身目录）
- [ ] **runner.py L88**：去掉 `from backend.strategies.btc_amplitude import ...` 的 legacy fallback
- [ ] 添加独立的 `pyproject.toml` / `requirements.txt`
- [ ] 添加 `__main__.py` CLI 入口
- [ ] 独立 `.env` 配置
