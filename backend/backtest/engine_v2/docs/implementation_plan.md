# Engine V2 文件归类合并重构计划

将 engine_v2 目录从 24 个文件整理为层次清晰的结构，减少 legacy 冗余。

## 已完成

[_eth_amplitude.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_eth_amplitude.py) 和 [_sol_amplitude.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_sol_amplitude.py) 已复制到 `bak/`。

## 依赖分析结论

| 文件 | 角色 | 被引用情况 |
|------|------|-----------|
| [_btc_amplitude.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_btc_amplitude.py) | **数据类定义** (Candle/AmplitudeTrade/AmplitudeLevel) + legacy BTCAmplitudeStrategy | 数据类被 [_amplitude_strategy.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py) 导入；BTCAmplitudeStrategy 仅被 [btc_backtest.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/btc_backtest.py) 和 [strategies.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/strategies.py) 使用 |
| [_eth_amplitude.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_eth_amplitude.py) | legacy ETHAmplitudeStrategy | 仅被 [strategies.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/strategies.py) re-export + [bulk_scan.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/bulk_scan.py)（可改） |
| [_sol_amplitude.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_sol_amplitude.py) | `SOLAmplitudeStrategy = ETHAmplitudeStrategy` + SOL levels | 仅被 [strategies.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/strategies.py) re-export |
| [_amplitude_strategy.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py) | **统一策略类** AmplitudeStrategy | 所有新代码已用此类 |
| [strategies.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/strategies.py) | 纯 re-export + [AmplitudeEngineConfig](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/strategies.py#51-65) + [derive_exit_reason](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/strategies.py#70-81) | 包内多处引用 |
| [btc_backtest.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/btc_backtest.py) | legacy BTC daily model 入口 | 独立脚本，可迁移或移到 bak/ |

---

## Proposed Changes

### Phase 1: 提取数据类 → `models.py`

#### [NEW] [models.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/models.py)
- 从 [_btc_amplitude.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_btc_amplitude.py) 提取 [Candle](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_btc_amplitude.py#23-42)、[AmplitudeLevel](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_btc_amplitude.py#48-64)、[AmplitudeTrade](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_btc_amplitude.py#70-99) 三个 dataclass
- 这三个类是整个引擎的核心数据结构，应该有自己的文件

#### [MODIFY] [_btc_amplitude.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_btc_amplitude.py)
- 改为 `from .models import Candle, AmplitudeLevel, AmplitudeTrade`
- 只保留 [BTCAmplitudeStrategy](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_btc_amplitude.py#140-363) 类 + `DEFAULT_AMPLITUDE_LEVELS` 列表

#### [MODIFY] [_amplitude_strategy.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py)
- 改为 `from .models import Candle, AmplitudeLevel, AmplitudeTrade`
- 不再依赖 `_btc_amplitude`

---

### Phase 2: 简化 [strategies.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/strategies.py) 

#### [MODIFY] [strategies.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/strategies.py)
- 删除 `_eth_amplitude` 和 `_sol_amplitude` 的 import
- 从 `models.py` 导出数据类
- 保留 [BTCAmplitudeStrategy](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_btc_amplitude.py#140-363) re-export（向后兼容）
- 保留 [AmplitudeEngineConfig](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/strategies.py#51-65) 和 [derive_exit_reason](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/strategies.py#70-81)

---

### Phase 3: 迁移 [bulk_scan.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/bulk_scan.py) 到统一策略

#### [MODIFY] [bulk_scan.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/bulk_scan.py)
- L29: `from .strategies import ETHAmplitudeStrategy, ETH_AMPLITUDE_LEVELS`
  → `from .strategies import AmplitudeStrategy, load_levels`
- L152: `strategy = ETHAmplitudeStrategy(...)` → `strategy = AmplitudeStrategy(...)`
- 使用 [load_levels()](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71) 从 JSON 加载 levels，不再依赖硬编码常量

---

### Phase 4: 移动 [btc_backtest.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/btc_backtest.py) 到 bak/

#### [MOVE → bak/] [btc_backtest.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/btc_backtest.py)
- 这是 legacy BTC daily model 入口
- [weekly_backtest.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/weekly_backtest.py) + [hourly_backtest.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/hourly_backtest.py) 已覆盖所有 model
- 如果后续需要 daily model 回测，可用 `hourly_backtest.py --model daily`

---

### Phase 5: 删除已备份的 legacy 文件

#### [DELETE] [_eth_amplitude.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_eth_amplitude.py)
#### [DELETE] [_sol_amplitude.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_sol_amplitude.py)
已在 `bak/` 有备份

---

### Phase 6（可选）: 合并回测入口

#### [MERGE] weekly_backtest.py + hourly_backtest.py → backtest.py

两个文件逻辑几乎一样（读 coin_config → 创建 strategy → 创建 runner → run → print），只差一个 `--model hourly` 参数。合并后用 `--model` flag 区分：

```bash
python -m backend.backtest.engine_v2.backtest --symbol ETHUSDT              # weekly (default)
python -m backend.backtest.engine_v2.backtest --symbol SOLUSDT --model hourly
```

> [!IMPORTANT]
> Phase 6 是可选的，可能影响已有文档和 workflow。建议先完成 Phase 1-5 验证后再考虑。

---

## 重构后目录结构

```
engine_v2/
├── models.py              ← 核心数据类 (Candle, AmplitudeLevel, AmplitudeTrade)
├── _amplitude_strategy.py ← 统一策略 AmplitudeStrategy + load_levels()
├── _btc_amplitude.py      ← legacy BTC 策略 (仅 BTCAmplitudeStrategy，向后兼容)
├── strategies.py          ← re-export 层 (简化后)
├── data_feed.py           ← 数据层
├── execution.py           ← 撮合层
├── account.py             ← 账户层
├── runner.py              ← 编排层
├── portfolio_backtest.py  ← 组合回测
├── coin_config.py         ← 币种配置
├── coins_extra.json       ← 运行时配置
├── amplitude_levels.json  ← 振幅级别参数
├── weekly_backtest.py     ← 入口: weekly model
├── hourly_backtest.py     ← 入口: hourly model
├── param_optimizer.py     ← 网格搜索
├── walk_forward.py        ← Walk-Forward
├── bulk_scan.py           ← 批量扫描 (迁移到统一策略)
├── bulk_walk_forward.py   ← 批量 WF
├── verify_csv.py          ← CSV 校验
├── visualization.py       ← 图表
├── docs/
│   └── README.md
└── bak/                   ← legacy 备份
    ├── _eth_amplitude.py
    ├── _sol_amplitude.py
    └── btc_backtest.py
```

**减少 3 个冗余文件，新增 1 个 (models.py)，净减 2 个。**

---

## Verification Plan

### Phase 1-2 验证
```bash
# 确认 import 正常
python -c "from backend.backtest.engine_v2.models import Candle, AmplitudeTrade, AmplitudeLevel; print('OK')"
python -c "from backend.backtest.engine_v2.strategies import AmplitudeStrategy, load_levels, BTCAmplitudeStrategy; print('OK')"
```

### Phase 3 验证
```bash
# bulk_scan 跑通
python -m backend.backtest.engine_v2.bulk_scan --symbols ETHUSDT --start 2025-11-01
```

### 全量回归
```bash
# 单币回测 + CSV 校验
python -m backend.backtest.engine_v2.weekly_backtest --symbol BTCUSDT --start 2025-11-01
python -m backend.backtest.engine_v2.verify_csv reports/btc_*.csv -s BTCUSDT

# 组合回测 + CSV 校验
duo backtest amplitude-portfolio -s ETHUSDT,BNBUSDT --capital 10000 -n 2
python -m backend.backtest.engine_v2.verify_csv reports/portfolio_*.csv
```
