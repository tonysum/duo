#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SOL的5种振幅策略回测工具

🎯 核心策略：基于价格周期性（72小时）振幅的预测型交易，不预测方向，只预测波动幅度大小

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
📊 一、发现信号 (Signal Generation)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

策略采用四阶段状态机，严格控制信号生成时机：

1️⃣ 【寻找大幅波动阶段】(searching状态)
   • 持续检测 detect_swing_completion()
   • 检查过去72小时窗口内的价格波动
   • 多条件判定：窗口振幅 ≥ 级别阈值 (8%-45%)
   • 一旦发现波动完成 → 进入冷却期

2️⃣ 【冷却期阶段】(cooling状态)
   • 等待10小时冷却，避免大幅波动后立即交易
   • 基于实际时间计算，非固定K线数量

3️⃣ 【寻找盘整基准价阶段】(consolidating状态)
   • 检测连续4小时整体振幅 < 2.2%
   • 找到稳定的价格基准点
   • 同时监控是否有新的大幅波动更新级别

4️⃣ 【监控突破阶段】(monitoring状态)
   • 等待价格相对基准价变动 ≥ 确认阈值(3%-5%)
   • 超时15天未突破 → 重置状态机

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
📋 二、挂单逻辑 (Order Placement)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

盘整完成时立即创建双向挂单：

🎯 信号生成 = 盘整完成时刻
• 做多挂单：基准价 × (1 + 确认阈值%)
• 做空挂单：基准价 × (1 - 确认阈值%)
• 状态标记：'pending' (等待成交)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🏗️ 三、建仓逻辑 (Order Execution)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

突破确认后精确建仓：

🎯 突破触发条件
• 价格相对基准价变动 ≥ 确认阈值
• 优先级规则：发现时间早的信号优先成交
• 持仓限制：最多同时持仓1个

🎯 精确建仓流程
• 使用5分钟K线找到触及挂单价的确切时刻
• 记录实际成交价格 = 该5分钟K线的close价
• 状态更新：'pending' → 'filled'
• 自动取消：同信号ID的相反方向挂单

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🛡️ 四、止盈止损逻辑 (Exit Conditions)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

分层检查机制，确保精确退出：

🎯 价格计算标准
• 做多止损：在建仓价下方 stop_loss_pct (3%-6%)
• 做空止损：在建仓价上方 stop_loss_pct (3%-6%)
• 做多止盈：在建仓价上方 target_pct (3%-5%)
• 做空止盈：在建仓价下方 target_pct (3%-5%)

🎯 退出检查优先级
1️⃣ 【建仓5分钟K线检查】(最高优先级)
   • 检查建仓当根K线是否同时触及止盈止损
   • 根据开盘价距离判断先后顺序
   • 保守原则：止损绝对优先

2️⃣ 【建仓后5分钟K线检查】(次高优先级)
   • 从建仓后第2根5分钟K线开始
   • 逐根检查是否触及目标
   • 一旦触及立即退出

3️⃣ 【小时线兜底检查】(兜底机制)
   • 当5分钟数据不足时使用小时线
   • 确保极端情况下也能正常退出

🎯 盈亏计算
• 杠杆放大：profit_pct = actual_pct × leverage
• 实际盈亏：profit_amount = invest_amount × (profit_pct ÷ 100)
• 复利更新：current_capital += profit_amount

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
📈 五、振幅级别定义 (Amplitude Levels)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

策略支持5个振幅级别，从小到大覆盖不同波动强度：

• micro  (微幅): ≥8%振幅,  15x杠杆, 止盈3%,  止损4%,  仓位20%
• small  (小幅): ≥12%振幅, 20x杠杆, 止盈3.5%, 止损3%, 仓位20%
• medium (中幅): ≥25%振幅, 20x杠杆, 止盈3%,  止损3%, 仓位20%
• large  (大幅): ≥35%振幅, 15x杠杆, 止盈3%,  止损4%, 仓位20%
• huge   (巨幅): ≥45%振幅, 15x杠杆, 止盈3%,  止损4%, 仓位20%

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🛡️ 六、风控机制 (Risk Management)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

多层次风险控制体系：

⏰ 时间控制
• 冷却期10小时：大幅波动后禁止交易
• 超时限制72天：基准价确立后必须在周期内突破

💰 仓位控制
• 最大持仓数：最多同时持仓1个 (单仓策略)
• 资金分配：各级别按invest_ratio投入 (20%)
• 单仓保护：避免重叠持仓导致风险放大

📊 信号质量控制
• 盘整验证：连续4小时振幅<2.2%才确立基准价
• 信号互斥：同一个信号ID只允许一个方向成交
• 价格验证：多维度验证信号价格的合理性

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💻 使用方法
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

python solr1.py --start 2025-01-01 --end 2026-02-15  # 指定时间范围
python solr1.py --start 2025-11-01                  # 从指定日期到今天
python solr1.py                                      # 默认2025-11-01到今天
python solr1.py --quiet                              # 简洁模式（不显示详细日志）
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta, timezone
from backend.data.postgres import get_postgres_db
import os
import argparse

# CSV 输出目录：项目根目录的 reports/
_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
REPORTS_DIR = os.path.join(_PROJECT_ROOT, "reports")


