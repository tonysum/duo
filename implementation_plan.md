# CSV 差异根因分析与修复计划

## 背景

| 指标 | 新平台 CSV (`Amplitude_ETHUSDT_*`) | 旧引擎 CSV (`eth_amplitude_v2_*`) |
|------|-------------------------------------|-----------------------------------|
| 最终资产 | **1,165,424** | **890,618** |
| 总交易数（含cancelled）| 109 | 109 |
| 活跃交易数 | 51 | 51 |
| 不一致交易 | 行59（8月22日 long）等多笔 | — |

两份 CSV 信号时序、进出场时间**完全相同**，差异全部来自 **PnL计算和资金管理逻辑**。

---

## 根因一：`Account.open_trade` double-deduction bug（最严重）

**文件：** [core/account.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py)

[open_trade()](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#169-213) 方法（用于 `PortfolioEngine`）在内部从 cash 扣款了**两次**：

```python
# 第203–211行
alloc = min(invest, self._cash)
commission = alloc * self._commission_rate
slippage   = alloc * self._slippage_pct
...
self._cash -= (alloc + commission + slippage)  # ← 扣了 alloc + fees
```

但 [engine.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine.py) 走的是另一条路径——直接调用 [open_position(trade)](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#100-108)：

```python
# engine.py 第150行
self._account.open_position(trade)
```

[open_position](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#100-108) 只扣 `invest`（正确），而 [open_trade](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#169-213) 还多扣了 commission + slippage（导致现金偏低，下一笔 invest 变小）。

> **注意**：engine.py 已走 [open_position](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#100-108) 路径（无此问题），新 CSV 是用 `ENGINE` 跑的。[open_trade](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#169-213) 路径目前只被 `PortfolioEngine` 调用，但逻辑仍然是错的，需一并修复。

---

## 根因二：8月22日 long 交易 TP/SL 判定相反

**CSV 对比：**

| | 新平台 | 旧引擎 |
|--|--------|--------|
| entry | 2025-08-22 14:00 @ 4611.80 | 相同 |
| exit | 2025-08-22 17:00 @ 4842.39 | 无 exit_time（exit_price=4335.09） |
| result | **tp** (pnl=+12041) | **failed/sl** (pnl=-14538) |

旧引擎此时 SL 价格为 `4335.092`（`long SL = entry * 0.9406`），而新平台同笔交易 SL = `stop_loss` 字段未在新 CSV 中显示。

旧引擎在 `Execution.resolve_exit` 中还会把 `entry_5m` 的 SL 写入 `trade.stop_loss_price`（即 `4335.092`）；但此笔旧引擎显示 `exit_time = empty`，说明该笔在旧引擎中被**当作 eob（end-of-backtest）pending 处理**，SL 价格 4335 是 SL 价格列，不是真实 exit price——这笔旧引擎实际 `result=failed`、`exit_price=4335.09` 表示 SL 触发，但 `exit_time` 为空是旧引擎的一个数据填写 bug。

**新平台的问题**：此笔 long 进场价 4611.80，TP = 4842.39（+5% ≈ small level）。新平台的 [close_position](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/account.py#136-190) 中 `pnl_pct = 59.8`（对应 small level TP），说明正确触发了 TP。

**旧引擎**：`result=failed`，`stop_loss_price=4335.09`，但持仓时长为空——对照上下文，旧引擎此时还有一个未结的 short 仓位（行58，`2025-08-19 short micro` 到 `2025-08-22 14:00:00` 结束），正好与此 long 的进场时间重叠。

> **真正原因**：旧引擎是 **two-pass** 架构（先收集所有信号再 resolve），单仓判断逻辑是 `entry_time < current_open_exit`。short 仓（行58）exit_time = `2025-08-22 14:00:00`，long 进场 entry_time = `2025-08-22 14:00:00`，判断 `not (14:00 < 14:00)` → **不被取消**，所以旧引擎两笔都拿到了资金。但仍然显示 failed，说明旧引擎的 failed 来自别处——`exit_time` 为空且 `exit_price=4335` 是 SL 价格而非实际成交价，意味着 2 pass resolve 中止时此笔 tag 为 pending/failed。  
>
> 新平台 bar-by-bar 实时处理：short 在 `2025-08-22 14:00` 关仓后，`account.cash` 恢复，long 信号在同一 bar 末尾收到，[has_position](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#84-87) 检查为 False → 成功开仓 → 后续触发 TP。**新平台结果更准确**。

---

## 根因三：`invest` 计算基础不同（复利细节差异）

| | 新平台 | 旧引擎 |
|--|--------|--------|
| invest 计算 | `account.cash * size_pct`（当前可用现金） | [capital_at(entry_time) * invest_ratio](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/account.py#109-118) |
| capital_at | 不适用 | O(log n) 二分查找已结算交易累积值 |

两者都是复利，但计算基础略有不同：新平台用的是 [cash](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#63-66)（已扣去在手仓位的保证金），旧引擎用 [capital_at](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/account.py#109-118) 是在所有已退出仓位后的总资金（等于 equity，不扣当前仓位）。

由于 amplitude 策略强制单仓，两者在数值上应接近，但行58（large micro short）持仓跨越多个月，期间 [cash](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#63-66) 为 0，[capital_at](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/account.py#109-118) 仍返回历史最后结算后的资金值。这导致后续几笔 invest 金额在两系统中出现偏差。

**修复**：新平台 [engine.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine.py) 的 invest 计算应改为：
```python
invest = self._account.equity * size_pct   # equity 包含开仓保证金
```

---

## 用户同意事项

> [!IMPORTANT]
> 根因二已确认**新平台结果更准确**（旧引擎在 8月22日有双仓 edge case bug）。修复不涉及新平台逻辑，只需修复 [open_trade](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#169-213) bug 和 invest 基础。

---

## 拟修改文件

### Core Layer

#### [MODIFY] [account.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py)

- [open_trade()](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#169-213)：移除多余的 `commission + slippage` 从 cash 中扣减（与 [open_position](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#100-108) 路径对齐，fees 在 close 时统一结算）
- [open_position()](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/account.py#100-108)：确保只扣 invest，不再重复扣 fees

#### [MODIFY] [engine.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/core/engine.py)

- 第136行：`invest = self._account.cash * size_pct` → 改为 `invest = self._account.equity * size_pct`
  - 原因：当有仓位开着（保证金已锁定）时，cash=0 会导致 invest=0。用 equity 才能正确反映账户总体规模。

---

## 验证计划

### 自动测试

```bash
cd /Users/tony/Documents/crypto/duo
python -m pytest backend/backtest/tests/test_core.py -v
```

验证已有的 [TestAccount](file:///Users/tony/Documents/crypto/duo/backend/backtest/tests/test_core.py#166-195) 测试仍通过。

### 重跑回测对比

修复后重新跑新平台 ETH 回测并对比 CSV：

```bash
cd /Users/tony/Documents/crypto/duo
python -m backend.backtest run \
    --strategy Amplitude \
    --symbol ETHUSDT \
    --start 2025-01-01 \
    --end 2026-02-21
```

检查生成的新 CSV 与旧引擎 [eth_amplitude_v2_20260221_185216.csv](file:///Users/tony/Documents/crypto/duo/reports/eth_amplitude_v2_20260221_185216.csv) 的差异：
- 活跃交易列表应相同（51笔）
- 主要 PnL 数值应更接近旧引擎（允许 <5% 差异，因为 TP/SL 判定精度和 invest 基础有轻微合理差异）
- 8月22日 long 交易：新平台应保持 tp 结果（更准确）
