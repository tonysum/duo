---
description: 添加新的交易策略到回测平台
---

# 添加新策略

## 前置了解

1. 阅读策略基类了解接口规范：
   - `backend/strategies/signal_strategy.py` — `SignalStrategy` 抽象基类（信号驱动策略）
   - `backend/strategies/base.py` — `BaseStrategy` 抽象基类（K线驱动策略）

2. 阅读参考实现了解代码风格：
   - 信号驱动策略参考：`backend/strategies/hm1l_signal.py`
   - K线驱动策略参考：`backend/strategies/sma_cross.py`

3. 确认策略类型：
   - **信号驱动**（如卖量暴涨做空）：继承 `SignalStrategy`，配合 `SurgeShortEngine` 使用
   - **K线驱动**（如均线交叉）：继承 `BaseStrategy`，配合 `BacktestEngine` 使用

## 创建策略

4. 在 `backend/strategies/` 下创建新策略文件 `<strategy_name>.py`

5. 如果是 **信号驱动策略**，实现以下方法：
   - `should_enter(signal, entry_price, entry_time, signal_price, context)` → `EntryDecision`
   - `check_exit(position, candle_data, candle_time, hold_hours, context)` → `Optional[ExitDecision]`
   - `check_hourly_exit(position, current_price, current_time, hold_hours, context)` → `Optional[ExitDecision]`
   - `update_position(position, candle_time, hold_hours, context)` → None
   - `create_position(signal, entry_price, entry_time, signal_price, size, margin, leverage)` → PositionStateV2
   - `get_config_display()` → dict

6. 如果是 **K线驱动策略**，实现以下方法：
   - `generate_signals(data)` — 生成买卖信号
   - `calculate_position_size(price, capital, signal)` — 仓位计算

## 注册和集成

7. 在 `backend/strategies/__init__.py` 中导入新策略类

8. 在 `backend/cli/commands/backtest.py` 中添加对应的 CLI 子命令函数：
   - 用 `@app.command()` 装饰器
   - 参考 `run_hm1l()` 函数（第 1019 行）的模式

## 验证

// turbo
9. 运行 import 检查：`cd /Users/tony/Documents/crypto/duo && .venv/bin/python -c "from backend.strategies import *; print('✅ All strategies imported successfully')"`

// turbo
10. 运行 CLI help 确认子命令已注册：`.venv/bin/duo backtest --help`
