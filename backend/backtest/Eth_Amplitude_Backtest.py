#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ETH振幅预测模型 - 周模型版本

🎯 核心策略说明：
信号发现：
  • 周模型：基于前一周/前7天的最高价最低价计算振幅
  • 第一次判断：用起始日期前一周振幅确定初始级别参数
  • 盘整等待：交易后冷却10小时，等待4小时振幅<1.3%的盘整期
  • 重新判断：用前7天振幅确定下一个交易的级别参数

风控机制：
  • 冷却期10小时：交易完成后强制等待
  • 盘整保护：连续4小时振幅<1.3%时才允许新交易
  • 仓位控制：每次投入20%资金，单级别最多25%仓位

止盈止损：
  • 百分比止盈：micro=4%, small=3.11%, medium=0.7%, large=6%, huge=28%
  • 百分比止损：micro=4.3%, small=3.11%, medium=7%, large=6%, huge=17%
  • 杠杆倍数：micro=15x, small=1x, medium=12x, large=10x, huge=5x

使用方法：
    python eth_amplitude_backtest.py --start 2025-01-01 --end 2026-02-15
    python eth_amplitude_backtest.py --start 2025-11-01  # 从指定日期到现在
    python eth_amplitude_backtest.py  # 默认2025-11-01到现在
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta, timezone
import os
import argparse
from backend.data.postgres import get_postgres_db

