---
description: 检查实盘运行状态和持仓安全
---

# 检查实盘状态

## 第 1 步：进程状态

1. 检查实盘进程是否存活：
```bash
# 查找运行中的 duo-live 进程
ps aux | grep -E "duo-live|live_position_monitor|paper_executor" | grep -v grep
```

## 第 2 步：日志检查

2. 查看最近的日志输出，关注错误和警告：
```bash
# 查看最近 50 行日志
tail -50 /path/to/duo-live/logs/app.log

# 搜索错误
grep -i "error\|exception\|critical" /path/to/duo-live/logs/app.log | tail -20

# 搜索 TP/SL 触发记录
grep -i "止盈\|止损\|take.profit\|stop.loss" /path/to/duo-live/logs/app.log | tail -10
```

## 第 3 步：持仓状态

3. 检查当前持仓是否都有保护单（TP/SL）：
```bash
# 查看当前持仓状态
curl -s http://localhost:port/api/positions | python3 -m json.tool
```

4. 对每个持仓确认：
   - ✅ 是否有对应的 TP 限价单
   - ✅ 是否有对应的 SL 止损单
   - ⚠️ 如果无保护单 → 立即手动挂单或触发恢复逻辑

## 第 4 步：资金状态

5. 检查账户余额和保证金使用率：
```bash
curl -s http://localhost:port/api/account | python3 -m json.tool
```

6. 关注指标：
   - 可用保证金 > 总保证金的 30%
   - 未实现盈亏是否在预期范围内
   - 是否有爆仓风险（保证金率 > 80% 需警惕）

## 第 5 步：信号监听

7. 确认信号监听器是否正常工作：
```bash
# 检查最近是否有信号记录
grep -i "signal\|信号" /path/to/duo-live/logs/app.log | tail -5
```

## 异常处理

如果发现异常：
- **进程死亡** → 检查日志中的最后错误，重启服务
- **持仓无保护单** → 立即调用 recover_positions 或手动在交易所挂单
- **API 连接失败** → 检查网络和 API Key 是否过期
- **保证金告警** → 考虑手动减仓或追加保证金