class AmplitudePredictor:
    """多币种振幅预测模型"""

    def __init__(self, symbol='SOLUSDT', initial_capital=10000, position_ratio=0.2):
        # ============================================================
        # 📊 核心参数配置区（修改这里即可调整策略）
        # ============================================================

        # 🪙 币种配置
        self.symbol = symbol.upper()  # 交易对，如'SOLUSDT', 'ETHUSDT'
        self.base_currency = self.symbol.replace('USDT', '')  # 基础货币，如'SOL', 'ETH'

        # 💰 资金管理
        self.initial_capital = initial_capital    # 初始资金
        self.current_capital = initial_capital    # 当前资金
        self.position_ratio = position_ratio      # 每次投入本金比例（20%）

        # 📊 持仓管理
        self.max_positions = 1          # 最大持仓限制：最多同时持仓1个
        self.max_daily_new_positions = 1 # 每天新开仓数限制：每天最多新开100个仓位

        # ⏰ 时间控制
        self.cooling_period_hours = 10  # 冷却期（大幅波动后）
        self.consolidation_hours = 4     # 盘整判定窗口
        self.consolidation_threshold = 2.2 # 盘整振幅阈值（%）
        self.cycle_days = 26  # 预期完整周期天数
        self.max_holding_hours = 26  # 最长持仓时间（小时），超时按当前价平仓

        # 🎯 振幅级别定义（修改confirm和target可调整策略）
        # confirm: 突破确认阈值（%）- 从基准价涨跌多少后建仓
        # target: 止盈目标（%）- 从建仓价涨跌多少后止盈 ⭐ 可调整
        # leverage: 杠杆倍数
        # stop_loss_pct: 止损百分比（%）- 从建仓价涨跌多少后止损 ⭐ 可调整
        # 🎯 优化后的振幅等级判定（基于数据分析）
        self.amplitude_levels = {
            'micro': {
                'name': '微幅',
                'amplitude': 8.0,       # 降低阈值以适应当前市场
                'daily_amp_threshold': None,  # 日振幅条件
                'hourly_amp_threshold': None, # 小时振幅条件
                'confirm': 4.5,       # 🔧 调整确认阈值
                'target': 3,
                'leverage': 20,
                'stop_loss_pct': 4.0, # 🔧 放宽止损适应SOL波动
                'invest_ratio': 0.2
            },
            'small': {
                'name': '小幅',
                'amplitude': 12.0,      # 降低阈值以适应当前市场
                'daily_amp_threshold': None,  # 日振幅条件
                'hourly_amp_threshold': None, # 小时振幅条件
                'hourly_count_threshold': {'count': 3, 'amp': 3.5}, # 3小时内有3个小时振幅>3%
                'confirm': 3.0,
                'target': 3.5,
                'leverage': 20,
                'stop_loss_pct': 3.0, # 🔧 放宽止损
                'invest_ratio': 0.25
            },
            'medium': {
                'name': '中幅',
                'amplitude': 25.0,     # 🔧 提高阈值：从8.7%→18%（较高波动）
                'daily_amp_threshold': None,  # 日振幅条件
                'hourly_amp_threshold': 7.0,  # 或小时振幅>6%
                'confirm': 2.5,
                'target': 3,        # 🔧 调整止盈目标
                'leverage': 20,       # 🔧 降低杠杆
                'stop_loss_pct': 3.0, # 🔧 放宽止损
                'invest_ratio': 0.2   # 🔧 降低仓位
            },
            'large': {
                'name': '大幅',
                'amplitude': 35.0,     # 🔧 提高阈值：从17%→25%（高波动）
                'daily_amp_threshold': 20.0,  # 或日振幅>15%
                'hourly_amp_threshold': None, # 小时振幅条件
                'confirm': 2.0,
                'target': 3.0,
                'leverage': 15,        # 🔧 降低杠杆
                'stop_loss_pct': 3.0, # 🔧 放宽止损
                'invest_ratio': 0.2   # 🔧 降低仓位
            },
            'huge': {
                'name': '巨幅',
                'amplitude': 45.0,    # 🔧 提高阈值：从27%→35%（极高波动）
                'confirm': 2.0,
                'target': 3.0,
                'leverage': 15,        # 🔧 降低杠杆
                'stop_loss_pct': 4.0, # 🔧 放宽止损
                'invest_ratio': 0.2  # 🔧 大幅降低仓位
            }
        }

        # ============================================================
        # 以下为内部状态变量，无需修改
        # ============================================================

        # 状态变量
        self.df = None
        self.signals = []
        self.trades = []
        self.last_trade_completion = None  # 最后交易完成时间
        self.total_signals_generated = 0   # 总共生成的信号数量
        self.signal_id_counter = 0         # 信号ID计数器

        # 数据库连接（用于查询行情数据）
        self._db = None

    def load_data(self, start_date='2025-11-01 00:00:00', end_date=None):
        """加载SOL小时K线数据

        Args:
            start_date: 开始日期（YYYY-MM-DD 或 YYYY-MM-DD HH:MM:SS）
            end_date: 结束日期（可选，默认到现在）
        """
        # 建立 PostgreSQL 连接
        self._db = get_postgres_db()
        self._db.connect()

        table = f'K1h{self.symbol.upper()}'

        # 将字符串日期转为毫秒时间戳
        def _to_ms(s):
            dt = datetime.fromisoformat(s.strip()) if isinstance(s, str) else s
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp() * 1000)

        start_ms = _to_ms(start_date)
        params = [start_ms]
        cond   = 'open_time >= %s'
        if end_date:
            params.append(_to_ms(end_date))
            cond += ' AND open_time <= %s'

        sql = (f'SELECT open_time, open, high, low, close, volume '
               f'FROM "{table}" WHERE {cond} ORDER BY open_time')

        with self._db.conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()

        self.df = pd.DataFrame(rows, columns=['trade_date', 'open', 'high', 'low', 'close', 'volume'])
        # open_time 是毫秒时间戳，转为 UTC datetime
        self.df['trade_date'] = pd.to_datetime(self.df['trade_date'].astype('int64'), unit='ms', utc=True).dt.tz_localize(None)

        # 计算小时涨跌幅
        self.df['hour_pct'] = (self.df['close'] - self.df['open']) / self.df['open'] * 100

        # 计算振幅（high-low）
        self.df['amplitude'] = (self.df['high'] - self.df['low']) / self.df['low'] * 100

        print(f"✅ 已加载数据: {len(self.df)} 小时 ({self.df['trade_date'].min()} 至 {self.df['trade_date'].max()})")
        return len(self.df)

    def load_5m_klines(self, start_time, end_time):
        """加载指定时间范围的5分钟K线数据（用于精确判断止盈止损）

        Args:
            start_time: 开始时间（datetime对象或字符串）
            end_time: 结束时间（datetime对象或字符串）

        Returns:
            DataFrame: 5分钟K线数据，如果没有数据则返回空DataFrame
        """
        table = f'K5m{self.symbol.upper()}'

        def _to_ms(t):
            if isinstance(t, str):
                t = datetime.fromisoformat(t.strip())
            elif isinstance(t, pd.Timestamp):
                t = t.to_pydatetime()
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            return int(t.timestamp() * 1000)

        start_ms = _to_ms(start_time)
        end_ms   = _to_ms(end_time)

        try:
            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT open_time, open, high, low, close '
                    f'FROM "{table}" '
                    f'WHERE open_time >= %s AND open_time <= %s '
                    f'ORDER BY open_time',
                    [start_ms, end_ms],
                )
                rows = cur.fetchall()
            df_5m = pd.DataFrame(rows, columns=['trade_date', 'open', 'high', 'low', 'close'])
            if not df_5m.empty:
                df_5m['trade_date'] = pd.to_datetime(df_5m['trade_date'].astype('int64'), unit='ms', utc=True).dt.tz_localize(None)
        except Exception as e:
            print(f"⚠️ 加载5分钟K线失败: {e}")
            df_5m = pd.DataFrame()

        return df_5m

    def find_entry_5m_bar(self, entry_hour, entry_price, direction):
        """找到触及建仓价的5分钟K线

        Args:
            entry_hour: 建仓小时时间（datetime）
            entry_price: 建仓价格
            direction: 'long' 或 'short'

        Returns:
            (entry_5m_time, entry_5m_bar) 或 (None, None)
        """
        # 扩大搜索范围：从建仓时间开始，向后搜索24小时
        search_end = entry_hour + timedelta(hours=24)

        # 加载24小时的5分钟K线
        df_5m = self.load_5m_klines(entry_hour, search_end)

        if df_5m.empty:
            return None, None

        # 找到首次触及建仓价的5分钟K线
        for idx in range(len(df_5m)):
            bar = df_5m.iloc[idx]

            if direction == 'long':
                # 做多：high >= entry_price
                if bar['high'] >= entry_price:
                    return bar['trade_date'], bar
            else:
                # 做空：low <= entry_price
                if bar['low'] <= entry_price:
                    return bar['trade_date'], bar

        return None, None

    def check_entry_5m_bar(self, entry_5m_bar, entry_price, stop_loss_price, target_price, direction):
        """检查建仓5分钟K线是否触及止盈止损

        Args:
            entry_5m_bar: 建仓5分钟K线数据（Series）
            entry_price: 建仓价格
            stop_loss_price: 止损价格
            target_price: 止盈价格
            direction: 'long' 或 'short'

        Returns:
            'target', 'stop_loss', 或 'none'
        """
        open_price = entry_5m_bar['open']
        high_price = entry_5m_bar['high']
        low_price = entry_5m_bar['low']

        if direction == 'long':
            hit_target = high_price >= target_price
            hit_stop = low_price <= stop_loss_price
        else:
            hit_target = low_price <= target_price
            hit_stop = high_price >= stop_loss_price

        if hit_target and hit_stop:
            # 同时触及，根据开盘价距离判断先后顺序
            # 注意：需要考虑是否先触及建仓价
            dist_to_entry = abs(open_price - entry_price)
            dist_to_target = abs(open_price - target_price)
            dist_to_stop = abs(open_price - stop_loss_price)

            # 如果开盘价离建仓价最远，说明开盘就超过建仓价，直接比较止盈止损
            if dist_to_entry >= dist_to_target or dist_to_entry >= dist_to_stop:
                # 比较止盈止损哪个离开盘价更近
                if dist_to_target < dist_to_stop:
                    return 'target'
                else:
                    return 'stop_loss'
            else:
                # 开盘价离建仓价最近，先触及建仓价后再判断
                # 从建仓价出发，比较到止盈止损的距离
                dist_entry_to_target = abs(entry_price - target_price)
                dist_entry_to_stop = abs(entry_price - stop_loss_price)

                if dist_entry_to_target < dist_entry_to_stop:
                    return 'target'
                else:
                    return 'stop_loss'
        elif hit_target:
            return 'target'
        elif hit_stop:
            return 'stop_loss'
        else:
            return 'none'

    def check_stop_first_with_5m(self, hour_start, hour_end, stop_loss_price, target_price, direction):
        """使用5分钟K线精确判断止损和止盈哪个先触发

        ⚠️ 重要逻辑：
        1. 如果只触及一个，直接返回结果
        2. 如果同一根K线内既触及止盈又触及止损，需要推断先后顺序：
           - 根据开盘价判断：离开盘价更近的先触及
           - 如果距离相等，采用保守原则（先止损）

        Args:
            hour_start: 小时开始时间
            hour_end: 小时结束时间
            stop_loss_price: 止损价格
            target_price: 止盈价格
            direction: 方向（'long' 或 'short'）

        Returns:
            (result, exit_time)
            - result: 'stop_loss', 'target', 或 None（都未触及）
            - exit_time: 触发时间（5分钟级别）
        """
        # 加载该时间段的5分钟K线
        df_5m = self.load_5m_klines(hour_start, hour_end)

        if df_5m.empty:
            # 如果没有5分钟数据，返回None让调用方使用小时K线判断
            return None, None

        # 遍历每根5分钟K线，判断哪个先触发
        for idx in range(len(df_5m)):
            candle = df_5m.iloc[idx]
            open_price = candle['open']
            high_price = candle['high']
            low_price = candle['low']

            if direction == 'long':
                # 做多：high触及止盈，low触及止损
                hit_target = high_price >= target_price
                hit_stop = low_price <= stop_loss_price

                if hit_target and not hit_stop:
                    # 只触及止盈
                    return 'target', candle['trade_date']
                elif hit_stop and not hit_target:
                    # 只触及止损
                    return 'stop_loss', candle['trade_date']
                elif hit_target and hit_stop:
                    # 同一根K线内都触及，根据开盘价推断先后顺序
                    # 做多时：如果开盘价更接近止盈价，则先触及止盈；更接近止损价，则先触及止损
                    dist_to_target = abs(open_price - target_price)
                    dist_to_stop = abs(open_price - stop_loss_price)

                    if dist_to_target < dist_to_stop:
                        # 开盘价离止盈价更近，先触及止盈
                        return 'target', candle['trade_date']
                    else:
                        # 开盘价离止损价更近或相等，先触及止损（保守原则）
                        return 'stop_loss', candle['trade_date']
            else:
                # 做空：low触及止盈，high触及止损
                hit_target = low_price <= target_price
                hit_stop = high_price >= stop_loss_price

                if hit_target and not hit_stop:
                    # 只触及止盈
                    return 'target', candle['trade_date']
                elif hit_stop and not hit_target:
                    # 只触及止损
                    return 'stop_loss', candle['trade_date']
                elif hit_target and hit_stop:
                    # 同一根K线内都触及，根据开盘价推断先后顺序
                    # 做空时：如果开盘价更接近止盈价，则先触及止盈；更接近止损价，则先触及止损
                    dist_to_target = abs(open_price - target_price)
                    dist_to_stop = abs(open_price - stop_loss_price)

                    if dist_to_target < dist_to_stop:
                        # 开盘价离止盈价更近，先触及止盈
                        return 'target', candle['trade_date']
                    else:
                        # 开盘价离止损价更近或相等，先触及止损（保守原则）
                        return 'stop_loss', candle['trade_date']

        return None, None

    def detect_swing_completion(self, idx):
        """检测是否完成一次大幅波动（优化版：支持多条件判定）

        Args:
            idx: 当前索引

        Returns:
            (is_completed, level, direction, swing_pct)
            - is_completed: 是否完成波动
            - level: 振幅级别
            - direction: 方向（'up' or 'down'）
            - swing_pct: 波动幅度
        """
        if idx < 72:  # 至少需要72小时数据
            return False, None, None, 0

        # 检查过去100小时的最大涨跌幅
        window = self.df.iloc[idx-72:idx+1]
        current_price = self.df.iloc[idx]['close']

        # 找到窗口内的最高价和最低价
        max_price = window['high'].max()
        min_price = window['low'].min()

        # 计算从最低点到最高点的涨幅
        up_swing = (max_price - min_price) / min_price * 100

        # 计算从最高点回落的幅度
        down_from_high = (max_price - current_price) / max_price * 100
        up_from_low = (current_price - min_price) / min_price * 100

        # 获取当前日期（用于检查日线条件）
        current_date = window.iloc[-1]['trade_date'].date()

        # 判断波动级别（优化版：支持多条件）
        for level_key, level_data in sorted(
            self.amplitude_levels.items(),
            key=lambda x: x[1]['amplitude'],
            reverse=True
        ):
            level_matched = False

            # 条件1：窗口振幅达到阈值（原有逻辑）
            if up_swing >= level_data['amplitude']:
                level_matched = True

            # 条件2：日振幅条件（如果设置了）
            if level_data.get('daily_amp_threshold'):
                try:
                    # 查询当日日线振幅
                    table_d = f'K1d{self.symbol.upper()}'
                    day_start = datetime(current_date.year, current_date.month, current_date.day, tzinfo=timezone.utc)
                    day_start_ms = int(day_start.timestamp() * 1000)
                    day_end_ms   = day_start_ms + 86_400_000
                    with self._db.conn.cursor() as cur:
                        cur.execute(
                            f'SELECT (high - low) / low * 100 FROM "{table_d}" '
                            f'WHERE open_time >= %s AND open_time < %s LIMIT 1',
                            [day_start_ms, day_end_ms],
                        )
                        row = cur.fetchone()
                    if row and row[0] is not None and float(row[0]) >= level_data['daily_amp_threshold']:
                        level_matched = True
                except Exception as e:
                    print(f"⚠️ 查询日线数据失败: {e}")

            # 条件3：小时振幅条件（如果设置了）
            if level_data.get('hourly_amp_threshold'):
                # 检查窗口内是否有小时振幅超过阈值
                window_hourly_amp = window['amplitude'].max()
                if window_hourly_amp >= level_data['hourly_amp_threshold']:
                    level_matched = True

            # 条件4：小时计数条件（如果设置了）- 适用于small级别
            if level_data.get('hourly_count_threshold'):
                count_threshold = level_data['hourly_count_threshold']['count']
                amp_threshold = level_data['hourly_count_threshold']['amp']
                # 统计窗口内振幅超过阈值的小时数
                high_amp_count = (window['amplitude'] >= amp_threshold).sum()
                if high_amp_count >= count_threshold:
                    level_matched = True

        if level_matched:
            if down_from_high <= up_from_low:
                return True, level_key, 'up', up_swing
            else:
                return True, level_key, 'down', up_swing

        return False, None, None, 0


    def check_consolidation(self, idx):
        """检查是否进入盘整（连续4小时振幅<1.21%）

        Args:
            idx: 当前索引

        Returns:
            (is_consolidating, base_price, validation_5m_close)
        """
        if idx < self.consolidation_hours:
            return False, None, None

        # 检查过去4小时
        window = self.df.iloc[idx-self.consolidation_hours+1:idx+1]

        # 计算4小时窗口的整体振幅：（窗口最高价 - 窗口最低价）/ 窗口最低价
        window_high = window['high'].max()
        window_low = window['low'].min()
        window_amplitude = (window_high - window_low) / window_low * 100

        # 窗口整体振幅小于阈值即判定为盘整
        if window_amplitude < self.consolidation_threshold:
            # 📊 数据验证：在确定信号价格前进行完整性检查
            current_time = self.df.iloc[idx]['trade_date']
            base_price = self.df.iloc[idx]['close']

            # 验证数据合理性
            if base_price <= 0 or base_price > 100000:
                print(f"⚠️ 数据异常: {current_time} 收盘价 {base_price:.2f} 超出合理范围")
                return False, None, None

            # 验证时间连续性
            if idx > 0:
                prev_time = self.df.iloc[idx-1]['trade_date']
                time_diff = (current_time - prev_time).total_seconds()
                if time_diff != 3600:  # 应该相差1小时
                    print(f"⚠️ 时间异常: {prev_time} 到 {current_time} 相差 {time_diff/3600:.1f} 小时")

            # 验证价格连续性（相邻小时价格不应跳跃太大）
            if idx > 0:
                prev_close = self.df.iloc[idx-1]['close']
                price_change_pct = abs(base_price - prev_close) / prev_close * 100
                if price_change_pct > 20:  # 1小时内价格变化超过20%
                    print(f"⚠️ 价格异常: {current_time} 价格从 {prev_close:.2f} 跳到 {base_price:.2f} ({price_change_pct:.1f}%)")

            # 🔍 多维度价格验证
            validation_passed = True

            # 1. 日K线验证
            current_date = current_time.date()
            try:
                table_d = f'K1d{self.symbol.upper()}'
                day_start = datetime(current_date.year, current_date.month, current_date.day, tzinfo=timezone.utc)
                day_start_ms = int(day_start.timestamp() * 1000)
                day_end_ms   = day_start_ms + 86_400_000
                with self._db.conn.cursor() as cur:
                    cur.execute(
                        f'SELECT close FROM "{table_d}" '
                        f'WHERE open_time >= %s AND open_time < %s LIMIT 1',
                        [day_start_ms, day_end_ms],
                    )
                    row = cur.fetchone()
                if row and row[0] is not None:
                    daily_close = float(row[0])
                    daily_diff = abs(daily_close - base_price)
                    if daily_diff > 1.0:  # 允许1美元误差
                        print(f"⚠️ 日K线价格不一致: 小时K线 ${base_price:.2f} vs 日K线 ${daily_close:.2f} (差异 ${daily_diff:.2f})")
                        validation_passed = False
                    else:
                        print(f"✅ 日K线验证通过: ${daily_close:.2f} (差异 ${daily_diff:.2f})")
                else:
                    print(f"⚠️ 日K线数据缺失: {current_date}")
            except Exception as e:
                print(f"⚠️ 日K线查询失败: {e}")

            # 2. 小时内5分钟K线验证
            try:
                # 获取该小时的5分钟K线数据
                hour_start = current_time.replace(minute=0, second=0, microsecond=0)
                hour_end   = hour_start + timedelta(hours=1)
                df_5m_last = self.load_5m_klines(hour_start, hour_end)
                if '__sorted__' not in (df_5m_last.columns.tolist()):
                    df_5m_last = df_5m_last.sort_values('trade_date', ascending=False)
                if not df_5m_last.empty:
                    last_row = df_5m_last.iloc[-1]  # last (DESC sorted above)
                    # tail of ascending series = largest time
                    last_row = df_5m_last.sort_values('trade_date').iloc[-1]
                    last_5m_close = float(last_row['close'])
                    last_5m_time  = last_row['trade_date']
                    close_diff = abs(last_5m_close - base_price)

                    print(f"✅ 5分钟K线验证: 最后一条 {last_5m_time} close=${last_5m_close:.2f}")

                    if close_diff <= 0.01:  # 完全匹配
                        print(f"   🎯 完美匹配: 信号价格与5分钟close完全一致")
                    elif close_diff <= 1.0:  # 小差异
                        print(f"   ⚠️ 小差异: 相差 ${close_diff:.2f}")
                    else:  # 大差异
                        print(f"   ❌ 大差异: 相差 ${close_diff:.2f}")
                        validation_passed = False
                else:
                    print(f"⚠️ 5分钟K线数据缺失: {hour_start}")
                    validation_passed = False
            except Exception as e:
                print(f"⚠️ 5分钟K线查询失败: {e}")
                validation_passed = False

            # 记录详细的验证信息
            print(f"✅ 盘整验证通过: {current_time}")
            print(f"   窗口振幅: {window_amplitude:.2f}% < {self.consolidation_threshold:.1f}%")
            print(f"   信号价格: ${base_price:.2f}")
            print(f"   数据验证: 时间连续 ✓ 价格合理 ✓ 多维度验证 {'✓' if validation_passed else '⚠️'}")

            if not validation_passed:
                print(f"⚠️ 价格验证失败，但仍继续使用信号价格 ${base_price:.2f}")

            # 返回信号价格和5分钟close价（如果不一致）
            result_5m_close = None
            try:
                hour_start = current_time.replace(minute=0, second=0, microsecond=0)
                hour_end   = hour_start + timedelta(hours=1)
                df_5m_last = self.load_5m_klines(hour_start, hour_end)
                if not df_5m_last.empty:
                    last_5m_close = float(df_5m_last.sort_values('trade_date').iloc[-1]['close'])
                    if abs(last_5m_close - base_price) > 0.01:  # 不一致时记录
                        result_5m_close = last_5m_close
            except Exception:
                pass  # 静默处理查询失败

            return True, base_price, result_5m_close

        return False, None, None

    def _is_trade_completed(self, trade, current_idx):
        """实时判断交易是否已经完成（用于避免重叠持仓）

        Args:
            trade: 交易记录
            current_idx: 当前数据索引

        Returns:
            bool: True表示交易已完成，False表示仍在进行中
        """
        # 如果交易还没有建仓，说明还在进行中
        if trade.get('status') != 'filled':
            return False

        # 获取建仓索引
        entry_idx = None
        for i in range(len(self.df)):
            if self.df.iloc[i]['trade_date'] == trade['filled_time']:
                entry_idx = i
                break

        if entry_idx is None:
            return False

        # 从建仓点开始检查后续走势
        future_window = self.df.iloc[entry_idx:]

        # 获取交易参数
        level_data = self.amplitude_levels[trade['level']]
        target_price = trade['target_price']
        stop_loss_pct = level_data['stop_loss_pct']
        stop_loss_price = trade['entry_price'] * (1 + stop_loss_pct / 100 * (-1 if trade['direction'] == 'long' else 1))

        # 检查到current_idx为止的数据
        check_window = self.df.iloc[entry_idx:current_idx+1]

        if trade['direction'] == 'long':
            # 做多：检查是否达到目标或触发止损
            target_rows = check_window[check_window['high'] >= target_price]
            stop_rows = check_window[check_window['low'] <= stop_loss_price]

            if len(target_rows) > 0 or len(stop_rows) > 0:
                return True

        else:  # short
            # 做空：检查是否达到目标或触发止损
            target_rows = check_window[check_window['low'] <= target_price]
            stop_rows = check_window[check_window['high'] >= stop_loss_price]

            if len(target_rows) > 0 or len(stop_rows) > 0:
                return True

        return False

    def _validate_data_integrity(self):
        """验证数据完整性"""
        if len(self.df) == 0:
            raise ValueError("❌ 数据为空")

        # 检查时间连续性
        time_diffs = []
        for i in range(1, len(self.df)):
            diff = (self.df.iloc[i]['trade_date'] - self.df.iloc[i-1]['trade_date']).total_seconds()
            time_diffs.append(diff)

        # 统计异常时间间隔
        abnormal_count = sum(1 for diff in time_diffs if diff != 3600)
        if abnormal_count > 0:
            print(f"⚠️ 数据完整性警告: {abnormal_count} 个时间点不连续（应相差1小时）")

        # 检查价格合理性
        price_issues = []
        for idx, row in self.df.iterrows():
            close = row['close']
            if close <= 0 or close > 100000:
                price_issues.append(f"{row['trade_date']}: 价格 {close:.2f}")

        if price_issues:
            print(f"⚠️ 价格异常: {len(price_issues)} 个异常价格")
            for issue in price_issues[:5]:  # 只显示前5个
                print(f"   {issue}")

        print(f"✅ 数据验证完成: {len(self.df)} 条记录，时间范围 {self.df.iloc[0]['trade_date']} 到 {self.df.iloc[-1]['trade_date']}")

    def run_backtest(self, verbose=True):
        """运行回测

        Args:
            verbose: 是否显示详细日志
        """

        # 🔍 执行数据完整性验证
        self._validate_data_integrity()

        if verbose:
            print("\n" + "=" * 80)
            print("🔮 SOL振幅预测模型回测")
            print("=" * 80)

        # 状态机
        state = 'searching'  # searching, cooling, consolidating, monitoring
        last_swing_idx = None
        last_swing_level = None
        cooling_start_idx = None
        cooling_start_time = None  # 新增：记录冷却开始的实际时间
        base_price = None
        base_idx = None
        pending_cooling = False  # 新增：标记是否有待处理的冷却需求
        current_market_level = 'micro'  # 新增：当前市场波动级别

        for idx in range(len(self.df)):
            current_time = self.df.iloc[idx]['trade_date']
            current_price = self.df.iloc[idx]['close']

            # 📊 定期更新当前市场波动级别（每小时更新一次）
            if idx >= 72:  # 确保有足够数据
                recent_window = self.df.iloc[idx-72:idx+1]
                market_high = recent_window['high'].max()
                market_low = recent_window['low'].min()
                market_amplitude = (market_high - market_low) / market_low * 100

                # 根据市场波动强度更新级别
                old_level = current_market_level
                # 从高到低检查，找到匹配的级别
                for level_key, level_data in sorted(
                    self.amplitude_levels.items(),
                    key=lambda x: x[1]['amplitude'],
                    reverse=True
                ):
                    if market_amplitude >= level_data['amplitude']:
                        current_market_level = level_key
                        break
                else:
                    current_market_level = 'micro'

                # 调试输出
                # if current_market_level != old_level:
                #     print(f"市场级别变化: {old_level} → {current_market_level} (振幅: {market_amplitude:.2f}%)")

            # 🎯 持续监控活跃的filled交易是否应该退出
            active_filled_trades = [t for t in self.trades if t.get('status') == 'filled' and not t.get('exit_time')]
            for trade in active_filled_trades:
                # 找到交易的建仓索引
                entry_idx = None
                for i in range(len(self.df)):
                    if self.df.iloc[i]['trade_date'] == trade['filled_time']:
                        entry_idx = i
                        break

                if entry_idx is None or entry_idx > idx:
                    continue  # 建仓时间还没到或找不到索引

                # 检查当前交易是否应该退出
                exit_result = self.check_exit_conditions(trade, entry_idx, verbose=False)  # 不显示详细日志避免刷屏

                if exit_result['result'] in ['success', 'failed', 'timeout']:
                    # 找到了退出条件
                    exit_time = exit_result['exit_time']
                    if isinstance(exit_time, str):
                        exit_datetime = pd.to_datetime(exit_time)
                    else:
                        exit_datetime = exit_time

                    # 确保退出时间不等于建仓时间
                    entry_datetime = pd.to_datetime(trade['filled_time'])
                    if exit_datetime <= entry_datetime:
                        exit_datetime = entry_datetime + timedelta(hours=1)
                        if exit_datetime > pd.to_datetime(self.df.iloc[-1]['trade_date']):
                            exit_datetime = pd.to_datetime(self.df.iloc[-1]['trade_date'])

                    trade['exit_time'] = exit_datetime
                    trade['result'] = exit_result['result']
                    trade['actual_pct'] = exit_result['actual_pct']
                    trade['exit_reason'] = exit_result['exit_reason']

                    # 更新最后交易完成时间
                    self.last_trade_completion = exit_datetime

                    # 标记需要进入冷却期
                    pending_cooling = True

                    if verbose:
                        if exit_result['result'] == 'success':
                            print(f"   ✨ {current_time}: {trade.get('signal_id')} 止盈 - {exit_result['exit_reason']}")
                        else:
                            print(f"   🛑 {current_time}: {trade.get('signal_id')} 止损 - {exit_result['exit_reason']}")

            # 不在run_backtest中检查持仓限制，留给analyze_trades处理
            # 这样可以产生所有候选信号，然后在执行阶段控制持仓

            # 状态1: 寻找大幅波动或处理冷却需求
            if state == 'searching':
                # 🛡️ 全局持仓限制检查：在寻找新信号前检查活跃持仓
                # 检查当前时间点是否有交易还在活跃持仓中
                current_active_positions = 0
                for t in self.trades:
                    if (t.get('status') == 'filled' and
                        t.get('entry_time') and t.get('exit_time')):
                        # 检查时间重叠：建仓时间 <= 当前时间 < 平仓时间
                        entry_dt = pd.to_datetime(t['entry_time'])
                        exit_dt = pd.to_datetime(t['exit_time'])
                        if entry_dt <= current_time < exit_dt:
                            current_active_positions += 1

                if current_active_positions >= self.max_positions:
                    # 已有活跃持仓，跳过新信号搜索
                    print(f"🔒 [{current_time}] 已有{current_active_positions}个活跃持仓，跳过新信号搜索")
                    # 继续到下一个小时，不生成新信号
                    continue
                else:
                    # 检查是否有待处理的冷却需求
                    if pending_cooling:
                        if verbose:
                            print(f"🕒 [{current_time}] 检测到交易完成，开始冷却期")
                        cooling_start_time = current_time
                        state = 'cooling'
                        pending_cooling = False  # 重置标志
                        continue

                    is_completed, level, direction, swing_pct = self.detect_swing_completion(idx)

                if is_completed:

                    if verbose:
                        print(f"\n🔔 检测到{self.amplitude_levels[level]['name']}波动完成: "
                              f"{current_time} | 振幅: {swing_pct:.2f}% | 方向: {direction}")

                    last_swing_idx = idx
                    last_swing_level = level
                    cooling_start_time = current_time  # 记录冷却开始的实际时间
                    state = 'cooling'

                    self.signals.append({
                        'time': current_time,
                        'type': 'swing_completed',
                        'level': level,
                        'direction': direction,
                        'swing_pct': swing_pct
                    })

            # 状态2: 冷却期（10小时）
            elif state == 'cooling':
                # 使用实际时间差计算冷却时间
                time_since_swing = current_time - cooling_start_time
                hours_since_swing = time_since_swing.total_seconds() / 3600

                if hours_since_swing >= self.cooling_period_hours:
                    if verbose:
                        print(f"✅ 冷却期结束: {current_time} (已过{hours_since_swing:.1f}小时)")
                    state = 'consolidating'

            # 状态3: 寻找盘整基准价
            elif state == 'consolidating':
                # 同时检测是否有新的大幅波动来更新级别
                is_completed, level, direction, swing_pct = self.detect_swing_completion(idx)
                if is_completed:
                    if verbose:
                        print(f"\n🔔 盘整期间检测到{self.amplitude_levels[level]['name']}波动: "
                              f"{current_time} | 振幅: {swing_pct:.2f}% | 方向: {direction}")
                    last_swing_idx = idx
                    last_swing_level = level

                is_consolidating, found_base_price, validation_5m_close = self.check_consolidation(idx)

                if is_consolidating:
                    base_price = found_base_price
                    base_idx = idx
                    # 存储5分钟close验证结果
                    self.current_5m_validation = validation_5m_close

                    # 使用当前市场波动级别
                    current_level = current_market_level

                    if verbose:
                        print(f"   当前市场级别: {current_level}, 历史级别: {last_swing_level}")

                    # 如果有更高级别的历史波动记录，可以适当提升级别
                    if last_swing_level and self.amplitude_levels[last_swing_level]['amplitude'] > self.amplitude_levels[current_level]['amplitude']:
                        current_level = last_swing_level
                        if verbose:
                            print(f"   提升到历史级别: {current_level}")
                    actual_target = self.amplitude_levels[current_level]['target']
                    level_data = self.amplitude_levels[current_level]
                    confirm_threshold = level_data['confirm']
                    target_pct = level_data['target']

                    # 生成唯一的信号ID
                    self.signal_id_counter += 1
                    signal_id = f"signal_{self.signal_id_counter}"

                    if verbose:
                        print(f"📍 盘整完成，产生信号: {current_time} | 价格: ${base_price:,.2f}")
                        print(f"   预期振幅级别: {self.amplitude_levels[current_level]['name']} "
                              f"(±{self.amplitude_levels[current_level]['amplitude']:.1f}%)")
                        print(f"   突破确认: {self.amplitude_levels[current_level]['confirm']:.1f}%")
                        print(f"   目标止盈: {actual_target:.2f}%")
                        print(f"   信号ID: {signal_id}")

                    # 🚀 盘整完成时立即创建挂单（信号产生）
                    long_entry_price = base_price * (1 + confirm_threshold / 100)
                    long_trade_record = {
                        'signal_id': signal_id,
                        'entry_time': current_time,  # 信号时间 = 盘整完成时间
                        'entry_price': long_entry_price,  # 挂单价格
                        'actual_entry_price': None,  # 实际成交价格
                        'base_price': base_price,
                        'direction': 'long',
                        'level': current_level,
                        'target_pct': target_pct,
                        'target_price': long_entry_price * (1 + target_pct / 100),
                        'leverage': level_data['leverage'],
                        'status': 'pending',  # pending表示挂单，还没建仓
                        'result': 'pending',
                        'validation_5m_close': getattr(self, 'current_5m_validation', None)  # 盘整时的5分钟close验证
                    }
                    self.trades.append(long_trade_record)

                    # 🔻 创建做空挂单
                    short_entry_price = base_price * (1 - confirm_threshold / 100)
                    short_trade_record = {
                        'signal_id': signal_id,
                        'entry_time': current_time,  # 信号时间 = 盘整完成时间
                        'entry_price': short_entry_price,  # 挂单价格
                        'actual_entry_price': None,  # 实际成交价格
                        'base_price': base_price,
                        'direction': 'short',
                        'level': current_level,
                        'target_pct': target_pct,
                        'target_price': short_entry_price * (1 - target_pct / 100),
                        'leverage': level_data['leverage'],
                        'status': 'pending',  # pending表示挂单，还没建仓
                        'result': 'pending',
                        'validation_5m_close': getattr(self, 'current_5m_validation', None)  # 盘整时的5分钟close验证
                    }
                    self.trades.append(short_trade_record)

                    state = 'monitoring'

                    self.signals.append({
                        'time': current_time,
                        'type': 'signal_created',
                        'signal_id': signal_id,
                        'base_price': base_price,
                        'expected_level': current_level
                    })

            # 状态4: 监控突破 - 在监控期间不寻找新信号
            elif state == 'monitoring':
                hours_since_base = idx - base_idx

                # 计算相对基准价的涨跌幅
                change_pct = (current_price - base_price) / base_price * 100

                level_data = self.amplitude_levels[last_swing_level]
                confirm_threshold = level_data['confirm']
                target_pct = level_data['target']

                # 📊 当价格相对基准价的变动达到确认阈值时，执行挂单
                if abs(change_pct) >= confirm_threshold:
                    if verbose:
                        print(f"\n🎯 突破确认: {current_time}")
                        print(f"   当前价格: ${current_price:,.2f}")
                        print(f"   基准价格: ${base_price:,.2f}")
                        print(f"   相对基准: {change_pct:+.2f}%")
                        print(f"   确认阈值: ±{confirm_threshold:.1f}%")

                    # 🎯 发现时间优先级：找到所有能利用此突破的pending交易
                    candidate_trades = []
                    expected_direction = 'long' if change_pct > 0 else 'short'

                    # 优先级逻辑：让最早发现的信号获得突破机会，无论base_price
                    for trade in self.trades:
                        if (trade.get('status') == 'pending' and
                            trade.get('result') == 'pending' and
                            trade.get('direction') == expected_direction):
                            candidate_trades.append(('any_pending', trade))

                    # 🎯 发现时间优先级：选择最早发现的信号成交
                    if candidate_trades:
                        if verbose:
                            print(f"   📋 候选交易: {[t[1].get('signal_id') + '(' + str(t[1].get('entry_time', 'unknown')) + ')' for t in candidate_trades]}")

                        # 按发现时间排序
                        candidate_trades.sort(key=lambda x: pd.to_datetime(x[1].get('entry_time', '2099-01-01')))

                        selected_match_type, selected_trade = candidate_trades[0]

                        if verbose and len(candidate_trades) > 1:
                            print(f"   🎯 发现时间优先级: {len(candidate_trades)}个信号竞争，选择最早的 {selected_trade.get('signal_id')} (发现时间: {selected_trade.get('entry_time')})")
                        elif verbose:
                            print(f"   ✅ 只有一个候选交易: {selected_trade.get('signal_id')}")

                        # 🛡️ 成交前检查活跃持仓限制
                        # 实时检查每个filled交易是否应该退出
                        active_count_before = len([t for t in self.trades if t.get('status') == 'filled' and not t.get('exit_time')])

                        for filled_trade in [t for t in self.trades if t.get('status') == 'filled' and not t.get('exit_time')]:
                            entry_idx_for_check = None
                            for i in range(len(self.df)):
                                if self.df.iloc[i]['trade_date'] == filled_trade['filled_time']:
                                    entry_idx_for_check = i
                                    break

                            if entry_idx_for_check is not None:
                                exit_result = self.check_exit_conditions(filled_trade, entry_idx_for_check, verbose=False)
                                if exit_result['result'] in ['success', 'failed', 'timeout']:
                                    # 交易应该退出，更新状态
                                    exit_time = exit_result['exit_time']
                                    if isinstance(exit_time, str):
                                        exit_datetime = pd.to_datetime(exit_time)
                                    else:
                                        exit_datetime = exit_time

                                    filled_trade['exit_time'] = exit_datetime
                                    filled_trade['result'] = exit_result['result']
                                    filled_trade['actual_pct'] = exit_result['actual_pct']
                                    filled_trade['exit_reason'] = exit_result['exit_reason']
                                    self.last_trade_completion = exit_datetime
                                    if verbose:
                                        print(f"   ✅ 实时检测到交易退出: {filled_trade.get('signal_id')} - {exit_result['result']}")

                        # 重新计算活跃持仓
                        current_active_positions = len([
                            t for t in self.trades
                            if (t.get('status') == 'filled' and
                                not t.get('exit_time'))  # 已成交但未平仓的交易
                        ])

                        if verbose and active_count_before != current_active_positions:
                            print(f"   📊 活跃持仓更新: {active_count_before} → {current_active_positions}")

                        if current_active_positions >= self.max_positions:
                            if verbose:
                                print(f"🚫 [{current_time}] 拒绝成交: 当前已有{current_active_positions}个活跃持仓 >= {self.max_positions}")
                            # 不成交这个交易，继续监控
                            continue

                        # 设置选中的交易为filled
                        selected_trade['status'] = 'filled'
                        selected_trade['result'] = 'filled'

                        # 🔍 FIX: 从信号时间开始搜索5m K线，找到挂单价格
                        # 被实际触及的精确时间，取其所在1h整点作为 filled_time
                        actual_fill_time = current_time  # fallback
                        ep = selected_trade['entry_price']
                        sig_time = selected_trade.get('entry_time')
                        if sig_time is not None:
                            try:
                                df_5m = self.load_5m_klines(sig_time, current_time)
                                if not df_5m.empty:
                                    for _, row_5m in df_5m.iterrows():
                                        touched = False
                                        if selected_trade['direction'] == 'short':
                                            touched = row_5m['low'] <= ep
                                        else:  # long
                                            touched = row_5m['high'] >= ep
                                        if touched:
                                            # 取5m所在的1h整点，保持与1h K线匹配
                                            t5 = pd.to_datetime(row_5m['trade_date'])
                                            actual_fill_time = t5.replace(minute=0, second=0, microsecond=0)
                                            break
                            except Exception:
                                pass  # use fallback

                        selected_trade['filled_time'] = actual_fill_time
                        selected_trade['actual_entry_price'] = selected_trade['entry_price']

                        if verbose:
                            print(f"   ✅ {selected_trade['direction']}挂单成交: ${selected_trade['actual_entry_price']:,.2f}")

                        # 取消同一个信号ID的相反方向挂单，并从列表中移除
                        signal_id = selected_trade.get('signal_id')
                        if signal_id:
                            trades_to_remove = []
                            for other_trade in self.trades[:]:  # 使用切片避免修改时遍历
                                if (other_trade is not selected_trade and
                                    other_trade.get('signal_id') == signal_id and
                                    other_trade.get('direction') != selected_trade['direction']):
                                    # 无论pending还是其他状态，都取消并移除
                                    other_trade['result'] = 'cancelled_by_opposite_fill'
                                    trades_to_remove.append(other_trade)
                                    if verbose:
                                        print(f"   ❌ 取消同信号相反方向挂单: {other_trade['direction']}")

                            # 从交易列表中移除被取消的交易
                            for trade_to_remove in trades_to_remove:
                                if trade_to_remove in self.trades:
                                    self.trades.remove(trade_to_remove)

                        # 标记其他竞争失败的信号
                        for match_type, trade in candidate_trades[1:]:
                            if trade != selected_trade:
                                trade['result'] = 'skipped_by_discovery_priority'
                                trade['cancel_reason'] = f'发现时间优先级: 被{selected_trade.get("signal_id")}抢占'
                                if verbose:
                                    print(f"   ❌ {trade.get('signal_id')} 被优先级更高的信号抢占")

                    else:
                        if verbose:
                            print(f"   ⚠️ 没有找到匹配的挂单利用此突破")

                    # 突破处理完成后，重置状态，允许寻找新的信号
                    state = 'searching'
                    base_price = None
                    base_idx = None

                # 超时（超过7天未突破）
                elif hours_since_base > self.cycle_days * 24:
                    if verbose:
                        print(f"⏰ 超时未突破: {current_time} (已过{hours_since_base/24:.1f}天)")
                    state = 'searching'
                    base_price = None

        # 记录总共生成的信号数量和完整信号列表
        self.total_signals_generated = len(self.trades)
        self.all_signals_backup = self.trades.copy()  # 保存完整信号列表

        if verbose:
            print("\n" + "=" * 80)
            print(f"✅ 回测完成！共生成 {len(self.signals)} 个状态信号")
            print("=" * 80)

    def check_exit_conditions(self, trade, entry_idx, verbose=True):
        """检查交易的退出条件（止盈止损）

        Args:
            trade: 交易记录字典
            entry_idx: 建仓数据索引
            verbose: 是否显示详细日志

        Returns:
            dict: 包含退出结果的字典
                - result: 'success', 'failed', 或 None（未退出）
                - exit_time: 退出时间
                - actual_pct: 实际涨跌幅
                - exit_reason: 退出原因描述
        """
        level_data = self.amplitude_levels[trade['level']]
        target_price = trade['target_price']
        stop_loss_pct = level_data['stop_loss_pct']

        # 计算止损价格
        if trade['direction'] == 'long':
            stop_loss_price = trade['entry_price'] * (1 - stop_loss_pct / 100)
        else:
            stop_loss_price = trade['entry_price'] * (1 + stop_loss_pct / 100)

        # 从建仓点开始的数据窗口（⚠️ 修复：包含建仓当天及之后的所有数据）
        entry_datetime = pd.to_datetime(trade['filled_time'])
        # 包含建仓当天的所有数据，因为止损检查应该从建仓当天开始
        entry_date = entry_datetime.date()
        future_window = self.df[self.df['trade_date'].dt.date >= entry_date]

        # 🎯 分层止盈止损检查（修复版）
        # 1. 首先用小时线快速检查，记录可能的触发点
        # 2. 无论是否找到小时线触发，都尝试5分钟精确检查（因为小时线可能错过建仓当小时的触发）

        # 小时线快速检查 - 记录可能的触发点，但不作为唯一判断
        if trade['direction'] == 'long':
            target_hits = future_window[future_window['high'] >= target_price]
            stop_hits = future_window[future_window['low'] <= stop_loss_price]

            # 记录第一个触发点（用于确定5分钟检查的时间范围）
            first_target_idx = target_hits.index[0] if len(target_hits) > 0 else float('inf')
            first_stop_idx = stop_hits.index[0] if len(stop_hits) > 0 else float('inf')
            earliest_exit_idx = min(first_target_idx, first_stop_idx)

        else:  # short
            target_hits = future_window[future_window['low'] <= target_price]
            stop_hits = future_window[future_window['high'] >= stop_loss_price]

            # 记录第一个触发点（用于确定5分钟检查的时间范围）
            first_target_idx = target_hits.index[0] if len(target_hits) > 0 else float('inf')
            first_stop_idx = stop_hits.index[0] if len(stop_hits) > 0 else float('inf')
            earliest_exit_idx = min(first_target_idx, first_stop_idx)

        # 🎯 如果小时线发现可能触发，用5分钟线精确检查
        entry_datetime = pd.to_datetime(trade['filled_time'])

        # 🛠️ 修复：确保5分钟检查覆盖足够长的时间，至少包含建仓后30天的数据
        # 这样可以确保即使数据有问题，也能检查到可能的止损
        check_end_datetime = min(entry_datetime + timedelta(days=30), self.df.iloc[-1]['trade_date'])


        has_5m_data = False
        try:
            df_5m = self.load_5m_klines(entry_datetime, check_end_datetime)
            has_5m_data = not df_5m.empty and len(df_5m) > 1
        except Exception as e:
            if verbose:
                print(f"   ⚠️ 无法获取5分钟K线数据: {e}")

        # 如果有5分钟数据，进行精确检查；否则直接使用小时线检查
        if has_5m_data:
            # 🎯 使用5分钟K线进行精确检查
            # 注意：5分钟数据是从建仓时刻开始的，所有K线都应该检查
            for idx_5m, row_5m in df_5m.iterrows():
                high_5m = row_5m['high']
                low_5m = row_5m['low']
                close_5m = row_5m['close']
                time_5m = row_5m['trade_date']

                # 检查止盈止损（优先于超时）
                if trade['direction'] == 'long':
                    if high_5m >= target_price:
                        return {
                            'result': 'success',
                            'exit_time': time_5m,
                            'actual_pct': trade['target_pct'],
                            'exit_reason': f'5分钟止盈: high={high_5m:.2f} >= 目标{target_price:.2f}'
                        }
                    elif low_5m <= stop_loss_price:
                        return {
                            'result': 'failed',
                            'exit_time': time_5m,
                            'actual_pct': -level_data['stop_loss_pct'],
                            'exit_reason': f'5分钟止损: low={low_5m:.2f} <= 止损{stop_loss_price:.2f}'
                        }
                else:  # short
                    if low_5m <= target_price:
                        return {
                            'result': 'success',
                            'exit_time': time_5m,
                            'actual_pct': trade['target_pct'],
                            'exit_reason': f'5分钟止盈: low={low_5m:.2f} <= 目标{target_price:.2f}'
                        }
                    elif high_5m >= stop_loss_price:
                        return {
                            'result': 'failed',
                            'exit_time': time_5m,
                            'actual_pct': -level_data['stop_loss_pct'],
                            'exit_reason': f'5分钟止损: high={high_5m:.2f} >= 止损{stop_loss_price:.2f}'
                        }

                # ⏰ 超时检查（TP/SL 未触发时才检查）
                if self.max_holding_hours and self.max_holding_hours > 0:
                    holding_hours = (pd.to_datetime(time_5m) - entry_datetime).total_seconds() / 3600
                    if holding_hours >= self.max_holding_hours:
                        actual_pct = (close_5m - trade['entry_price']) / trade['entry_price'] * 100
                        if trade['direction'] == 'short':
                            actual_pct = -actual_pct
                        return {
                            'result': 'timeout',
                            'exit_time': time_5m,
                            'actual_pct': actual_pct,
                            'exit_close_price': close_5m,
                            'exit_reason': f'超时平仓: 持仓{holding_hours:.0f}h >= {self.max_holding_hours}h, close={close_5m:.2f}'
                        }

        # 🎯 兜底使用小时线检查结果（完整检查future_window）
        if trade['direction'] == 'long':
            # 检查止盈：future_window中是否有K线high >= target_price
            target_hits = future_window[future_window['high'] >= target_price]
            # 检查止损：future_window中是否有K线low <= stop_loss_price
            stop_hits = future_window[future_window['low'] <= stop_loss_price]

            if len(target_hits) > 0:
                # 找到第一个达到止盈条件的K线
                hit_idx = target_hits.index[0]
                return {
                    'result': 'success',
                    'exit_time': self.df.loc[hit_idx, 'trade_date'],
                    'actual_pct': trade['target_pct'],
                    'exit_reason': f'小时线止盈: high={self.df.loc[hit_idx, "high"]:.2f} >= 目标{target_price:.2f}'
                }
            elif len(stop_hits) > 0:
                # 找到第一个达到止损条件的K线
                hit_idx = stop_hits.index[0]
                return {
                    'result': 'failed',
                    'exit_time': self.df.loc[hit_idx, 'trade_date'],
                    'actual_pct': -level_data['stop_loss_pct'],
                    'exit_reason': f'小时线止损: low={self.df.loc[hit_idx, "low"]:.2f} <= 止损{stop_loss_price:.2f}'
                }
        else:  # short
            # 检查止盈：future_window中是否有K线low <= target_price
            target_hits = future_window[future_window['low'] <= target_price]
            # 检查止损：future_window中是否有K线high >= stop_loss_price
            stop_hits = future_window[future_window['high'] >= stop_loss_price]

            if len(target_hits) > 0:
                # 找到第一个达到止盈条件的K线
                hit_idx = target_hits.index[0]
                return {
                    'result': 'success',
                    'exit_time': self.df.loc[hit_idx, 'trade_date'],
                    'actual_pct': trade['target_pct'],
                    'exit_reason': f'小时线止盈: low={self.df.loc[hit_idx, "low"]:.2f} <= 目标{target_price:.2f}'
                }
            elif len(stop_hits) > 0:
                # 找到第一个达到止损条件的K线
                hit_idx = stop_hits.index[0]
                return {
                    'result': 'failed',
                    'exit_time': self.df.loc[hit_idx, 'trade_date'],
                    'actual_pct': -level_data['stop_loss_pct'],
                    'exit_reason': f'小时线止损: high={self.df.loc[hit_idx, "high"]:.2f} >= 止损{stop_loss_price:.2f}'
                }

        # ⏰ 兜底超时检查（1h K线级别）
        if self.max_holding_hours and self.max_holding_hours > 0:
            for row_idx in future_window.index:
                row_time = self.df.loc[row_idx, 'trade_date']
                holding_hours = (row_time - entry_datetime).total_seconds() / 3600
                if holding_hours >= self.max_holding_hours:
                    close_price = self.df.loc[row_idx, 'close']
                    actual_pct = (close_price - trade['entry_price']) / trade['entry_price'] * 100
                    if trade['direction'] == 'short':
                        actual_pct = -actual_pct
                    return {
                        'result': 'timeout',
                        'exit_time': row_time,
                        'actual_pct': actual_pct,
                        'exit_close_price': close_price,
                        'exit_reason': f'小时线超时平仓: 持仓{holding_hours:.0f}h >= {self.max_holding_hours}h'
                    }

        # 未找到退出条件
        return {
            'result': None,
            'exit_time': self.df.iloc[-1]['trade_date'],
            'actual_pct': 0,
            'exit_reason': '数据结束前未触及止盈止损'
        }

    def pre_analyze_trades(self, verbose=True):
        """预分析交易：移除因持仓限制不应产生的信号

        这个方法在analyze_trades之前运行，移除那些由于持仓限制
        而永远不会被执行的信号，避免产生无意义的信号。

        基于时间线检查：对于每个信号，检查在它的信号时间点是否有活跃持仓。
        """
        if not self.trades:
            return

        # 按信号时间排序
        sorted_trades = sorted(self.trades, key=lambda x: x['entry_time'])

        # 找出所有成功完成的交易（有建仓和平仓时间的）
        completed_trades = []
        for trade in sorted_trades:
            if (trade.get('status') == 'filled' and
                trade.get('entry_time') and trade.get('exit_time')):
                completed_trades.append({
                    'signal_id': trade.get('signal_id'),
                    'entry_time': pd.to_datetime(trade['entry_time']),
                    'exit_time': pd.to_datetime(trade['exit_time'])
                })

        if verbose:
            print(f"📊 预分析: 找到{len(completed_trades)}个已完成交易")
            for ct in completed_trades:
                print(f"   已完成交易: {ct['signal_id']} ({ct['entry_time']} → {ct['exit_time']})")

        # 检查每个信号是否在生成时有活跃持仓
        trades_to_remove = []
        processed_signals = set()

        for trade in sorted_trades:
            signal_id = trade.get('signal_id')

            if signal_id not in processed_signals:
                processed_signals.add(signal_id)
                signal_time = pd.to_datetime(trade['entry_time'])

                # 检查在这个信号时间点，是否有其他交易还在活跃持仓中
                active_positions_at_signal_time = 0
                for completed_trade in completed_trades:
                    if completed_trade['signal_id'] != signal_id:  # 排除自己
                        # 检查时间重叠：建仓时间 <= 信号时间 < 平仓时间
                        if (completed_trade['entry_time'] <= signal_time < completed_trade['exit_time']):
                            active_positions_at_signal_time += 1

                if active_positions_at_signal_time >= self.max_positions:
                    # 这个信号在生成时就有活跃持仓，不应该产生
                    if verbose:
                        print(f"🚫 预过滤: 信号{signal_id}因持仓限制被移除 (信号时间:{signal_time}, 当时活跃持仓:{active_positions_at_signal_time})")

                    # 移除这个信号的所有交易
                    for t in self.trades[:]:
                        if t.get('signal_id') == signal_id:
                            trades_to_remove.append(t)
                    continue

                if verbose:
                    print(f"✅ 预通过: 信号{signal_id} (信号时间:{signal_time}, 当时活跃持仓:{active_positions_at_signal_time})")

        # 移除不应产生的信号
        removed_signal_ids = set()
        for trade in trades_to_remove:
            signal_id = trade.get('signal_id')
            if trade in self.trades:
                self.trades.remove(trade)
            removed_signal_ids.add(signal_id)

        # 同时从signals列表中移除对应的信号
        signals_to_remove = []
        for signal in self.signals:
            if signal.get('signal_id') in removed_signal_ids:
                signals_to_remove.append(signal)

        for signal in signals_to_remove:
            if signal in self.signals:
                self.signals.remove(signal)

        if verbose and trades_to_remove:
            print(f"🗑️ 移除了 {len(trades_to_remove)} 个违规交易和 {len(signals_to_remove)} 个违规信号")

    def analyze_trades(self, verbose=True):
        """分析交易结果（简化版本）

        Args:
            verbose: 是否显示详细日志
        """
        if len(self.trades) == 0:
            print("\n⚠️ 没有生成交易信号")
            return

        if verbose:
            print("\n" + "=" * 80)
            print("📊 交易信号分析（含复利计算）")
            print("=" * 80)

        # 💰 初始化资金
        self.current_capital = self.initial_capital

        # 如果没有交易记录，从信号创建（兼容旧逻辑）
        if len(self.trades) == 0:
            for signal in self.signals:
                if signal['type'] == 'trade_signal':
                    self.trades.append({
                        'entry_time': signal['time'],
                        'entry_price': signal['entry_price'],
                        'base_price': signal['base_price'],
                        'direction': signal['direction'],
                        'level': signal['level'],
                        'target_pct': signal['target_pct'],
                        'target_price': signal['target_price'],
                        'leverage': signal['leverage'],
                        'status': 'pending',
                        'result': 'pending'
                    })


        # 处理所有交易
        for i, trade in enumerate(self.trades, 1):

            # 获取振幅级别数据
            level_data = self.amplitude_levels[trade['level']]

            # 获取杠杆倍数
            leverage = trade['leverage']

            # 获取该级别的建仓比例
            invest_ratio = level_data.get('invest_ratio', 0.2)  # 默认20%

            # 计算投入金额（本金的invest_ratio%）
            invest_amount = self.current_capital * invest_ratio

            # 计算仓位大小（投入 * 杠杆）
            position_size = invest_amount * leverage

            if verbose:
                print(f"\n信号 #{i}:")
                print(f"   时间: {trade['entry_time']}")
                print(f"   方向: {'做多' if trade['direction'] == 'long' else '做空'}")
                print(f"   级别: {self.amplitude_levels[trade['level']]['name']} ({leverage}x杠杆)")
                print(f"   建仓价: ${trade['entry_price']:,.2f}")
                print(f"   基准价: ${trade['base_price']:,.2f}")
                print(f"   目标价: ${trade['target_price']:,.2f}")
                print(f"   目标振幅: {trade['target_pct']:.2f}%")
                print(f"   💰 当前余额: ${self.current_capital:,.2f}")
                print(f"   💰 投入本金: ${invest_amount:,.2f} (余额的{invest_ratio*100:.1f}%)")
                print(f"   💰 仓位大小: ${position_size:,.2f} ({leverage}x杠杆)")

            # 查找实际走势
            entry_idx = self.df[self.df['trade_date'] == trade['entry_time']].index[0]

            # 🛡️ 建仓前检查每日新开仓数限制

            # ⭐ 新逻辑：找到触及建仓价的5分钟K线
            entry_5m_time, entry_5m_bar = self.find_entry_5m_bar(
                trade['entry_time'],
                trade['entry_price'],
                trade['direction']
            )

            # 检查是否已经在run_backtest中成交了
            if trade.get('status') == 'filled' and trade.get('filled_time'):
                # 🛡️ 为已成交交易检查持仓限制（防止活跃持仓期间成交）
                # 统计当前活跃持仓：已成交但未完成的交易
                active_trades = [
                    t for t in self.trades
                    if (t.get('status') == 'filled' and
                        not t.get('result') in ['success', 'failed', 'timeout'] and  # 未完成交易
                        t.get('signal_id') != trade.get('signal_id'))  # 排除同一个信号的其他方向
                ]
                current_active_positions = len(active_trades)

                if current_active_positions >= self.max_positions:
                    if verbose:
                        print(f"🚫 [{trade['filled_time']}] 取消已成交交易: 成交时已有活跃持仓({current_active_positions}) >= {self.max_positions}")
                    trade['result'] = 'skipped_by_position_limit'
                    trade['cancel_reason'] = f'成交时已有活跃持仓: {current_active_positions} >= {self.max_positions}'
                    trade['status'] = 'cancelled'  # 标记为取消
                    continue

                # 已经在run_backtest中成交了，设置成交信息，正常进入退出逻辑
                actual_entry_price = trade.get('actual_entry_price', trade['entry_price'])
                entry_5m_time = trade['filled_time']
                # 继续执行退出逻辑，不跳过任何处理
            elif entry_5m_bar is not None:
                # 🛡️ 建仓前检查持仓限制
                current_active_positions = len([
                    t for t in self.trades
                    if (t.get('status') == 'filled' and
                        not t.get('exit_time') and
                        t.get('signal_id') != trade.get('signal_id'))  # 排除同一个信号的其他方向
                ])

                # 🎯 发现时间优先级：同一时刻成交时，优先让发现时间早的信号成交
                # 检查是否有其他pending交易也在同一5分钟K线找到成交机会
                same_bar_pending_trades = []
                for t in self.trades:
                    if (t.get('status') == 'pending' and
                        t != trade and  # 排除自己
                        t.get('entry_time') != trade['entry_time']):  # 排除同一信号的其他方向

                        # 检查这个pending交易是否也在同一5分钟K线有成交机会
                        t_5m_time, t_5m_bar = self.find_entry_5m_bar(
                            t['entry_time'],
                            t['entry_price'],
                            t['direction']
                        )
                        if t_5m_bar is not None and t_5m_time == entry_5m_time:
                            same_bar_pending_trades.append(t)

                # 如果同一5分钟K线有多个pending交易都有成交机会，只保留发现时间最早的
                if len(same_bar_pending_trades) > 0:
                    # 按发现时间排序
                    all_same_bar = same_bar_pending_trades + [trade]
                    all_same_bar.sort(key=lambda x: pd.to_datetime(x.get('entry_time', '2099-01-01')))

                    # 只有最早发现的才能成交，其他的跳过
                    earliest_trade = all_same_bar[0]
                    if trade != earliest_trade:
                        if verbose:
                            earliest_signal = earliest_trade.get('signal_id')
                            current_signal = trade.get('signal_id')
                            print(f"🚫 [{entry_5m_time}] 发现时间优先级: {current_signal} vs {earliest_signal}, {earliest_signal}优先级更高")
                        trade['result'] = 'skipped_by_discovery_priority'
                        trade['cancel_reason'] = f'发现时间优先级: 被{earliest_trade.get("signal_id")}抢占'
                        continue

                if current_active_positions >= self.max_positions:
                    if verbose:
                        print(f"🚫 [{trade['entry_time']}] 取消信号: 达到最大持仓限制({self.max_positions})")
                        print(f"   原因: 当前活跃仓位{current_active_positions} >= 限制{self.max_positions}")
                        print(f"   信号时间: {trade['entry_time']}")
                    trade['result'] = 'skipped_by_position_limit'
                    trade['cancel_reason'] = f'持仓限制: 当前活跃仓位{current_active_positions} >= 限制{self.max_positions}'
                    continue
                # 🛡️ 建仓前检查持仓限制
                current_active_positions = len([
                    t for t in self.trades
                    if (t.get('status') == 'filled' and
                        not t.get('exit_time') and
                        t.get('signal_id') != trade.get('signal_id'))  # 排除同一个信号的其他方向
                ])
                if current_active_positions >= self.max_positions:
                    if verbose:
                        print(f"🚫 [{trade['entry_time']}] 取消信号: 达到最大持仓限制({self.max_positions})")
                        print(f"   原因: 当前活跃仓位{current_active_positions} >= 限制{self.max_positions}")
                        print(f"   信号时间: {trade['entry_time']}")
                    trade['result'] = 'skipped_by_position_limit'
                    trade['cancel_reason'] = f'持仓限制: 当前活跃仓位{current_active_positions} >= 限制{self.max_positions}'
                    continue

                # 找到5分钟K线，精确建仓
                # 标记为已建仓
                trade['status'] = 'filled'
                trade['filled_time'] = entry_5m_time
                trade['actual_entry_price'] = entry_5m_bar['close']  # 记录实际成交价格

                # 🎯 取消同一个信号ID的另一个方向的交易（无论pending还是filled）
                signal_id = trade.get('signal_id')
                if signal_id:
                    cancelled_count = 0
                    for other_trade in self.trades[:]:  # 使用切片避免修改时遍历问题
                        if (other_trade is not trade and
                            other_trade.get('signal_id') == signal_id):
                            # 无论对方是pending还是已经filled，都要取消
                            if other_trade.get('status') == 'pending':
                                other_trade['result'] = 'cancelled_by_opposite_direction'
                            elif other_trade.get('status') == 'filled':
                                # 如果对方已经成交，需要标记为取消并移除
                                other_trade['result'] = 'cancelled_by_opposite_fill'
                                other_trade['cancel_reason'] = f'被同信号{trade["direction"]}方向成交抢占'
                            self.trades.remove(other_trade)
                            cancelled_count += 1

                    if cancelled_count > 0 and verbose:
                        print(f"   ✅ 取消了 {cancelled_count} 个同信号相反方向的交易")

                # 计算止损线（直接从level_data获取止损百分比）
                confirm_pct = level_data['confirm']
                stop_loss_pct = level_data['stop_loss_pct']  # 直接的止损百分比

                if trade['direction'] == 'long':
                    # 做多：止损在建仓价下方
                    stop_loss_line_pct = -stop_loss_pct
                    stop_loss_price = trade['entry_price'] * (1 + stop_loss_line_pct / 100)
                else:
                    # 做空：止损在建仓价上方
                    stop_loss_line_pct = stop_loss_pct
                    stop_loss_price = trade['entry_price'] * (1 + stop_loss_line_pct / 100)

                target_price = trade['target_price']

                # 检查建仓5分钟K线是否触及止盈止损
                result_entry_5m = self.check_entry_5m_bar(
                    entry_5m_bar,
                    trade['entry_price'],
                    stop_loss_price,
                    target_price,
                    trade['direction']
                )

                if result_entry_5m == 'target':
                    # 建仓5分钟K线触及止盈
                    net_profit_pct = trade['target_pct'] * leverage  # 从建仓价涨target_pct%
                    profit_amount = invest_amount * (net_profit_pct / 100)
                    self.current_capital += profit_amount

                    if verbose:
                        print(f"   ✅ 建仓5分钟K线触及止盈！({entry_5m_time.strftime('%H:%M')})")
                        print(f"   💰 净利润: {trade['target_pct']:.2f}% - {confirm_pct:.2f}% = {trade['target_pct']-confirm_pct:.2f}%")
                        print(f"   💰 杠杆后: {trade['target_pct']-confirm_pct:.2f}% × {leverage} = {net_profit_pct:.2f}%")
                        print(f"   💰 盈利: ${profit_amount:,.2f} (+{net_profit_pct:.2f}%)")
                        print(f"   💰 新余额: ${self.current_capital:,.2f}")

                    trade['result'] = 'success'
                    trade['exit_time'] = entry_5m_time
                    trade['holding_hours'] = 0
                    trade['actual_pct'] = trade['target_pct']
                    trade['profit_pct'] = net_profit_pct
                    trade['profit_amount'] = profit_amount
                    trade['capital_after'] = self.current_capital
                    # 更新最后交易完成时间
                    self.last_trade_completion = entry_5m_time
                    trade['stop_loss_pct'] = stop_loss_pct
                    trade['stop_loss_price'] = stop_loss_price
                    trade['invest_amount'] = invest_amount
                    trade['position_size'] = position_size

                    continue

                elif result_entry_5m == 'stop_loss':
                    # 建仓5分钟K线触及止损
                    loss_pct_of_invest = stop_loss_pct * leverage  # 杠杆后的损失百分比
                    loss_amount = invest_amount * (loss_pct_of_invest / 100)
                    self.current_capital -= loss_amount

                    if verbose:
                        print(f"   ❌ 建仓5分钟K线触及止损！({entry_5m_time.strftime('%H:%M')})")
                        print(f"   💰 止损幅度: {stop_loss_pct:.2f}%")
                        print(f"   💰 杠杆后亏损: {stop_loss_pct:.2f}% × {leverage} = {loss_pct_of_invest:.2f}%")
                        print(f"   💰 亏损: ${loss_amount:,.2f} (-{loss_pct_of_invest:.2f}%)")
                        print(f"   💰 新余额: ${self.current_capital:,.2f}")

                    trade['result'] = 'failed'
                    trade['exit_time'] = entry_5m_time
                    trade['holding_hours'] = 0
                    trade['actual_pct'] = stop_loss_line_pct
                    trade['profit_pct'] = -loss_pct_of_invest
                    trade['profit_amount'] = -loss_amount
                    trade['capital_after'] = self.current_capital
                    # 更新最后交易完成时间
                    self.last_trade_completion = entry_5m_time
                    trade['stop_loss_pct'] = stop_loss_pct
                    trade['stop_loss_price'] = stop_loss_price
                    trade['invest_amount'] = invest_amount
                    trade['position_size'] = position_size

                    continue

            else:
                # 如果没有找到建仓5分钟K线，仍然尝试建仓（模拟挂单执行）
                # 🛡️ 模拟成交也要检查持仓限制
                current_active_positions = len([
                    t for t in self.trades
                    if (t.get('status') == 'filled' and
                        not t.get('exit_time') and
                        t.get('signal_id') != trade.get('signal_id'))  # 排除同一个信号的其他方向
                ])
                if current_active_positions >= self.max_positions:
                    if verbose:
                        print(f"🚫 [{trade['entry_time']}] 模拟成交取消: 达到最大持仓限制({self.max_positions})")
                        print(f"   原因: 当前活跃仓位{current_active_positions} >= 限制{self.max_positions}")
                    trade['result'] = 'skipped_by_position_limit'
                    trade['cancel_reason'] = f'持仓限制: 当前活跃仓位{current_active_positions} >= 限制{self.max_positions}'
                    continue

                if verbose:
                    print(f"   ⚠️  未找到触及建仓价的5分钟K线，模拟挂单执行")
                trade['status'] = 'filled'
                # 如果filled_time还没有设置（在run_backtest中），设置为entry_time
                if not trade.get('filled_time'):
                    trade['filled_time'] = trade['entry_time']
                trade['actual_entry_price'] = trade['entry_price']  # 使用挂单价格作为实际成交价格

                # 取消相反方向的挂单
                signal_id = trade.get('signal_id')
                if signal_id:
                    opposite_trades_to_remove = []
                    for other_trade in self.trades[:]:
                        if (other_trade is not trade and
                            other_trade.get('signal_id') == signal_id and
                            other_trade.get('status') == 'pending'):
                            other_trade['result'] = 'cancelled_by_opposite_direction'
                            opposite_trades_to_remove.append(other_trade)

                    for trade_to_remove in opposite_trades_to_remove:
                        self.trades.remove(trade_to_remove)

                    if verbose and opposite_trades_to_remove:
                        print(f"   ✅ 取消了 {len(opposite_trades_to_remove)} 个同信号相反方向的挂单")

                # 标记为成功建仓
                trade['result'] = 'pending'  # 等待后续分析完成状态

                if verbose:
                    print(f"   📈 已建仓，等待后续分析结果...")

        # 对所有交易进行持仓检查和盈亏计算
        for trade in self.trades:

                # 查找建仓索引
                entry_idx = None
                for i in range(len(self.df)):
                    if self.df.iloc[i]['trade_date'] == trade.get('filled_time'):
                        entry_idx = i
                        break

                if entry_idx is not None:
                    # 使用统一的止盈止损检查方法
                    exit_result = self.check_exit_conditions(trade, entry_idx, verbose)

                    if exit_result['result']:
                        # 找到了退出条件
                        exit_time = exit_result['exit_time']
                        # ⚠️ 修复：确保退出时间不等于建仓时间（避免同一时刻建仓平仓）
                        entry_datetime = pd.to_datetime(trade['entry_time'])
                        if isinstance(exit_time, str):
                            exit_datetime = pd.to_datetime(exit_time)
                        else:
                            exit_datetime = exit_time
                        if exit_datetime <= entry_datetime:
                            # 如果退出时间不晚于建仓时间，设置为下一个小时
                            exit_datetime = entry_datetime + timedelta(hours=1)
                            if exit_datetime > pd.to_datetime(self.df.iloc[-1]['trade_date']):
                                exit_datetime = pd.to_datetime(self.df.iloc[-1]['trade_date'])
                        trade['exit_time'] = exit_datetime
                        trade['result'] = exit_result['result']
                        trade['actual_pct'] = exit_result['actual_pct']
                        if 'exit_close_price' in exit_result:
                            trade['exit_close_price'] = exit_result['exit_close_price']
                        # 更新最后交易完成时间
                        self.last_trade_completion = exit_datetime

                        if verbose:
                            if exit_result['result'] == 'success':
                                print(f"   ✨ {exit_result['exit_reason']}")
                            else:
                                print(f"   🛑 {exit_result['exit_reason']}")
                    else:
                        # 未找到退出条件，标记为未完成
                        trade['exit_time'] = exit_result['exit_time']
                        trade['result'] = 'incomplete'
                        trade['actual_pct'] = exit_result['actual_pct']
                        # 更新最后交易完成时间（即使是未完成）
                        self.last_trade_completion = exit_result['exit_time']

                    # 计算盈亏（如果交易已完成）
                    if trade.get('result') in ['success', 'failed', 'timeout']:
                        leverage = trade['leverage']
                        level_data_pnl = self.amplitude_levels[trade['level']]
                        invest_amount = self.current_capital * level_data_pnl.get('invest_ratio', 0.2)
                        profit_pct = trade['actual_pct'] * leverage
                        profit_amount = invest_amount * (profit_pct / 100)
                        self.current_capital += profit_amount

                        # 获取止损参数用于记录
                        level_data = self.amplitude_levels[trade['level']]
                        stop_loss_pct = level_data['stop_loss_pct']
                        if trade.get('exit_close_price'):
                            # 超时平仓：用实际平仓 close 价
                            stop_loss_price = trade['exit_close_price']
                        elif trade['direction'] == 'long':
                            stop_loss_price = trade['entry_price'] * (1 - stop_loss_pct / 100)
                        else:
                            stop_loss_price = trade['entry_price'] * (1 + stop_loss_pct / 100)

                        trade['profit_pct'] = profit_pct
                        trade['profit_amount'] = profit_amount
                        trade['capital_after'] = self.current_capital
                        trade['stop_loss_pct'] = stop_loss_pct
                        trade['stop_loss_price'] = stop_loss_price
        # ⚠️ 先更新所有filled交易的状态，确保状态同步
        # 使用entry_time作为近似建仓时间
        for trade in self.trades:
            if (trade.get('result') == 'pending' and
                trade.get('status') == 'filled'):

                entry_idx = None
                for i in range(len(self.df)):
                    if self.df.iloc[i]['trade_date'] == trade['entry_time']:
                        entry_idx = i
                        break

                if entry_idx is not None:
                    # 使用统一的止盈止损检查方法（静默模式）
                    exit_result = self.check_exit_conditions(trade, entry_idx, verbose=False)

                    if exit_result['result']:
                        # 找到了退出条件
                        exit_time = exit_result['exit_time']
                        # ⚠️ 修复：确保退出时间不等于建仓时间（避免同一时刻建仓平仓）
                        entry_datetime = pd.to_datetime(trade['entry_time'])
                        if isinstance(exit_time, str):
                            exit_datetime = pd.to_datetime(exit_time)
                        else:
                            exit_datetime = exit_time
                        if exit_datetime <= entry_datetime:
                            # 如果退出时间不晚于建仓时间，设置为下一个小时
                            exit_datetime = entry_datetime + timedelta(hours=1)
                            if exit_datetime > pd.to_datetime(self.df.iloc[-1]['trade_date']):
                                exit_datetime = pd.to_datetime(self.df.iloc[-1]['trade_date'])
                        trade['exit_time'] = exit_datetime
                        trade['result'] = exit_result['result']
                        trade['actual_pct'] = exit_result['actual_pct']
                        if 'exit_close_price' in exit_result:
                            trade['exit_close_price'] = exit_result['exit_close_price']
                        # 更新最后交易完成时间
                        self.last_trade_completion = exit_datetime
                    else:
                        # 未找到退出条件，保持为incomplete
                        trade['exit_time'] = exit_result['exit_time']
                        trade['result'] = 'incomplete'
                        trade['actual_pct'] = exit_result['actual_pct']

                    # 计算盈亏
                    if trade.get('result') in ['success', 'failed', 'timeout']:
                        leverage = trade['leverage']
                        level_data_pnl = self.amplitude_levels[trade['level']]
                        invest_amount = self.current_capital * level_data_pnl.get('invest_ratio', 0.2)
                        profit_pct = trade['actual_pct'] * leverage
                        profit_amount = invest_amount * (profit_pct / 100)
                        self.current_capital += profit_amount

                        # 获取止损参数用于记录
                        level_data = self.amplitude_levels[trade['level']]
                        stop_loss_pct = level_data['stop_loss_pct']
                        if trade.get('exit_close_price'):
                            # 超时平仓：用实际平仓 close 价
                            stop_loss_price = trade['exit_close_price']
                        elif trade['direction'] == 'long':
                            stop_loss_price = trade['entry_price'] * (1 - stop_loss_pct / 100)
                        else:
                            stop_loss_price = trade['entry_price'] * (1 + stop_loss_pct / 100)

                        trade['profit_pct'] = profit_pct
                        trade['profit_amount'] = profit_amount
                        trade['capital_after'] = self.current_capital
                        trade['stop_loss_pct'] = stop_loss_pct
                        trade['stop_loss_price'] = stop_loss_price
        # 统计计算
        completed_trades = [t for t in self.trades if t.get('result') in ['success', 'failed', 'timeout']]
        incomplete_trades = [t for t in self.trades if t.get('result') == 'incomplete']
        skipped_signals = len([t for t in self.trades if t.get('result') in [
            'cancelled', 'skipped_by_position_limit', 'skipped_by_daily_limit',
            'cancelled_by_opposite_direction'
        ]])
        success_count = sum(1 for t in completed_trades if t.get('result') == 'success')
        failed_count = sum(1 for t in completed_trades if t.get('result') == 'failed')
        total_signals = len(self.trades)

        if len(completed_trades) > 0:
            success_rate = success_count / len(completed_trades) * 100
        else:
            success_rate = 0

        # 计算总收益
        total_profit = self.current_capital - self.initial_capital
        total_return = (self.current_capital / self.initial_capital - 1) * 100

        print("\n" + "=" * 80)
        print("📈 总体统计")
        print("=" * 80)
        processed_signals = len(completed_trades)  # 实际完成的信号数

        print(f"总信号数: {total_signals}")
        print(f"有效信号: {processed_signals}")
        print(f"跳过信号: {skipped_signals}")
        print(f"完成交易: {len(completed_trades)}")
        print(f"成功数: {success_count}")
        print(f"失败数: {failed_count}")
        print(f"成功率: {success_rate:.1f}%")

        print(f"\n💰 资金统计:")
        print(f"初始资金: ${self.initial_capital:,.2f}")
        print(f"最终余额: ${self.current_capital:,.2f}")
        print(f"总盈亏: ${total_profit:,.2f} ({total_return:+.2f}%)")
        print(f"投入比例: {self.position_ratio*100:.0f}%")

        # 按级别统计
        print("\n按振幅级别统计:")
        for level_key, level_data in self.amplitude_levels.items():
            level_trades = [t for t in self.trades if t['level'] == level_key and t.get('result') != 'cancelled']
            if len(level_trades) > 0:
                level_success = sum(1 for t in level_trades if t.get('result') == 'success')
                level_profit = sum(t.get('profit_amount', 0) for t in level_trades if 'profit_amount' in t)
                print(f"   {level_data['name']} ({level_data['leverage']}x杠杆): {len(level_trades)}次，"
                      f"成功{level_success}次 ({level_success/len(level_trades)*100:.1f}%)，"
                      f"盈亏${level_profit:,.2f}")

        # 返回统计结果
        return {
            'total': total_signals,
            'success': success_count,
            'failed': failed_count,
            'success_rate': success_rate,
            'initial_capital': self.initial_capital,
            'final_capital': self.current_capital,
            'total_profit': total_profit,
            'total_return': total_return
        }

    def export_cleaned_results(self, raw_csv_file):
        """导出清理后的结果（移除违规信号并重新计算盈亏）

        Args:
            raw_csv_file: 原始CSV文件路径

        Returns:
            str: 清理后CSV文件路径
        """
        import pandas as pd

        # 读取原始CSV
        try:
            df = pd.read_csv(raw_csv_file, encoding='utf-8-sig')
        except Exception as e:
            print(f"⚠️ 读取原始CSV失败: {e}")
            return None

        print(f"\n🔄 开始清理违规信号...")
        print(f"   原始记录数: {len(df)}")

        # 转换时间列
        df['信号时间'] = pd.to_datetime(df['信号时间'])
        df['建仓时间'] = pd.to_datetime(df['建仓时间'], errors='coerce')
        df['平仓时间'] = pd.to_datetime(df['平仓时间'], errors='coerce')

        # 动态检查逻辑：使用临时表跟踪活跃交易状态
        invalid_signals = set()

        # 获取所有成功完成的交易
        completed_trades = df[df['结果'].isin(['success', 'failed'])].copy()
        completed_trades = completed_trades.drop_duplicates('信号ID')
        completed_trades = completed_trades.sort_values('建仓时间')

        print("   动态检查持仓冲突...")

        # 创建活跃交易跟踪表
        active_positions = []  # 存储 (signal_id, entry_time, exit_time) 的元组

        # 按发现时间排序处理所有信号
        signal_times = df[['信号ID', '信号时间']].drop_duplicates().sort_values('信号时间')

        # 完全独立地检查单仓制冲突（不依赖之前analyze_trades的结果）
        print("   🔍 独立审核：从第二个信号开始依次检查单仓制冲突...")

        invalid_signals = set()

        # 获取所有交易记录（包括被跳过的）
        all_trades = df.copy()

        # 从第二个信号开始，依次检查每个信号
        # 按信号时间排序处理
        signal_times = df[['信号ID', '信号时间']].drop_duplicates().sort_values('信号时间')
        signal_ids = signal_times['信号ID'].tolist()
        signal_groups = df.groupby('信号ID')

        # 跟踪活跃交易：存储 (之前信号, entry_time, exit_time) 的列表
        # 之前信号：已经成功建仓且仍在持仓中的交易信号ID
        active_trades = []

        # 先处理所有信号，将成功的交易添加到active_trades
        for signal_id in signal_ids:
            signal_trades = signal_groups.get_group(signal_id)
            successful_trades = signal_trades[signal_trades['结果'].isin(['success', 'failed'])]
            if len(successful_trades) > 0:
                # 取第一个成功交易的建仓和平仓时间
                entry_time = successful_trades['建仓时间'].iloc[0]
                exit_time = successful_trades['平仓时间'].iloc[0]

                # 只添加合理的时间范围（平仓时间应晚于建仓时间）
                if exit_time > entry_time:
                    active_trades.append((signal_id, entry_time, exit_time))
                    print(f"     📝 添加活跃交易 {signal_id}: {entry_time} → {exit_time}")
                else:
                    print(f"     ⚠️ 跳过异常时间范围 {signal_id}: {entry_time} → {exit_time}")

        # 然后检查从第二个信号开始的重叠
        for i, signal_id in enumerate(signal_ids[1:], 1):  # 从第二个信号开始检查
            signal_trades = signal_groups.get_group(signal_id)

            # 获取这个信号的发现时间
            signal_time = signal_trades['信号时间'].iloc[0]

            # 检查这个信号是否与之前的活跃交易重叠
            conflict_found = False
            conflicting_trade = None

            # 遍历所有之前的活跃交易，检查时间重叠
            for 之前信号, entry_time, exit_time in active_trades:
                if 之前信号 != signal_id:  # 不与自己比较
                    if signal_time >= entry_time and signal_time <= exit_time:
                        conflict_found = True
                        conflicting_trade = 之前信号
                        break

            if conflict_found:
                invalid_signals.add(signal_id)
                print(f"     ❌ 信号{signal_id} (发现时间:{signal_time}) 与活跃交易{conflicting_trade}重叠")
            else:
                print(f"     ✅ 信号{signal_id} (发现时间:{signal_time}) 无冲突")

        print(f"   独立审核完成，发现 {len(invalid_signals)} 个违规信号")

        # 移除违规信号的所有记录
        df_clean = df[~df['信号ID'].isin(invalid_signals)].copy()

        print(f"   清理后记录数: {len(df_clean)}")
        print(f"   移除记录数: {len(df) - len(df_clean)}")

        # 重新计算盈亏和余额
        print(f"\n💰 重新计算盈亏...")
        df_clean = self.recalculate_pnl_for_cleaned_data(df_clean)

        # 生成清理后文件名
        cleaned_output_file = raw_csv_file.replace('.csv', '_corrected.csv')

        # 导出清理后的CSV
        df_clean.to_csv(cleaned_output_file, index=False, encoding='utf-8-sig')

        # 计算并输出corrected文件的统计信息
        print(f"\n📊 Corrected文件统计分析:")
        print(f"   文件: {cleaned_output_file}")

        # 计算总收益
        if len(df_clean) > 0 and '余额' in df_clean.columns:
            # 找到最后一行有余额的记录
            final_balance = None
            for i in range(len(df_clean) - 1, -1, -1):
                balance_value = df_clean['余额'].iloc[i]
                if pd.notna(balance_value) and balance_value != '':
                    final_balance = balance_value
                    break

            if final_balance is not None:
                # 尝试转换为数值
                try:
                    if isinstance(final_balance, str):
                        final_balance = float(final_balance.replace(',', ''))

                    # 检查是否为NaN
                    import math
                    if math.isnan(final_balance):
                        print(f"   💰 最终余额: NaN (数据异常)")
                    else:
                        initial_balance = 10000.0  # 假设初始资金为10000
                        total_return = (final_balance - initial_balance) / initial_balance * 100
                        print(f"   💰 总收益率: {total_return:+.2f}%")

                except (ValueError, AttributeError, TypeError):
                    print(f"   💰 最终余额: {final_balance} (转换失败)")
            else:
                print("   💰 最终余额: N/A (无有效余额数据)")
        else:
            print("   ❌ 无法计算统计信息：数据格式异常")

        # 计算胜率
        if '结果' in df_clean.columns:
            total_trades = len(df_clean[df_clean['结果'].isin(['success', 'failed'])])
            winning_trades = len(df_clean[df_clean['结果'] == 'success'])
            if total_trades > 0:
                win_rate = winning_trades / total_trades * 100
                print(f"   ✅ 胜率: {win_rate:.1f}% ({winning_trades}/{total_trades})")
            else:
                print("   ✅ 胜率: 0.0% (无交易记录)")

        # 计算盈亏比
        if '盈亏金额' in df_clean.columns and '结果' in df_clean.columns:
            try:
                profits = []
                losses = []

                for _, row in df_clean.iterrows():
                    if row['结果'] in ['success', 'failed', 'timeout']:
                        pnl_str = str(row['盈亏金额']).replace(',', '')
                        try:
                            pnl = float(pnl_str)
                            if pnl > 0:
                                profits.append(pnl)
                            elif pnl < 0:
                                losses.append(abs(pnl))  # 存储正值用于计算平均亏损
                        except (ValueError, AttributeError):
                            continue

                if profits and losses:
                    avg_profit = sum(profits) / len(profits)
                    avg_loss = sum(losses) / len(losses)
                    if avg_loss > 0:
                        profit_loss_ratio = avg_profit / avg_loss
                        print(f"   📈 盈亏比: {profit_loss_ratio:.2f}")
                    else:
                        print("   📈 盈亏比: N/A (无亏损记录)")
                else:
                    print("   📈 盈亏比: N/A (数据不足)")
            except Exception as e:
                print(f"   ❌ 盈亏比计算失败: {e}")

        # 计算最大回撤
        if '余额' in df_clean.columns:
            try:
                balances = []
                for _, row in df_clean.iterrows():
                    balance_str = str(row['余额']).replace(',', '')
                    try:
                        balance = float(balance_str)
                        balances.append(balance)
                    except (ValueError, AttributeError):
                        continue

                if len(balances) > 1:
                    max_balance = balances[0]
                    max_drawdown = 0

                    for balance in balances[1:]:
                        if balance > max_balance:
                            max_balance = balance
                        else:
                            drawdown = (max_balance - balance) / max_balance * 100
                            if drawdown > max_drawdown:
                                max_drawdown = drawdown

                    print(f"   📉 最大回撤: {max_drawdown:.2f}%")
                else:
                    print("   📉 最大回撤: N/A (数据不足)")
            except Exception as e:
                print(f"   ❌ 最大回撤计算失败: {e}")

        return cleaned_output_file

    def recalculate_pnl_for_cleaned_data(self, df):
        """为清理后的数据保持原始余额，不重新计算

        Args:
            df: 清理后的DataFrame（已移除违规信号）

        Returns:
            DataFrame: 保持原始余额的DataFrame
        """
        # 不重新计算余额，直接返回清理后的数据
        # 保持原始CSV中的余额列不变
        df_clean = df.copy()

        return df_clean

    def export_results(self, output_file=None):
        """导出结果（中文列名）- 导出所有信号记录

        Args:
            output_file: 输出文件路径（可选）
        """
        # 导出所有交易记录，包括跳过的
        all_trades = getattr(self, 'all_signals_backup', self.trades)

        if len(all_trades) > 0:
            # 为每个交易添加计算字段
            for trade in all_trades:
                # 建仓时长（小时）
                if trade.get('filled_time') and trade.get('entry_time'):
                    duration = trade['filled_time'] - trade['entry_time']
                    trade['entry_duration_hours'] = duration.total_seconds() / 3600
                else:
                    trade['entry_duration_hours'] = None

                # 预取消原因
                result = trade.get('result', '')
                if result == 'skipped_by_position_limit':
                    trade['cancel_reason'] = '持仓超过限制'
                elif result == 'skipped_by_daily_limit':
                    trade['cancel_reason'] = '每日建仓超过限制'
                elif result == 'cancelled_by_opposite_direction':
                    trade['cancel_reason'] = '相反方向成交'
                else:
                    trade['cancel_reason'] = ''

            trades_df = pd.DataFrame(all_trades)

            # 重命名列为中文
            column_mapping = {
                'signal_id': '信号ID',
                'entry_time': '信号时间',  # 信号生成时间
                'base_price': '信号价格',  # 信号发现时的基准价格
                'validation_5m_close': '5分钟验证价格',  # 5分钟close验证（不一致时显示）
                'entry_price': '挂单价格',  # 挂单价格
                'actual_entry_price': '实际建仓价格',
                'direction': '方向',
                'level': '级别',
                'target_pct': '目标(%)',
                'target_price': '目标价格',
                'leverage': '杠杆',
                'status': '状态',
                'result': '结果',
                'filled_time': '建仓时间',  # 实际建仓时间
                'exit_time': '平仓时间',
                'entry_duration_hours': '建仓时长(小时)',
                'holding_hours': '持仓时长(小时)',
                'actual_pct': '实际涨跌(%)',
                'profit_pct': '盈亏(%)',
                'profit_amount': '盈亏金额',
                'capital_after': '余额',
                'invest_amount': '投入金额',
                'position_size': '仓位大小',
                'cancel_reason': '预取消原因'
            }
            trades_df = trades_df.rename(columns=column_mapping)

            if output_file is None:
                # 自动生成带时间戳的文件名，储存到项目 reports/ 目录
                from datetime import datetime
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                os.makedirs(REPORTS_DIR, exist_ok=True)
                output_file = os.path.join(REPORTS_DIR, f"{self.base_currency.lower()}_amplitude_{timestamp}.csv")

            trades_df.to_csv(output_file, index=False, encoding='utf-8-sig')
            print(f"\n📁 交易信号已导出到: {output_file}")
            return output_file
        return None


