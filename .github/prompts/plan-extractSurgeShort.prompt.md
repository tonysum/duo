# Plan: 提取 surgeshort.py 为回测平台组件 ✅ COMPLETED

从 surgeshort.py 提取回测逻辑并适配到当前平台，需要创建信号驱动的交易策略和扩展引擎支持动态止盈。

## Steps

1. ✅ **创建 SurgeShort 策略** [backend/strategies/surge_short.py](backend/strategies/surge_short.py)
   - 实现 `SurgeShortStrategy(BaseStrategy)`
   - 包含 3 级动态止盈 (33%/21%/10%)
   - 18% 止损
   - 72h 强制平仓

2. ✅ **扩展 BacktestConfig** [backend/backtest/config.py](backend/backtest/config.py)
   - 添加 `max_hold_hours` 参数
   - 添加 `entry_window_minutes` 参数

3. ✅ **创建风险过滤器模块** [backend/backtest/risk_filters.py](backend/backtest/risk_filters.py)
   - 提取 `check_premium_24h_change()` 过滤函数
   - 提取 `check_entry_gain()` 过滤函数
   - 可选启用的过滤器系统

4. ✅ **创建信号驱动回测引擎** [backend/backtest/signal_engine.py](backend/backtest/signal_engine.py)
   - 新引擎接收 `SurgeScanner` 信号列表
   - 按信号触发开仓
   - 支持多 symbol 并发持仓

5. ✅ **扩展 CLI 命令** [backend/cli/commands/backtest.py](backend/cli/commands/backtest.py)
   - 添加 `duo backtest surge-short` 子命令

## Usage

```bash
# 运行 Surge Short 回测
duo backtest surge-short --start 2025-11-01 --end 2026-01-20

# 自定义参数
duo backtest surge-short --capital 50000 --leverage 4 --threshold 5

# 禁用风险过滤器
duo backtest surge-short --no-filters
```

## Further Considerations

1. **多 symbol 支持** ✅ 已实现
   - SignalEngine 支持多 symbol 并发持仓
   - 每日扫描全市场信号

2. **Position 状态扩展** ⏸️ 暂不实现
   - 简化为 open/closed 两种状态
   - 观察模式/虚拟跟踪可后续添加

3. **5 分钟精度入场** ⏸️ 简化处理
   - 当前使用小时收盘价入场
   - 可后续添加 5m 精度