# 脚本目录
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def datetime_to_ms(dt: datetime) -> int:
    """Convert datetime to milliseconds timestamp."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


class ETHAmplitudePredictor:
    """ETH振幅预测模型"""

    def __init__(self, initial_capital=10000, position_ratio=0.2):
        # ============================================================
        # 📊 核心参数配置区（修改这里即可调整策略）
        # ============================================================

        # 💰 资金管理
        self.initial_capital = initial_capital    # 初始资金
        self.current_capital = initial_capital    # 当前资金
        self.position_ratio = position_ratio      # 每次投入本金比例（20%）

        # ⏰ 时间控制
        self.cooling_period_hours = 10  # 冷却期（大幅波动后）
        self.consolidation_hours = 4     # 盘整判定窗口
        self.consolidation_threshold = 1.5 # 盘整振幅阈值（%）
        self.cycle_days = 15  # 预期完整周期天数

        # 🎯 振幅级别定义（修改confirm和target可调整策略）
        # confirm: 突破确认阈值（%）- 从基准价涨跌多少后建仓
        # target: 止盈目标（%）- 从建仓价涨跌多少后止盈 ⭐ 可调整
        # leverage: 杠杆倍数
        # stop_loss_pct: 止损百分比（%）- 从建仓价涨跌多少后止损 ⭐ 可调整
        # 🎯 为ETH高波动率优化的振幅等级判定（基于数据分析）
        self.amplitude_levels = {
            'micro': {
                'name': '微幅',
                'amplitude': 8.0,      # 🔧 提高阈值：从5.4%→8%（适合ETH低波动期）
                'daily_amp_threshold': None,  # 日振幅条件
                'hourly_amp_threshold': None, # 小时振幅条件
                'confirm': 2.0,       # 🔧 调整确认阈值
                'target': 4.0,
                'leverage': 15,
                'stop_loss_pct': 6.0, # 🔧 放宽止损适应ETH波动
                'invest_ratio': 0.25
            },
            'small': {
                'name': '小幅',
                'amplitude': 12.0,     # 🔧 提高阈值：从6.9%→12%（中等波动）
                'daily_amp_threshold': None,  # 日振幅条件
                'hourly_amp_threshold': None, # 小时振幅条件
                'hourly_count_threshold': {'count': 3, 'amp': 3.0}, # 3小时内有3个小时振幅>3%
                'confirm': 4.0,
                'target': 3.5,
                'leverage': 12,
                'stop_loss_pct': 8.0, # 🔧 放宽止损
                'invest_ratio': 0.2
            },
            'medium': {
                'name': '中幅',
                'amplitude': 18.0,     # 🔧 提高阈值：从8.7%→18%（较高波动）
                'daily_amp_threshold': None,  # 日振幅条件
                'hourly_amp_threshold': 6.0,  # 或小时振幅>6%
                'confirm': 6.0,
                'target': 1.5,        # 🔧 调整止盈目标
                'leverage': 10,       # 🔧 降低杠杆
                'stop_loss_pct': 12.0, # 🔧 放宽止损
                'invest_ratio': 0.2   # 🔧 降低仓位
            },
            'large': {
                'name': '大幅',
                'amplitude': 25.0,     # 🔧 提高阈值：从17%→25%（高波动）
                'daily_amp_threshold': 15.0,  # 或日振幅>15%
                'hourly_amp_threshold': None, # 小时振幅条件
                'confirm': 10.0,
                'target': 15.0,
                'leverage': 8,        # 🔧 降低杠杆
                'stop_loss_pct': 15.0, # 🔧 放宽止损
                'invest_ratio': 0.2   # 🔧 降低仓位
            },
            'huge': {
                'name': '巨幅',
                'amplitude': 35.0,    # 🔧 提高阈值：从27%→35%（极高波动）
                'daily_amp_threshold': None, # 日振幅条件
                'hourly_amp_threshold': None, # 小时振幅条件
                'confirm': 15.0,
                'target': 22.0,
                'leverage': 5,        # 🔧 降低杠杆
                'stop_loss_pct': 22.0, # 🔧 放宽止损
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

        # 数据库连接（用于查询日线数据）
        self.db = None

    def load_data(self, start_date='2025-11-01 00:00:00', end_date=None):
        """加载ETH小时K线数据

        Args:
            start_date: 开始日期（YYYY-MM-DD 或 YYYY-MM-DD HH:MM:SS）
            end_date: 结束日期（可选，默认到现在）
        """
        # 建立数据库连接
        self.db = get_postgres_db().connect()

        # 转换日期为毫秒时间戳
        if isinstance(start_date, str):
            start_dt = datetime.strptime(start_date, '%Y-%m-%d %H:%M:%S') if ' ' in start_date else datetime.strptime(start_date, '%Y-%m-%d')
        else:
            start_dt = start_date
        start_ts = datetime_to_ms(start_dt)

        # 构建查询
        if end_date:
            if isinstance(end_date, str):
                end_dt = datetime.strptime(end_date, '%Y-%m-%d %H:%M:%S') if ' ' in end_date else datetime.strptime(end_date, '%Y-%m-%d')
            else:
                end_dt = end_date
            end_ts = datetime_to_ms(end_dt)

            query = f"""
            SELECT
                open_time as trade_date,
                open,
                high,
                low,
                close,
                volume
            FROM "K1hETHUSDT"
            WHERE open_time >= {start_ts} AND open_time <= {end_ts}
            ORDER BY open_time
            """
        else:
            query = f"""
            SELECT
                open_time as trade_date,
                open,
                high,
                low,
                close,
                volume
            FROM "K1hETHUSDT"
            WHERE open_time >= {start_ts}
            ORDER BY open_time
            """

        # 执行查询
        with self.db.conn.cursor() as cur:
            cur.execute(query)
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()

        self.df = pd.DataFrame(rows, columns=columns)

        # 转换时间戳为datetime
        self.df['trade_date'] = pd.to_datetime(self.df['trade_date'], unit='ms', utc=True)

        # 计算小时涨跌幅
        self.df['hour_pct'] = (self.df['close'] - self.df['open']) / self.df['open'] * 100

        # 计算振幅（high-low）
        self.df['amplitude'] = (self.df['high'] - self.df['low']) / self.df['low'] * 100

        # 注意：不关闭self.db连接，因为后续函数还需要使用

        print(f"✅ 已加载数据: {len(self.df)} 小时 ({self.df['trade_date'].min()} 至 {self.df['trade_date'].max()})")

        # 初始化时计算前一周振幅来确定初始级别
        if self.df.empty:
            self.initial_level = 'micro'
        else:
            self.initial_level = self.calculate_weekly_amplitude_level(self.df.iloc[0]['trade_date'], days=7)
        print(f"🎯 初始振幅级别: {self.amplitude_levels[self.initial_level]['name']} "
              f"(前一周振幅: {self.amplitude_levels[self.initial_level]['amplitude']}%)")

        return len(self.df)

    def load_5m_klines(self, start_time, end_time):
        """加载指定时间范围的5分钟K线数据（用于精确判断止盈止损）

        Args:
            start_time: 开始时间（datetime对象或字符串）
            end_time: 结束时间（datetime对象或字符串）

        Returns:
            DataFrame: 5分钟K线数据，如果没有数据则返回空DataFrame
        """
        # 转换时间格式为毫秒时间戳
        if isinstance(start_time, pd.Timestamp):
            start_dt = start_time.to_pydatetime()
        elif isinstance(start_time, str):
            start_dt = datetime.strptime(start_time, '%Y-%m-%d %H:%M:%S')
        else:
            start_dt = start_time

        if isinstance(end_time, pd.Timestamp):
            end_dt = end_time.to_pydatetime()
        elif isinstance(end_time, str):
            end_dt = datetime.strptime(end_time, '%Y-%m-%d %H:%M:%S')
        else:
            end_dt = end_time

        start_ts = datetime_to_ms(start_dt)
        end_ts = datetime_to_ms(end_dt)

        query = f"""
        SELECT
            open_time as trade_date,
            open,
            high,
            low,
            close
        FROM "K5mETHUSDT"
        WHERE open_time >= {start_ts} AND open_time <= {end_ts}
        ORDER BY open_time
        """

        try:
            with self.db.conn.cursor() as cur:
                cur.execute(query)
                columns = [desc[0] for desc in cur.description]
                rows = cur.fetchall()

            df_5m = pd.DataFrame(rows, columns=columns)
            df_5m['trade_date'] = pd.to_datetime(df_5m['trade_date'], unit='ms', utc=True)
        except Exception as e:
            print(f"⚠️ 加载5分钟K线失败: {e}")
            df_5m = pd.DataFrame()

        return df_5m

    def calculate_weekly_amplitude_level(self, current_date, days=7):
        """计算指定日期前N天的振幅，确定对应的级别

        Args:
            current_date: 当前日期
            days: 计算的天数（7天或1周）

        Returns:
            str: 振幅级别 ('micro', 'small', 'medium', 'large', 'huge')
        """
        try:
            # 计算日期范围
            end_date = current_date.date() if hasattr(current_date, 'date') else current_date
            start_date = end_date - timedelta(days=days)

            # 转换为毫秒时间戳范围
            start_ts = datetime_to_ms(datetime(start_date.year, start_date.month, start_date.day))
            end_ts = datetime_to_ms(datetime(end_date.year, end_date.month, end_date.day))

            # 查询数据库获取该时间段的日线数据
            query = f"""
            SELECT high, low
            FROM "K1dETHUSDT"
            WHERE open_time >= {start_ts} AND open_time < {end_ts}
            """

            with self.db.conn.cursor() as cur:
                cur.execute(query)
                columns = [desc[0] for desc in cur.description]
                rows = cur.fetchall()

            daily_df = pd.DataFrame(rows, columns=columns)

            if daily_df.empty:
                print(f"⚠️ 没有找到 {start_date} 到 {end_date} 的日线数据，使用默认级别 micro")
                return 'micro'

            # 计算期间的最大值和最小值
            period_high = float(daily_df['high'].max())
            period_low = float(daily_df['low'].min())

            # 计算振幅
            amplitude = (period_high - period_low) / period_low * 100

            # 根据振幅确定级别（从大到小检查）
            for level_key, level_data in sorted(
                self.amplitude_levels.items(),
                key=lambda x: x[1]['amplitude'],
                reverse=True
            ):
                if amplitude >= level_data['amplitude']:
                    return level_key

            # 如果都没有达到，返回最小级别
            return 'micro'

        except Exception as e:
            print(f"⚠️ 计算周振幅失败: {e}，使用默认级别 micro")
            return 'micro'

    def find_entry_5m_bar(self, entry_hour, entry_price, direction):
        """找到触及建仓价的5分钟K线

        Args:
            entry_hour: 建仓小时时间（datetime）
            entry_price: 建仓价格
            direction: 'long' 或 'short'

        Returns:
            (entry_5m_time, entry_5m_bar) 或 (None, None)
        """
        hour_end = entry_hour + timedelta(hours=1)

        # 加载该小时的5分钟K线
        df_5m = self.load_5m_klines(entry_hour, hour_end)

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
        if idx < 24:  # 至少需要24小时数据
            return False, None, None, 0

        # 检查过去24小时的最大涨跌幅
        window = self.df.iloc[idx-24:idx+1]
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
                    day_start = datetime.combine(current_date, datetime.min.time())
                    day_start_ts = datetime_to_ms(day_start)
                    day_end_ts = day_start_ts + 86400000  # +1 day in milliseconds

                    daily_query = f"""
                    SELECT (high - low) / low * 100 as daily_amp
                    FROM "K1dETHUSDT"
                    WHERE open_time >= {day_start_ts} AND open_time < {day_end_ts}
                    """
                    with self.db.conn.cursor() as cur:
                        cur.execute(daily_query)
                        row = cur.fetchone()
                        if row and row[0] is not None and row[0] >= level_data['daily_amp_threshold']:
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

            # 如果满足任一条件，则判定为此级别
            if level_matched:
                # 完成了上涨
                if down_from_high < 2.0:  # 回撤不超过2%，认为到顶
                    return True, level_key, 'up', up_swing
                # 完成了下跌
                elif up_from_low < 2.0:  # 反弹不超过2%，认为到底
                    return True, level_key, 'down', up_swing

        return False, None, None, 0

    def check_consolidation(self, idx):
        """检查是否进入盘整（连续4小时振幅<1.21%）

        Args:
            idx: 当前索引

        Returns:
            (is_consolidating, base_price)
        """
        if idx < self.consolidation_hours:
            return False, None

        # 检查过去4小时
        window = self.df.iloc[idx-self.consolidation_hours+1:idx+1]

        # 计算4小时窗口的整体振幅：（窗口最高价 - 窗口最低价）/ 窗口最低价
        window_high = window['high'].max()
        window_low = window['low'].min()
        window_amplitude = (window_high - window_low) / window_low * 100

        # 窗口整体振幅小于阈值即判定为盘整
        if window_amplitude < self.consolidation_threshold:
            base_price = self.df.iloc[idx]['close']
            return True, base_price

        return False, None

    def run_backtest(self, verbose=True):
        """运行周模型回测

        Args:
            verbose: 是否显示详细日志
        """
        if verbose:
            print("\n" + "=" * 80)
            print("🔮 ETH振幅预测模型 - 周模型回测")
            print("=" * 80)

        # 周模型状态机
        state = 'ready'  # ready, cooling, consolidating, monitoring
        current_level = self.initial_level  # 当前使用的级别参数
        last_trade_idx = None
        cooling_start_idx = None
        base_price = None
        base_idx = None

        for idx in range(len(self.df)):
            current_time = self.df.iloc[idx]['trade_date']
            current_price = self.df.iloc[idx]['close']

            # 周模型状态机
            if state == 'ready':
                # 准备交易：使用当前级别的参数进行交易
                if verbose:
                    print(f"\n🎯 开始新交易周期 - 使用级别: {self.amplitude_levels[current_level]['name']}")
                    print(f"   参数: 确认{self.amplitude_levels[current_level]['confirm']}%, "
                          f"止盈{self.amplitude_levels[current_level]['target']}%, "
                          f"杠杆{self.amplitude_levels[current_level]['leverage']}x")

                # 直接进入盘整等待状态（模拟已经完成了一次"波动"）
                state = 'consolidating'

            elif state == 'consolidating':
                # 寻找盘整基准价
                is_consolidating, found_base_price = self.check_consolidation(idx)

                if is_consolidating:
                    base_price = found_base_price
                    base_idx = idx

                    level_data = self.amplitude_levels[current_level]
                    actual_target = level_data['target']

                    if verbose:
                        print(f"📍 找到基准价: {current_time} | 价格: ${base_price:,.2f}")
                        print(f"   使用级别: {level_data['name']} "
                              f"(±{level_data['amplitude']:.1f}%)")
                        print(f"   突破确认: {level_data['confirm']:.1f}%")
                        print(f"   目标止盈: {actual_target:.2f}%")

                    state = 'monitoring'

                    self.signals.append({
                        'time': current_time,
                        'type': 'base_found',
                        'base_price': base_price,
                        'level': current_level
                    })

            elif state == 'cooling':
                # 冷却期结束后，重新计算前7天的振幅确定新级别
                hours_since_trade = idx - cooling_start_idx

                if hours_since_trade >= self.cooling_period_hours:
                    # 重新计算前7天的振幅来确定下一个周期的级别
                    new_level = self.calculate_weekly_amplitude_level(current_time, days=7)

                    if verbose:
                        print(f"🔄 冷却期结束: {current_time} (已过{hours_since_trade}小时)")
                        print(f"   重新计算前7天振幅 -> 新级别: {self.amplitude_levels[new_level]['name']}")

                    current_level = new_level
                    state = 'ready'

            elif state == 'monitoring':
                hours_since_base = idx - base_idx

                # 计算相对基准价的涨跌幅
                change_pct = (current_price - base_price) / base_price * 100

                level_data = self.amplitude_levels[current_level]
                confirm_threshold = level_data['confirm']
                target_pct = level_data['target']

                # 检测向上突破
                if change_pct >= confirm_threshold:
                    # ⚠️ 检查是否有持仓中的交易（filled但还没平仓）
                    has_open_position = False
                    for t in self.trades:
                        if t.get('status') == 'filled' and t.get('result') == 'pending':
                            has_open_position = True
                            break

                    if has_open_position:
                        # 如果有持仓，跳过这个信号
                        if verbose:
                            print(f"\n⚠️  跳过向上突破信号: {current_time} (已有持仓)")
                        continue

                    if verbose:
                        leverage = level_data['leverage']
                        print(f"\n🚀 向上突破确认: {current_time}")
                        print(f"   当前价格: ${current_price:,.2f}")
                        print(f"   相对基准: +{change_pct:.2f}%")
                        print(f"   预测目标: +{target_pct:.2f}%")
                        print(f"   杠杆倍数: {leverage}x")

                    # 记录交易信号（状态为pending，表示挂单）
                    self.trades.append({
                        'entry_time': current_time,
                        'entry_price': current_price,
                        'base_price': base_price,
                        'direction': 'long',
                        'level': current_level,
                        'target_pct': target_pct,
                        'target_price': current_price * (1 + target_pct / 100),  # ⚠️ 从建仓价计算止盈
                        'leverage': level_data['leverage'],
                        'status': 'pending',  # pending表示挂单，还没建仓
                        'result': 'pending'
                    })

                    # ⚠️ 周模型：交易信号生成后立即进入冷却期（不等待实际成交）
                    if verbose:
                        print(f"   📊 交易信号已生成，进入冷却期")
                    cooling_start_idx = idx
                    state = 'cooling'
                    base_price = None

                # 检测向下突破
                elif change_pct <= -confirm_threshold:
                    # ⚠️ 检查是否有持仓中的交易（filled但还没平仓）
                    has_open_position = False
                    for t in self.trades:
                        if t.get('status') == 'filled' and t.get('result') == 'pending':
                            has_open_position = True
                            break

                    if has_open_position:
                        # 如果有持仓，跳过这个信号
                        if verbose:
                            print(f"\n⚠️  跳过向下突破信号: {current_time} (已有持仓)")
                        continue

                    if verbose:
                        leverage = level_data['leverage']
                        print(f"\n🔻 向下突破确认: {current_time}")
                        print(f"   当前价格: ${current_price:,.2f}")
                        print(f"   相对基准: {change_pct:.2f}%")
                        print(f"   预测目标: -{target_pct:.2f}%")
                        print(f"   杠杆倍数: {leverage}x")

                    # 记录交易信号（状态为pending，表示挂单）
                    self.trades.append({
                        'entry_time': current_time,
                        'entry_price': current_price,
                        'base_price': base_price,
                        'direction': 'short',
                        'level': current_level,
                        'target_pct': target_pct,
                        'target_price': current_price * (1 - target_pct / 100),  # ⚠️ 从建仓价计算止盈
                        'leverage': level_data['leverage'],
                        'status': 'pending',  # pending表示挂单，还没建仓
                        'result': 'pending'
                    })

                    # 交易完成后进入冷却期
                    last_trade_idx = idx
                    cooling_start_idx = idx
                    state = 'cooling'
                    base_price = None

                # 超时（超过7天未突破）
                elif hours_since_base > self.cycle_days * 24:
                    if verbose:
                        print(f"⏰ 超时未突破: {current_time} (已过{hours_since_base/24:.1f}天)")
                    # 超时也进入冷却期，重新计算级别
                    cooling_start_idx = idx
                    state = 'cooling'
                    base_price = None

        if verbose:
            print("\n" + "=" * 80)
            print(f"✅ 回测完成！共生成 {len(self.trades)} 个交易信号")
            print("=" * 80)

    def analyze_trades(self, verbose=True):
        """分析交易结果（含复利计算）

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

        # 持仓互斥控制：记录当前持仓的预期平仓时间
        # 如果新交易的 entry_time 在当前持仓期间内，则取消该交易
        current_open_exit = None  # 当前持仓的平仓时间（None 表示无持仓）

        for i, trade in enumerate(self.trades, 1):
            # ⚠️ 跳过被取消的交易
            if trade.get('result') == 'cancelled':
                if verbose:
                    print(f"\n信号 #{i}: ⚠️  已取消")
                    print(f"   时间: {trade['entry_time']}")
                    print(f"   方向: {'做多' if trade['direction'] == 'long' else '做空'}")
                    print(f"   原因: 持仓期间内重复开仓，自动取消")
                continue

            # ⚠️ 持仓互斥检查：如果当前有持仓，且本交易的建仓时间在持仓期间内，则取消
            if current_open_exit is not None and trade['entry_time'] < current_open_exit:
                trade['status'] = 'cancelled'
                trade['result'] = 'cancelled'
                trade['exit_time'] = trade['entry_time']
                if verbose:
                    print(f"\n信号 #{i}: 🔒 持仓期间内重复开仓，已取消")
                    print(f"   时间: {trade['entry_time']}  当前持仓平仓时间: {current_open_exit}")
                continue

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

            # ⭐ 新逻辑：找到触及建仓价的5分钟K线
            entry_5m_time, entry_5m_bar = self.find_entry_5m_bar(
                trade['entry_time'],
                trade['entry_price'],
                trade['direction']
            )

            # ⚠️ 如果找到建仓5分钟K线，说明这个挂单真正触及建仓价了
            if entry_5m_bar is not None:
                # 标记为已建仓
                trade['status'] = 'filled'
                trade['filled_time'] = entry_5m_time

                # ⚠️ 先扫描后续走势，确定平仓时间，再取消持仓期间的其他pending交易
                # 注意：此处先做一次快速扫描获取预期平仓时间，用于取消重叠信号
                # 实际的盈亏计算在后面进行
                _cancel_before = entry_5m_time  # 默认：至少取消建仓时间之前的

                cancelled_count = 0
                for other_trade in self.trades:
                    if (other_trade is not trade and
                        other_trade.get('result') == 'pending' and
                        other_trade['entry_time'] <= entry_5m_time):
                        other_trade['status'] = 'cancelled'
                        other_trade['result'] = 'cancelled'
                        other_trade['exit_time'] = entry_5m_time
                        cancelled_count += 1

                if verbose and cancelled_count > 0:
                    print(f"   🔔 建仓成功！取消了 {cancelled_count} 个其他pending交易")
            else:
                # 如果没有找到建仓5分钟K线，尝试使用小时K线判断
                entry_hour_bar = self.df.iloc[entry_idx]

                # 检查小时K线是否触及建仓价
                price_touched = False
                if trade['direction'] == 'long' and entry_hour_bar['low'] <= trade['entry_price']:
                    # 做多：小时最低价 <= 建仓价，说明触及
                    price_touched = True
                elif trade['direction'] == 'short' and entry_hour_bar['high'] >= trade['entry_price']:
                    # 做空：小时最高价 >= 建仓价，说明触及
                    price_touched = True

                if price_touched:
                    # 使用小时K线时间作为建仓时间
                    trade['status'] = 'filled'
                    trade['filled_time'] = trade['entry_time']  # 使用小时K线时间

                    # ⚠️ 取消其他pending交易
                    cancelled_count = 0
                    for other_trade in self.trades:
                        if (other_trade is not trade and
                            other_trade.get('result') == 'pending' and
                            other_trade['entry_time'] <= trade['entry_time']):
                            other_trade['status'] = 'cancelled'
                            other_trade['result'] = 'cancelled'
                            other_trade['exit_time'] = trade['entry_time']
                            cancelled_count += 1

                    if verbose:
                        print(f"   🔔 使用小时K线判断：建仓成功！取消了 {cancelled_count} 个其他pending交易")
                else:
                    # 小时K线也没有触及建仓价，取消交易
                    if verbose:
                        print(f"   ⚠️  小时K线也未触及建仓价，交易未成交")
                    trade['status'] = 'cancelled'
                    trade['result'] = 'cancelled'
                    trade['exit_time'] = trade['entry_time']
                    continue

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

            # 检查建仓K线是否触及止盈止损（仅当有5分钟K线数据时）
            if entry_5m_bar is not None:
                # 使用5分钟K线检查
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
                    trade['exit_price'] = trade['target_price']
                    trade['holding_hours'] = 0
                    trade['actual_pct'] = trade['target_pct']
                    trade['profit_pct'] = net_profit_pct
                    trade['profit_amount'] = profit_amount
                    trade['capital_after'] = self.current_capital
                    trade['stop_loss_pct'] = stop_loss_pct
                    trade['stop_loss_price'] = stop_loss_price
                    trade['invest_amount'] = invest_amount
                    trade['position_size'] = position_size

                    continue

                elif result_entry_5m == 'stop_loss':
                    # 建仓5分钟K线触及止损
                    loss_pct_of_invest = stop_loss_pct * leverage
                    loss_amount = invest_amount * (loss_pct_of_invest / 100)
                    self.current_capital -= loss_amount

                    if verbose:
                        print(f"   ❌ 建仓5分钟K线触及止损！({entry_5m_time.strftime('%H:%M')})")
                        print(f"   💰 止损幅度: {stop_loss_pct:.2f}%")
                        print(f"   💰 杠杆后亏损: {stop_loss_pct:.2f}% × {leverage} = {loss_pct_of_invest:.1f}%")
                        print(f"   💰 亏损: ${loss_amount:,.2f} (投入的{loss_pct_of_invest:.1f}%)")
                        print(f"   💰 新余额: ${self.current_capital:,.2f}")

                    trade['result'] = 'failed'
                    trade['exit_time'] = entry_5m_time
                    trade['exit_price'] = stop_loss_price
                    trade['holding_hours'] = 0
                    trade['actual_pct'] = stop_loss_line_pct
                    trade['profit_pct'] = -loss_pct_of_invest
                    trade['profit_amount'] = -loss_amount
                    trade['capital_after'] = self.current_capital
                    trade['stop_loss_pct'] = stop_loss_pct
                    trade['stop_loss_price'] = stop_loss_price
                    trade['invest_amount'] = invest_amount
                    trade['position_size'] = position_size

                    continue

            # 如果没有5分钟K线数据，或者5分钟K线未触及止盈止损，继续检查后续走势

            # ⭐ 修正逻辑：逐根遍历1h K线，谁先触及谁先出（不再用全局极值预判）
            future_window = self.df.iloc[entry_idx:]

            if trade['direction'] == 'long':
                # 做多：逐根扫描，high>=止盈 或 low<=止损，谁先触及谁先出
                hit_stop_loss = False
                hit_target = False
                exit_idx = None
                exit_time = None
                max_pct = 0.0
                min_pct = 0.0

                for row_idx in future_window.index:
                    row = self.df.loc[row_idx]
                    row_hit_tp = row['high'] >= target_price
                    row_hit_sl = row['low'] <= stop_loss_price

                    if row_hit_tp and row_hit_sl:
                        # 同一根K线内都触及，用5分钟精确判断
                        hour_start = row['trade_date']
                        hour_end = hour_start + timedelta(hours=1)
                        result_5m, exit_time_5m = self.check_stop_first_with_5m(
                            hour_start, hour_end, stop_loss_price, target_price, 'long'
                        )
                        if result_5m == 'stop_loss':
                            hit_stop_loss = True
                            exit_idx = row_idx
                            exit_time = exit_time_5m if exit_time_5m else hour_start
                            if verbose:
                                print(f"   🔍 5分钟精确判断：先触发止损 ({exit_time})")
                        elif result_5m == 'target':
                            hit_target = True
                            exit_idx = row_idx
                            exit_time = exit_time_5m if exit_time_5m else hour_start
                            if verbose:
                                print(f"   🔍 5分钟精确判断：先达到目标 ({exit_time})")
                        else:
                            # 5m数据缺失，保守取止损
                            hit_stop_loss = True
                            exit_idx = row_idx
                            exit_time = hour_start
                        break
                    elif row_hit_sl:
                        hit_stop_loss = True
                        exit_idx = row_idx
                        exit_time = row['trade_date']
                        break
                    elif row_hit_tp:
                        hit_target = True
                        exit_idx = row_idx
                        exit_time = row['trade_date']
                        break

                # 计算实际涨跌幅（用于显示）
                if exit_idx is not None:
                    max_pct = (self.df.loc[exit_idx, 'high'] - trade['base_price']) / trade['base_price'] * 100
                    min_pct = (self.df.loc[exit_idx, 'low'] - trade['base_price']) / trade['base_price'] * 100

                # 根据最终判断执行相应逻辑
                if hit_stop_loss and not hit_target:
                    # ❌ 失败：触发止损
                    loss_pct_of_invest = stop_loss_pct * leverage
                    loss_amount = invest_amount * (loss_pct_of_invest / 100)
                    self.current_capital -= loss_amount

                    holding_hours = (exit_idx - entry_idx) if exit_idx is not None else 0

                    if verbose:
                        print(f"   ❌ 触发止损！最低跌至 {min_pct:.2f}%（止损线{stop_loss_line_pct:.2f}%）")
                        print(f"   💰 止损幅度: {stop_loss_pct:.2f}%")
                        print(f"   💰 杠杆后亏损: {stop_loss_pct:.2f}% × {leverage} = {loss_pct_of_invest:.1f}%")
                        print(f"   💰 亏损: ${loss_amount:,.2f} (投入的{loss_pct_of_invest:.1f}%)")
                        print(f"   💰 新余额: ${self.current_capital:,.2f}")

                    trade['result'] = 'failed'
                    trade['exit_time'] = exit_time
                    trade['exit_price'] = stop_loss_price
                    trade['holding_hours'] = holding_hours
                    trade['actual_pct'] = stop_loss_line_pct
                    trade['profit_pct'] = -loss_pct_of_invest
                    trade['profit_amount'] = -loss_amount
                    trade['capital_after'] = self.current_capital
                    trade['stop_loss_pct'] = stop_loss_pct
                    trade['stop_loss_price'] = stop_loss_price

                elif hit_target and not hit_stop_loss:
                    # ✅ 成功：达到目标
                    net_profit_pct = trade['target_pct'] * leverage
                    profit_amount = invest_amount * (net_profit_pct / 100)
                    self.current_capital += profit_amount

                    holding_hours = (exit_idx - entry_idx) if exit_idx is not None else 0

                    if verbose:
                        print(f"   ✅ 达到目标！最高涨至 +{max_pct:.2f}%")
                        print(f"   💰 净利润: {trade['target_pct']:.2f}% - {confirm_pct:.2f}% = {trade['target_pct']-confirm_pct:.2f}%")
                        print(f"   💰 杠杆后: {trade['target_pct']-confirm_pct:.2f}% × {leverage} = {net_profit_pct:.2f}%")
                        print(f"   💰 盈利: ${profit_amount:,.2f} (+{net_profit_pct:.2f}%)")
                        print(f"   💰 新余额: ${self.current_capital:,.2f}")

                    trade['result'] = 'success'
                    trade['exit_time'] = exit_time
                    trade['exit_price'] = trade['target_price']
                    trade['holding_hours'] = holding_hours
                    trade['actual_pct'] = max_pct
                    trade['profit_pct'] = net_profit_pct
                    trade['profit_amount'] = profit_amount
                    trade['capital_after'] = self.current_capital
                    trade['stop_loss_pct'] = stop_loss_pct
                    trade['stop_loss_price'] = stop_loss_price
                else:
                    # 既没止损也没达标
                    trade['result'] = 'pending'
                    trade['exit_time'] = None
                    trade['holding_hours'] = None
                    trade['actual_pct'] = max_pct
                    trade['profit_pct'] = 0
                    trade['profit_amount'] = 0
                    trade['capital_after'] = self.current_capital
                    trade['stop_loss_pct'] = stop_loss_pct
                    trade['stop_loss_price'] = stop_loss_price
            else:
                # 做空：逐根扫描，low<=止盈 或 high>=止损，谁先触及谁先出
                hit_stop_loss = False
                hit_target = False
                exit_idx = None
                exit_time = None
                max_pct = 0.0
                min_pct = 0.0

                for row_idx in future_window.index:
                    row = self.df.loc[row_idx]
                    row_hit_tp = row['low'] <= target_price
                    row_hit_sl = row['high'] >= stop_loss_price

                    if row_hit_tp and row_hit_sl:
                        # 同一根K线内都触及，用5分钟精确判断
                        hour_start = row['trade_date']
                        hour_end = hour_start + timedelta(hours=1)
                        result_5m, exit_time_5m = self.check_stop_first_with_5m(
                            hour_start, hour_end, stop_loss_price, target_price, 'short'
                        )
                        if result_5m == 'stop_loss':
                            hit_stop_loss = True
                            exit_idx = row_idx
                            exit_time = exit_time_5m if exit_time_5m else hour_start
                            if verbose:
                                print(f"   🔍 5分钟精确判断：先触发止损 ({exit_time})")
                        elif result_5m == 'target':
                            hit_target = True
                            exit_idx = row_idx
                            exit_time = exit_time_5m if exit_time_5m else hour_start
                            if verbose:
                                print(f"   🔍 5分钟精确判断：先达到目标 ({exit_time})")
                        else:
                            # 5m数据缺失，保守取止损
                            hit_stop_loss = True
                            exit_idx = row_idx
                            exit_time = hour_start
                        break
                    elif row_hit_sl:
                        hit_stop_loss = True
                        exit_idx = row_idx
                        exit_time = row['trade_date']
                        break
                    elif row_hit_tp:
                        hit_target = True
                        exit_idx = row_idx
                        exit_time = row['trade_date']
                        break

                # 计算实际涨跌幅（用于显示）
                if exit_idx is not None:
                    max_pct = (self.df.loc[exit_idx, 'high'] - trade['base_price']) / trade['base_price'] * 100
                    min_pct = (self.df.loc[exit_idx, 'low'] - trade['base_price']) / trade['base_price'] * 100

                # 根据最终判断执行相应逻辑
                if hit_stop_loss and not hit_target:
                    # ❌ 失败：触发止损
                    loss_pct_of_invest = stop_loss_pct * leverage
                    loss_amount = invest_amount * (loss_pct_of_invest / 100)
                    self.current_capital -= loss_amount

                    holding_hours = (exit_idx - entry_idx) if exit_idx is not None else 0

                    if verbose:
                        print(f"   ❌ 触发止损！最高涨至 +{max_pct:.2f}%（止损线+{stop_loss_line_pct:.2f}%）")
                        print(f"   💰 止损幅度: {stop_loss_pct:.2f}%")
                        print(f"   💰 杠杆后亏损: {stop_loss_pct:.2f}% × {leverage} = {loss_pct_of_invest:.1f}%")
                        print(f"   💰 亏损: ${loss_amount:,.2f} (投入的{loss_pct_of_invest:.1f}%)")
                        print(f"   💰 新余额: ${self.current_capital:,.2f}")

                    trade['result'] = 'failed'
                    trade['exit_time'] = exit_time
                    trade['exit_price'] = stop_loss_price
                    trade['holding_hours'] = holding_hours
                    trade['actual_pct'] = stop_loss_line_pct
                    trade['profit_pct'] = -loss_pct_of_invest
                    trade['profit_amount'] = -loss_amount
                    trade['capital_after'] = self.current_capital
                    trade['stop_loss_pct'] = stop_loss_pct
                    trade['stop_loss_price'] = stop_loss_price

                elif hit_target and not hit_stop_loss:
                    # ✅ 成功：达到目标
                    net_profit_pct = trade['target_pct'] * leverage
                    profit_amount = invest_amount * (net_profit_pct / 100)
                    self.current_capital += profit_amount

                    holding_hours = (exit_idx - entry_idx) if exit_idx is not None else 0

                    if verbose:
                        print(f"   ✅ 达到目标！最低跌至 {min_pct:.2f}%")
                        print(f"   💰 净利润: {trade['target_pct']:.2f}% - {confirm_pct:.2f}% = {trade['target_pct']-confirm_pct:.2f}%")
                        print(f"   💰 杠杆后: {trade['target_pct']-confirm_pct:.2f}% × {leverage} = {net_profit_pct:.2f}%")
                        print(f"   💰 盈利: ${profit_amount:,.2f} (+{net_profit_pct:.2f}%)")
                        print(f"   💰 新余额: ${self.current_capital:,.2f}")

                    trade['result'] = 'success'
                    trade['exit_time'] = exit_time
                    trade['exit_price'] = trade['target_price']
                    trade['holding_hours'] = holding_hours
                    trade['actual_pct'] = min_pct
                    trade['profit_pct'] = net_profit_pct
                    trade['profit_amount'] = profit_amount
                    trade['capital_after'] = self.current_capital
                    trade['stop_loss_pct'] = stop_loss_pct
                    trade['stop_loss_price'] = stop_loss_price
                else:
                    # 既没止损也没达标
                    trade['result'] = 'pending'
                    trade['exit_time'] = None
                    trade['holding_hours'] = None
                    trade['actual_pct'] = min_pct
                    trade['profit_pct'] = 0
                    trade['profit_amount'] = 0
                    trade['capital_after'] = self.current_capital
                    trade['stop_loss_pct'] = stop_loss_pct
                    trade['stop_loss_price'] = stop_loss_price

            # 添加投入和仓位信息
            trade['invest_amount'] = invest_amount
            trade['position_size'] = position_size

            # ⚠️ 更新持仓互斥状态：记录本笔交易的平仓时间
            # 下一笔交易处理前会用这个时间做互斥检查
            exit_t = trade.get('exit_time')
            if exit_t is not None:
                current_open_exit = exit_t   # 有确定平仓时间
            else:
                current_open_exit = None     # pending（无限期），后续交易不受限

        # 统计成功率（排除cancelled的交易）
        active_trades = [t for t in self.trades if t.get('result') != 'cancelled']
        success_count = sum(1 for t in active_trades if t.get('result') == 'success')
        failed_count = sum(1 for t in active_trades if t.get('result') == 'failed')
        cancelled_count = sum(1 for t in self.trades if t.get('result') == 'cancelled')

        if len(active_trades) > 0:
            success_rate = success_count / len(active_trades) * 100
        else:
            success_rate = 0

        # 计算总收益
        total_profit = self.current_capital - self.initial_capital
        total_return = (self.current_capital / self.initial_capital - 1) * 100

        print("\n" + "=" * 80)
        print("📈 总体统计")
        print("=" * 80)
        print(f"总信号数: {len(self.trades)}")
        print(f"有效交易: {len(active_trades)}")
        print(f"成功数: {success_count}")
        print(f"失败数: {failed_count}")
        print(f"取消数: {cancelled_count}")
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
            'total': len(self.trades),
            'success': success_count,
            'failed': len(self.trades) - success_count,
            'success_rate': success_rate,
            'initial_capital': self.initial_capital,
            'final_capital': self.current_capital,
            'total_profit': total_profit,
            'total_return': total_return
        }

    def export_results(self, output_file=None):
        """导出结果（中文列名）

        Args:
            output_file: 输出文件路径（可选）
        """
        if len(self.trades) > 0:
            trades_df = pd.DataFrame(self.trades)

            # 重命名列为中文
            column_mapping = {
                'entry_time': '建仓时间',
                'entry_price': '建仓价格',
                'base_price': '基准价格',
                'direction': '方向',
                'level': '级别',
                'target_pct': '目标(%)',
                'target_price': '目标价格',
                'leverage': '杠杆',
                'status': '状态',
                'result': '结果',
                'exit_time': '平仓时间',
                'exit_price': '平仓价格',
                'holding_hours': '持仓时长(小时)',
                'actual_pct': '实际涨跌(%)',
                'profit_pct': '盈亏(%)',
                'profit_amount': '盈亏金额',
                'capital_after': '余额',
                'invest_amount': '投入金额',
                'position_size': '仓位大小',
                'stop_loss_pct': '止损比例(%)',
                'stop_loss_price': '止损价格'
            }
            trades_df = trades_df.rename(columns=column_mapping)

            # 格式化日期列为 yyyy-mm-dd hh:mm:ss
            for col in ['建仓时间', '平仓时间']:
                if col in trades_df.columns:
                    trades_df[col] = pd.to_datetime(trades_df[col]).dt.strftime('%Y-%m-%d %H:%M:%S')
            if 'filled_time' in trades_df.columns:
                trades_df['filled_time'] = pd.to_datetime(trades_df['filled_time']).dt.strftime('%Y-%m-%d %H:%M:%S')

            if output_file is None:
                # 自动生成带时间戳的文件名
                from datetime import datetime
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                output_file = os.path.join(SCRIPT_DIR, f"eth_amplitude_trades_{timestamp}.csv")

            trades_df.to_csv(output_file, index=False, encoding='utf-8-sig')
            print(f"\n📁 交易信号已导出到: {output_file}")
            return output_file
        return None