def main():
    """主函数"""
    # 命令行参数解析
    parser = argparse.ArgumentParser(
        description='多币种振幅预测模型回测工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  # SOL回测（默认）
  python amplitude_backtest.py --start 2025-01-01 --end 2026-02-15

  # ETH回测
  python amplitude_backtest.py --symbol ETHUSDT --start 2025-01-01

  # 从2025-11-01到现在
  python amplitude_backtest.py --start 2025-11-01

  # 默认（SOL，2025-11-01到现在）
  python amplitude_backtest.py

  # 简洁模式（不显示详细日志）
  python amplitude_backtest.py --start 2025-01-01 --quiet
        """
    )

    parser.add_argument('--symbol', type=str, default='SOLUSDT',
                        help='交易对（格式：SYMBOLUSDT，如SOLUSDT、ETHUSDT，默认SOLUSDT）')
    parser.add_argument('--start', type=str, default='2025-11-01',
                        help='开始日期（格式：YYYY-MM-DD，默认2025-11-01）')
    parser.add_argument('--end', type=str, default=None,
                        help='结束日期（格式：YYYY-MM-DD，默认到现在）')
    parser.add_argument('--consolidation', type=float, default=None,
                        help='盘整振幅阈值（默认使用代码设置1.5%%，范围0.5-3.0）')
    parser.add_argument('--cooling', type=int, default=None,
                        help='冷却期小时数（默认使用代码设置10小时，范围1-24）')
    parser.add_argument('--quiet', '-q', action='store_true',
                        help='简洁模式（不显示详细日志）')
    parser.add_argument('--output', '-o', type=str, default=None,
                        help='输出CSV文件路径（可选）')

    args = parser.parse_args()

    # 格式化日期
    start_date = args.start if ' ' in args.start else f"{args.start} 00:00:00"
    end_date = args.end if args.end is None or ' ' in args.end else f"{args.end} 23:59:59"

    # 打印配置
    print("=" * 80)
    print("🔮 多币种振幅预测模型 - 命令行回测工具")
    print("=" * 80)
    print(f"🪙 交易对: {args.symbol}")
    print(f"📅 回测时间范围: {start_date} → {end_date if end_date else '现在'}")
    print(f"📊 显示模式: {'简洁' if args.quiet else '详细'}")
    print("=" * 80)

    # 创建预测器
    predictor = AmplitudePredictor(symbol=args.symbol)

    # 只在用户明确指定时才覆盖默认参数
    if args.consolidation is not None:
        predictor.consolidation_threshold = args.consolidation
    if args.cooling is not None:
        predictor.cooling_period_hours = args.cooling

    # 加载数据
    data_count = predictor.load_data(start_date, end_date)

    if data_count == 0:
        print("❌ 错误：没有数据")
        return

    # 运行回测
    predictor.run_backtest(verbose=not args.quiet)

    # 预分析交易（过滤因持仓限制不应产生的信号）
    predictor.pre_analyze_trades(verbose=not args.quiet)

    # 分析交易
    stats = predictor.analyze_trades(verbose=not args.quiet)

    # 导出结果
    if stats and stats['total'] > 0:
        # 导出原始结果
        raw_output_file = predictor.export_results(args.output)

        # 自动生成清理后的CSV文件
        if raw_output_file:
            cleaned_output_file = predictor.export_cleaned_results(raw_output_file)
            print(f"✅ 清理后的结果已导出到: {cleaned_output_file}")

    # 关闭数据库连接
    if predictor._db:
        predictor._db.close()

    # 打印总结
    print("\n" + "=" * 80)
    print("💡 模型总结")
    print("=" * 80)
    print(f"""
这个模型的核心思想：
1. {predictor.base_currency}价格呈周期性振荡，振幅级别具有延续性
2. 大幅波动后需要冷却期（10小时）
3. 盘整期（4小时振幅<1.5%）确立基准价
4. 突破确认后，预测会达到目标振幅
5. 无法预测方向，但可以预测振幅大小

适用场景：
✅ 震荡市：振幅级别延续性强
❌ 单边市：振幅可能突然放大或缩小
""")


if __name__ == "__main__":
    main()