# 贝叶斯优化 Amplitude Level 参数

## 目标

用 Optuna（贝叶斯 TPE 采样器）优化 [amplitude_levels.json](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/amplitude_levels.json) 中每个级别的参数，替代不可行的暴力网格搜索。

## 背景

当前优化体系只覆盖 3 个「环境参数」：

| 参数 | 维度 | 现有工具 |
|------|------|---------|
| `cooling_period_hours` | 1 | [param_optimizer.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/param_optimizer.py) |
| `consolidation_threshold` | 1 | [param_optimizer.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/param_optimizer.py) |
| `weekly_lookback_days` | 1 | [param_optimizer.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/param_optimizer.py) |

**未优化的「级别参数」** — 每级 5 个，4 个活跃级别 = 20 维：

| 参数 | 说明 | 搜索范围（示例）|
|------|------|----------------|
| `take_profit_pct` | 止盈 % | 1.0 ~ 25.0 |
| `stop_loss_pct` | 止损 % | 1.0 ~ 25.0 |
| `confirm` | 突破确认 % | 0.5 ~ 10.0 |
| `leverage` | 杠杆倍数 | 1 ~ 25 |
| `invest_ratio` | 仓位比例 | 0.05 ~ 0.50 |

Grid search 必需 3²⁰ = 34.8 亿组 ❌ → Optuna TPE 只需 **200~500 次试验** ✅

---

## 设计

### 两层优化架构

```
Layer 1（现有）: cooling + consolidation + lookback
  ↳ param_optimizer.py / walk_forward.py（grid search，快，<200 组）

Layer 2（新增）: take_profit_pct, stop_loss_pct, confirm, leverage, invest_ratio
  ↳ level_optimizer.py（Optuna TPE，200~500 trials）
```

> [!IMPORTANT]
> 建议先用 Layer 1 确定最优环境参数，再用 Layer 2 在该环境下优化级别参数。两层参数可以交替迭代。

---

### Proposed Changes

#### [NEW] [level_optimizer.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/level_optimizer.py)

**核心结构：**

```python
import optuna
from ._amplitude_strategy import AmplitudeStrategy, load_levels
from .models import AmplitudeLevel

def objective(trial: optuna.Trial, symbol, feed, cfg, start, end) -> float:
    """Optuna objective — 每次 trial 构造一组新 levels，跑回测，返回 score。"""
    
    base_levels = load_levels(cfg.amplitude_levels)  # 当前 JSON 值作为基准
    new_levels = []
    
    for lv in base_levels:
        # 按比例搜索：基准值 ± 50%
        tp = trial.suggest_float(f"{lv.key}_tp", lv.take_profit_pct * 0.5, lv.take_profit_pct * 2.0)
        sl = trial.suggest_float(f"{lv.key}_sl", lv.stop_loss_pct * 0.5, lv.stop_loss_pct * 2.0)
        confirm = trial.suggest_float(f"{lv.key}_confirm", lv.confirm * 0.5, lv.confirm * 2.0)
        leverage = trial.suggest_int(f"{lv.key}_leverage", max(1, lv.leverage // 2), lv.leverage * 2)
        invest = trial.suggest_float(f"{lv.key}_invest", 0.05, 0.50, step=0.05)
        
        new_levels.append(AmplitudeLevel(
            key=lv.key, name=lv.name, amplitude=lv.amplitude,  # 不优化 amplitude
            confirm=confirm, take_profit_pct=tp, leverage=leverage,
            stop_loss_pct=sl, invest_ratio=invest,
        ))
    
    strategy = AmplitudeStrategy(model=cfg.model, levels=new_levels, ...)
    result = _run_backtest(strategy, symbol, feed, cfg, start, end)
    return score(result)

def optimize(symbol, n_trials=300, ...):
    study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler())
    study.optimize(lambda t: objective(t, ...), n_trials=n_trials)
    return study
```

**搜索空间约束：**

```python
# 约束 1: 止盈/止损比 ≥ 0.8（避免极端不对称）
if tp / sl < 0.8:
    return -999.0

# 约束 2: 杠杆 × 止损 ≤ 100%（避免爆仓）
if leverage * sl / 100 > 1.0:
    return -999.0
```

**输出:**

```
Best trial: #142  Score: 2340.5
  micro:  tp=5.2%  sl=5.8%  confirm=1.8  lev=16  invest=0.25
  small:  tp=4.5%  sl=5.0%  confirm=2.1  lev=14  invest=0.20
  medium: tp=2.0%  sl=10.0% confirm=1.2  lev=10  invest=0.30
  large:  tp=12.0% sl=12.5% confirm=3.5  lev=12  invest=0.25

→ 结果写入 amplitude_levels_optimized.json
```

---

### Walk-Forward 验证（防过拟合）

```
训练期 (2025-01-01 ~ 2025-09-30):
  Optuna 300 trials → best params

测试期 (2025-10-01 ~ 今天):
  用 best params 跑回测 → 计算测试期 score

报告:
  训练期 score vs 测试期 score
  如果测试期 score < 训练期 × 60% → 警告过拟合
```

---

### CLI 设计

```bash
# 基础优化（300 trials）
python -m backend.backtest.engine_v2.level_optimizer \
    --symbol ETHUSDT --trials 300

# Walk-Forward 模式
python -m backend.backtest.engine_v2.level_optimizer \
    --symbol ETHUSDT --trials 300 \
    --train-start 2025-01-01 --train-end 2025-09-30 \
    --test-start 2025-10-01

# 只优化特定参数（固定其他）
python -m backend.backtest.engine_v2.level_optimizer \
    --symbol ETHUSDT --params tp,sl

# 只优化特定级别
python -m backend.backtest.engine_v2.level_optimizer \
    --symbol ETHUSDT --levels micro,small

# 写入 JSON
python -m backend.backtest.engine_v2.level_optimizer \
    --symbol ETHUSDT --trials 300 --update
```

---

### 优化策略建议

| 策略 | 优化参数 | 维度 | trials | 用途 |
|------|---------|------|--------|------|
| **快速** | 只优化 tp + sl | 8 (4级×2) | 100 | 快速调整盈亏比 |
| **标准** | tp + sl + confirm | 12 (4级×3) | 300 | 日常优化 |
| **全量** | 全部 5 个参数 | 20 (4级×5) | 500 | 季度深度优化 |

---

## 依赖

```
pip install optuna
```

Optuna 无重度依赖（纯 Python + SQLite），不影响现有环境。

## Verification Plan

1. 安装 optuna，确认 import 正常
2. 跑 ETHUSDT 100 trials quick test（~5 分钟）
3. 对比优化前后 score 差异
4. Walk-Forward 验证测试期不过拟合