def main():
    """主函数"""
    # 命令行参数解析
    parser = argparse.ArgumentParser(
        description='ETH振幅预测模型回测工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  # 从2025-01-01到2026-02-15
  python eth_amplitude_backtest.py --start 2025-01-01 --end 2026-02-15

  # 从2025-11-01到现在
  python eth_amplitude_backtest.py --start 2025-11-01

  # 默认（2025-11-01到现在）
  python eth_amplitude_backtest.py

  # 简洁模式（不显示详细日志）
  python eth_amplitude_backtest.py --start 2025-01-01 --quiet
        """
    )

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
    print("🔮 ETH振幅预测模型 - 命令行回测工具")
    print("=" * 80)
    print(f"📅 回测时间范围: {start_date} → {end_date if end_date else '现在'}")
    print(f"📊 显示模式: {'简洁' if args.quiet else '详细'}")
    print("=" * 80)

    # 创建预测器
    predictor = ETHAmplitudePredictor()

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

    # 分析交易
    stats = predictor.analyze_trades(verbose=not args.quiet)

    # 导出结果
    if stats and stats['total'] > 0:
        predictor.export_results(args.output)

    # 关闭数据库连接
    if predictor.db:
        predictor.db.close()

    # 打印总结
    print("\n" + "=" * 80)
    print("💡 模型总结")
    print("=" * 80)
    print("""
这个模型的核心思想：
1. ETH价格呈周期性振荡，振幅级别具有延续性
2. 大幅波动后需要冷却期（10小时）
3. 盘整期（4小时振幅<1.3%）确立基准价
4. 突破确认后（微幅4.8%，小幅5.6%），预测会达到目标振幅
5. 无法预测方向，但可以预测振幅大小

适用场景：
✅ 震荡市：振幅级别延续性强
❌ 单边市：振幅可能突然放大或缩小
""")


if __name__ == "__main__":
    main()