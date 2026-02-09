"""Risk filters for backtest strategies.

Extracted from surgeshort.py - pre-trade risk checks that can be
optionally enabled to filter out risky entries.

Each filter returns a dict with:
- should_trade: bool - whether to proceed with the trade
- reason: str - explanation if filtered
- Additional metrics specific to the filter
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional, Any

import psycopg2


@dataclass
class FilterResult:
    """Result from a risk filter check."""
    should_trade: bool
    reason: str = ""
    metrics: dict | None = None


class RiskFilterConfig:
    """Configuration for risk filters.
    
    Attributes:
        enable_premium_24h_filter: Check 24h premium index change
        premium_24h_drop_threshold: Premium drop threshold (default: -40%)
        enable_entry_gain_filter: Check price gain at entry time
        entry_gain_max_pct: Max allowed gain % at entry (default: 9.04%)
        entry_gain_min_pct: Min allowed gain % at entry (default: -3.0%)
        enable_cvd_new_low_filter: Check if CVD is at 24h low
        cvd_lookback_hours: CVD lookback window in hours (default: 24)
        enable_premium_realtime_filter: Check realtime premium (basis rate)
        premium_min_threshold: Premium lower bound (default: -0.003 = -0.3%)
        enable_buy_acceleration_filter: Check buy volume acceleration
        buy_accel_danger_ranges: Danger ranges for buy acceleration
        enable_consecutive_buy_ratio_filter: Check consecutive buy ratio
        consecutive_buy_ratio_hours: How many consecutive hours (default: 3)
        consecutive_buy_ratio_threshold: Volume ratio threshold (default: 2.5)
        enable_buy_sell_ratio_filter: Check buy/sell volume ratio
        buy_sell_ratio_danger_ranges: Danger ranges for buy/sell ratio
        enable_intraday_buy_ratio_filter: Check intraday buy surge ratio
        intraday_buy_ratio_danger_ranges: Danger ranges for intraday buy ratio
    """
    
    def __init__(
        self,
        enable_premium_24h_filter: bool = True,
        premium_24h_drop_threshold: float = -40.0,
        enable_entry_gain_filter: bool = True,
        entry_gain_max_pct: float = 9.04,
        entry_gain_min_pct: float = -3.0,
        enable_cvd_new_low_filter: bool = False,
        cvd_lookback_hours: int = 24,
        enable_premium_realtime_filter: bool = False,
        premium_min_threshold: float = -0.003,
        enable_buy_acceleration_filter: bool = False,
        buy_accel_danger_ranges: list[tuple[float, float]] | None = None,
        enable_consecutive_buy_ratio_filter: bool = False,
        consecutive_buy_ratio_hours: int = 3,
        consecutive_buy_ratio_threshold: float = 2.5,
        enable_buy_sell_ratio_filter: bool = True,
        buy_sell_ratio_danger_ranges: list[tuple[float, float]] | None = None,
        enable_intraday_buy_ratio_filter: bool = False,
        intraday_buy_ratio_danger_ranges: list[tuple[float, float]] | None = None,
    ):
        self.enable_premium_24h_filter = enable_premium_24h_filter
        self.premium_24h_drop_threshold = premium_24h_drop_threshold
        self.enable_entry_gain_filter = enable_entry_gain_filter
        self.entry_gain_max_pct = entry_gain_max_pct
        self.entry_gain_min_pct = entry_gain_min_pct
        self.enable_cvd_new_low_filter = enable_cvd_new_low_filter
        self.cvd_lookback_hours = cvd_lookback_hours
        self.enable_premium_realtime_filter = enable_premium_realtime_filter
        self.premium_min_threshold = premium_min_threshold
        self.enable_buy_acceleration_filter = enable_buy_acceleration_filter
        self.buy_accel_danger_ranges = buy_accel_danger_ranges or [
            (-0.05, -0.042),
            (0.118, 0.12),
            (0.0117, 0.03),
            (0.2, 0.99),
        ]
        self.enable_consecutive_buy_ratio_filter = enable_consecutive_buy_ratio_filter
        self.consecutive_buy_ratio_hours = consecutive_buy_ratio_hours
        self.consecutive_buy_ratio_threshold = consecutive_buy_ratio_threshold
        self.enable_buy_sell_ratio_filter = enable_buy_sell_ratio_filter
        self.buy_sell_ratio_danger_ranges = buy_sell_ratio_danger_ranges or [
            (0.94, 1.12),
        ]
        self.enable_intraday_buy_ratio_filter = enable_intraday_buy_ratio_filter
        self.intraday_buy_ratio_danger_ranges = intraday_buy_ratio_danger_ranges or [
            (2.78, 3.71),
            (25, 29),
        ]


class RiskFilters:
    """Collection of risk filters for pre-trade checks.
    
    Usage:
        filters = RiskFilters(conn, config)
        result = filters.check_all(symbol, entry_datetime, entry_price)
        if not result.should_trade:
            print(f"Filtered: {result.reason}")
    """
    
    def __init__(self, conn: Any, config: Optional[RiskFilterConfig] = None):
        """Initialize risk filters.
        
        Args:
            conn: psycopg2 database connection
            config: Filter configuration (uses defaults if None)
        """
        self.conn = conn
        self.config = config or RiskFilterConfig()

    def check_all(
        self, 
        symbol: str, 
        entry_datetime: datetime,
        entry_price: Optional[Decimal] = None,
        signal_price: Optional[Decimal] = None,
    ) -> FilterResult:
        """Run all enabled filters.
        
        Args:
            symbol: Trading pair symbol
            entry_datetime: Proposed entry time
            entry_price: Current price at entry
            signal_price: Price when signal was generated
            
        Returns:
            FilterResult with combined result
        """
        all_metrics: dict = {}
        
        # 1. Premium 24h change filter
        if self.config.enable_premium_24h_filter:
            result = self.check_premium_24h_change(symbol, entry_datetime)
            all_metrics.update(result.metrics or {})
            if not result.should_trade:
                return FilterResult(
                    should_trade=False,
                    reason=result.reason,
                    metrics=all_metrics
                )
        
        # 2. Entry gain filter (price increase since signal)
        if self.config.enable_entry_gain_filter and entry_price and signal_price:
            result = self.check_entry_gain(
                symbol, entry_price, signal_price, entry_datetime
            )
            all_metrics.update(result.metrics or {})
            if not result.should_trade:
                return FilterResult(
                    should_trade=False,
                    reason=result.reason,
                    metrics=all_metrics
                )
        
        # 3. CVD new low filter
        if self.config.enable_cvd_new_low_filter:
            result = self.check_cvd_new_low(symbol, entry_datetime)
            all_metrics.update(result.metrics or {})
            if not result.should_trade:
                return FilterResult(
                    should_trade=False,
                    reason=result.reason,
                    metrics=all_metrics
                )

        # 4. Realtime premium (basis rate) filter
        if self.config.enable_premium_realtime_filter:
            result = self.check_premium_realtime(symbol, entry_datetime)
            all_metrics.update(result.metrics or {})
            if not result.should_trade:
                return FilterResult(
                    should_trade=False,
                    reason=result.reason,
                    metrics=all_metrics
                )

        # 5. Buy acceleration filter
        if self.config.enable_buy_acceleration_filter:
            result = self.check_buy_acceleration(symbol, entry_datetime)
            all_metrics.update(result.metrics or {})
            if not result.should_trade:
                return FilterResult(
                    should_trade=False,
                    reason=result.reason,
                    metrics=all_metrics
                )

        # 6. Consecutive buy ratio filter
        if self.config.enable_consecutive_buy_ratio_filter:
            result = self.check_consecutive_buy_ratio(symbol, entry_datetime)
            all_metrics.update(result.metrics or {})
            if not result.should_trade:
                return FilterResult(
                    should_trade=False,
                    reason=result.reason,
                    metrics=all_metrics
                )

        # 7. Buy/sell volume ratio filter
        if self.config.enable_buy_sell_ratio_filter:
            result = self.check_buy_sell_ratio(symbol, entry_datetime)
            all_metrics.update(result.metrics or {})
            if not result.should_trade:
                return FilterResult(
                    should_trade=False,
                    reason=result.reason,
                    metrics=all_metrics
                )

        # 8. Entry gain range filter (also check min)
        if self.config.enable_entry_gain_filter and entry_price and signal_price:
            gain_pct = float((entry_price - signal_price) / signal_price * 100)
            if gain_pct < self.config.entry_gain_min_pct:
                return FilterResult(
                    should_trade=False,
                    reason=(
                        f"Price dropped {gain_pct:.2f}% since signal "
                        f"(min allowed: {self.config.entry_gain_min_pct}%)"
                    ),
                    metrics={**all_metrics, "entry_gain_pct": gain_pct},
                )

        return FilterResult(
            should_trade=True,
            reason="",
            metrics=all_metrics
        )

    def check_premium_24h_change(
        self, 
        symbol: str, 
        entry_datetime: datetime
    ) -> FilterResult:
        """Check 24-hour premium index change.
        
        Premium index = (futures price - spot price) / spot price
        
        If premium dropped significantly in 24h, it indicates:
        - Heavy shorting pressure already exists
        - Shorting now may catch a reversal
        
        Args:
            symbol: Trading pair symbol
            entry_datetime: Entry time to check
            
        Returns:
            FilterResult with premium_24h_change metric
        """
        try:
            entry_ts = int(entry_datetime.timestamp() * 1000)
            ts_24h_ago = entry_ts - 86400000  # 24h in ms
            
            with self.conn.cursor() as cur:
                # Query premium at entry time
                cur.execute("""
                    SELECT close
                    FROM premium_index_history
                    WHERE symbol = %s
                      AND interval = '1h'
                      AND open_time >= %s
                      AND open_time <= %s
                    ORDER BY open_time DESC
                    LIMIT 1
                """, [symbol, entry_ts - 3600000, entry_ts])
                entry_row = cur.fetchone()
                
                if not entry_row:
                    return FilterResult(
                        should_trade=True,
                        reason="No premium data at entry",
                        metrics={"premium_24h_change": None}
                    )
                
                entry_premium = float(entry_row[0])
                
                # Query premium 24h ago
                cur.execute("""
                    SELECT close
                    FROM premium_index_history
                    WHERE symbol = %s
                      AND interval = '1h'
                      AND open_time >= %s
                      AND open_time <= %s
                    ORDER BY ABS(open_time - %s) ASC
                    LIMIT 1
                """, [symbol, ts_24h_ago - 3600000, ts_24h_ago + 3600000, ts_24h_ago])
                row_24h = cur.fetchone()
                
                if not row_24h:
                    return FilterResult(
                        should_trade=True,
                        reason="No premium data 24h ago",
                        metrics={"premium_24h_change": None}
                    )
                
                premium_24h_ago = float(row_24h[0])
            
            # Avoid division by zero
            if abs(premium_24h_ago) < 1e-10:
                return FilterResult(
                    should_trade=True,
                    reason="Premium 24h ago near zero",
                    metrics={"premium_24h_change": None}
                )
            
            # Calculate 24h change percentage
            change_pct = ((entry_premium - premium_24h_ago) / abs(premium_24h_ago)) * 100
            
            metrics = {
                "premium_24h_change": change_pct,
                "premium_entry": entry_premium,
                "premium_24h_ago": premium_24h_ago,
            }
            
            # Check threshold
            if change_pct < self.config.premium_24h_drop_threshold:
                return FilterResult(
                    should_trade=False,
                    reason=(
                        f"Premium dropped {change_pct:.2f}% in 24h "
                        f"(threshold: {self.config.premium_24h_drop_threshold}%)"
                    ),
                    metrics=metrics
                )
            
            return FilterResult(
                should_trade=True,
                reason="",
                metrics=metrics
            )
            
        except Exception as e:
            return FilterResult(
                should_trade=True,  # Fail open
                reason=f"Premium check error: {e}",
                metrics={"premium_24h_change": None}
            )

    def check_entry_gain(
        self,
        symbol: str,
        entry_price: Decimal,
        signal_price: Decimal,
        entry_datetime: datetime,
    ) -> FilterResult:
        """Check if price has risen too much since signal.
        
        For SHORT strategy: if price already increased significantly
        since the signal, we may be catching a falling knife.
        
        Args:
            symbol: Trading pair symbol
            entry_price: Current entry price
            signal_price: Price when signal was generated
            entry_datetime: Entry time
            
        Returns:
            FilterResult with entry_gain_pct metric
        """
        try:
            if signal_price <= 0:
                return FilterResult(
                    should_trade=True,
                    reason="Invalid signal price",
                    metrics={"entry_gain_pct": None}
                )
            
            # Calculate gain since signal
            gain_pct = float((entry_price - signal_price) / signal_price * 100)
            
            metrics = {
                "entry_gain_pct": gain_pct,
                "entry_price": float(entry_price),
                "signal_price": float(signal_price),
            }
            
            # For SHORT: reject if price already went up too much
            if gain_pct > self.config.entry_gain_max_pct:
                return FilterResult(
                    should_trade=False,
                    reason=(
                        f"Price already up {gain_pct:.2f}% since signal "
                        f"(max allowed: {self.config.entry_gain_max_pct}%)"
                    ),
                    metrics=metrics
                )
            
            return FilterResult(
                should_trade=True,
                reason="",
                metrics=metrics
            )
            
        except Exception as e:
            return FilterResult(
                should_trade=True,
                reason=f"Entry gain check error: {e}",
                metrics={"entry_gain_pct": None}
            )

    def check_cvd_new_low(
        self,
        symbol: str,
        entry_datetime: datetime,
    ) -> FilterResult:
        """Check if CVD (Cumulative Volume Delta) is at 24h low.
        
        CVD = Σ(active_buy_volume - active_sell_volume) over the lookback window.
        If CVD at entry <= minimum CVD in the lookback window → reject.
        
        CVD at new low indicates panic selling exhaustion and high reversal risk.
        """
        try:
            entry_ts = int(entry_datetime.timestamp() * 1000)
            lookback_ms = self.config.cvd_lookback_hours * 3600 * 1000
            start_ts = entry_ts - lookback_ms
            
            table_name = f"K1h{symbol.upper()}"
            
            with self.conn.cursor() as cur:
                cur.execute(f'''
                    SELECT open_time, volume, active_buy_volume
                    FROM "{table_name}"
                    WHERE open_time >= %s AND open_time <= %s
                    ORDER BY open_time ASC
                ''', [start_ts, entry_ts])
                rows = cur.fetchall()
            
            if not rows or len(rows) < 2:
                return FilterResult(
                    should_trade=True,
                    reason="CVD data insufficient",
                    metrics={"cvd_is_new_low": None}
                )
            
            # Calculate cumulative volume delta
            cvd_values = []
            cumulative = 0.0
            for row in rows:
                volume = float(row[1])
                buy_vol = float(row[2])
                sell_vol = volume - buy_vol
                delta = buy_vol - sell_vol
                cumulative += delta
                cvd_values.append(cumulative)
            
            cvd_current = cvd_values[-1]
            cvd_min = min(cvd_values)
            is_new_low = cvd_current <= cvd_min
            
            metrics = {
                "cvd_current": cvd_current,
                "cvd_min_24h": cvd_min,
                "cvd_is_new_low": is_new_low,
            }
            
            if is_new_low:
                return FilterResult(
                    should_trade=False,
                    reason=(
                        f"CVD at new low (current: {cvd_current:.0f}, "
                        f"24h min: {cvd_min:.0f}) - panic selling exhaustion"
                    ),
                    metrics=metrics,
                )
            
            return FilterResult(should_trade=True, reason="", metrics=metrics)
        
        except Exception as e:
            return FilterResult(
                should_trade=True,
                reason=f"CVD check error: {e}",
                metrics={"cvd_is_new_low": None},
            )

    def check_premium_realtime(
        self,
        symbol: str,
        entry_datetime: datetime,
    ) -> FilterResult:
        """Check realtime premium (basis rate) at entry.
        
        Premium = (futures - spot) / spot.
        If premium < threshold (e.g. -0.3%), shorting costs are too high.
        """
        try:
            entry_ts = int(entry_datetime.timestamp() * 1000)
            
            with self.conn.cursor() as cur:
                cur.execute("""
                    SELECT close
                    FROM premium_index_history
                    WHERE symbol = %s
                      AND interval = '1h'
                      AND open_time >= %s
                      AND open_time <= %s
                    ORDER BY open_time DESC
                    LIMIT 1
                """, [symbol, entry_ts - 86400000, entry_ts])
                row = cur.fetchone()
            
            if not row:
                return FilterResult(
                    should_trade=True,
                    reason="No premium data",
                    metrics={"premium_realtime": None},
                )
            
            premium = float(row[0])
            metrics = {"premium_realtime": premium}
            
            if premium < self.config.premium_min_threshold:
                return FilterResult(
                    should_trade=False,
                    reason=(
                        f"Premium {premium*100:.2f}% < "
                        f"{self.config.premium_min_threshold*100:.1f}% - "
                        f"negative basis too large"
                    ),
                    metrics=metrics,
                )
            
            return FilterResult(should_trade=True, reason="", metrics=metrics)
        
        except Exception as e:
            return FilterResult(
                should_trade=True,
                reason=f"Premium realtime check error: {e}",
                metrics={"premium_realtime": None},
            )

    def check_buy_acceleration(
        self,
        symbol: str,
        entry_datetime: datetime,
    ) -> FilterResult:
        """Check buy volume acceleration.
        
        Acceleration = avg buy/sell ratio of last 6h - avg buy/sell ratio of prior 18h.
        If in danger range → reject.
        """
        try:
            entry_ts = int(entry_datetime.timestamp() * 1000)
            start_ts = entry_ts - 24 * 3600 * 1000  # 24h ago
            table_name = f"K1h{symbol.upper()}"
            
            with self.conn.cursor() as cur:
                cur.execute(f'''
                    SELECT open_time, volume, active_buy_volume
                    FROM "{table_name}"
                    WHERE open_time >= %s AND open_time < %s
                    ORDER BY open_time ASC
                ''', [start_ts, entry_ts])
                rows = cur.fetchall()
            
            if not rows or len(rows) < 12:
                return FilterResult(
                    should_trade=True,
                    reason="Not enough data for buy acceleration",
                    metrics={"buy_acceleration": None},
                )
            
            # Calculate buy/sell ratio for each hour
            ratios = []
            for row in rows:
                vol = float(row[1])
                buy = float(row[2])
                sell = vol - buy
                ratios.append(buy / (sell + 1e-10))
            
            # Last 6h vs first 18h
            last_6 = ratios[-6:] if len(ratios) >= 6 else ratios
            first_18 = ratios[:-6] if len(ratios) > 6 else ratios[:len(ratios) // 2]
            
            accel = (sum(last_6) / len(last_6)) - (sum(first_18) / len(first_18))
            metrics = {"buy_acceleration": accel}
            
            for lo, hi in self.config.buy_accel_danger_ranges:
                if lo <= accel <= hi:
                    return FilterResult(
                        should_trade=False,
                        reason=(
                            f"Buy acceleration {accel:.4f} in danger range "
                            f"[{lo}, {hi}]"
                        ),
                        metrics=metrics,
                    )
            
            return FilterResult(should_trade=True, reason="", metrics=metrics)
        
        except Exception as e:
            return FilterResult(
                should_trade=True,
                reason=f"Buy acceleration check error: {e}",
                metrics={"buy_acceleration": None},
            )

    def check_consecutive_buy_ratio(
        self,
        symbol: str,
        entry_datetime: datetime,
    ) -> FilterResult:
        """Check consecutive hours of buy volume surge.
        
        If N consecutive hours have buy volume > threshold × previous hour → reject.
        Sustained buying pressure indicates a real breakout, dangerous for shorts.
        """
        try:
            entry_ts = int(entry_datetime.timestamp() * 1000)
            start_ts = entry_ts - 12 * 3600 * 1000  # 12h lookback
            table_name = f"K1h{symbol.upper()}"
            threshold = self.config.consecutive_buy_ratio_threshold
            required_consecutive = self.config.consecutive_buy_ratio_hours
            
            with self.conn.cursor() as cur:
                cur.execute(f'''
                    SELECT open_time, active_buy_volume
                    FROM "{table_name}"
                    WHERE open_time >= %s AND open_time < %s
                    ORDER BY open_time ASC
                ''', [start_ts, entry_ts])
                rows = cur.fetchall()
            
            if not rows or len(rows) < required_consecutive + 1:
                return FilterResult(
                    should_trade=True,
                    reason="Not enough data for consecutive buy check",
                    metrics={"max_consecutive_buy": 0},
                )
            
            # Calculate hour-over-hour buy ratios
            buy_vols = [float(r[1]) for r in rows]
            max_consecutive = 0
            current_run = 0
            
            for i in range(1, len(buy_vols)):
                if buy_vols[i - 1] > 0 and buy_vols[i] / buy_vols[i - 1] > threshold:
                    current_run += 1
                    max_consecutive = max(max_consecutive, current_run)
                else:
                    current_run = 0
            
            metrics = {"max_consecutive_buy": max_consecutive}
            
            if max_consecutive >= required_consecutive:
                return FilterResult(
                    should_trade=False,
                    reason=(
                        f"Consecutive {max_consecutive}h buy surge > "
                        f"{threshold}x (required: {required_consecutive}h) - "
                        f"sustained breakout risk"
                    ),
                    metrics=metrics,
                )
            
            return FilterResult(should_trade=True, reason="", metrics=metrics)
        
        except Exception as e:
            return FilterResult(
                should_trade=True,
                reason=f"Consecutive buy check error: {e}",
                metrics={"max_consecutive_buy": 0},
            )

    def check_buy_sell_ratio(
        self,
        symbol: str,
        entry_datetime: datetime,
    ) -> FilterResult:
        """Check buy/sell volume ratio in the 12h before entry.
        
        Calculates max hour-over-hour buy ratio and sell ratio,
        then checks if their ratio falls in danger ranges.
        """
        try:
            entry_ts = int(entry_datetime.timestamp() * 1000)
            start_ts = entry_ts - 12 * 3600 * 1000
            table_name = f"K1h{symbol.upper()}"
            
            with self.conn.cursor() as cur:
                cur.execute(f'''
                    SELECT open_time, volume, active_buy_volume
                    FROM "{table_name}"
                    WHERE open_time >= %s AND open_time < %s
                    ORDER BY open_time ASC
                ''', [start_ts, entry_ts])
                rows = cur.fetchall()
            
            if not rows or len(rows) < 2:
                return FilterResult(
                    should_trade=True,
                    reason="Not enough data for buy/sell ratio",
                    metrics={"buy_sell_ratio": None},
                )
            
            # Calculate max hour-over-hour ratios for buy and sell
            max_buy_ratio = 0.0
            max_sell_ratio = 0.0
            
            for i in range(1, len(rows)):
                prev_vol, prev_buy = float(rows[i - 1][1]), float(rows[i - 1][2])
                curr_vol, curr_buy = float(rows[i][1]), float(rows[i][2])
                prev_sell = prev_vol - prev_buy
                curr_sell = curr_vol - curr_buy
                
                if prev_buy > 0:
                    max_buy_ratio = max(max_buy_ratio, curr_buy / prev_buy)
                if prev_sell > 0:
                    max_sell_ratio = max(max_sell_ratio, curr_sell / prev_sell)
            
            bs_ratio = max_buy_ratio / max_sell_ratio if max_sell_ratio > 0 else 0.0
            metrics = {
                "buy_sell_ratio": bs_ratio,
                "intraday_buy_ratio": max_buy_ratio,
                "intraday_sell_ratio": max_sell_ratio,
            }
            
            for lo, hi in self.config.buy_sell_ratio_danger_ranges:
                if lo <= bs_ratio <= hi:
                    return FilterResult(
                        should_trade=False,
                        reason=(
                            f"Buy/sell ratio {bs_ratio:.3f} in danger range "
                            f"[{lo}, {hi}] - ambiguous direction"
                        ),
                        metrics=metrics,
                    )
            
            # Also check intraday buy ratio danger ranges
            if self.config.enable_intraday_buy_ratio_filter:
                for lo, hi in self.config.intraday_buy_ratio_danger_ranges:
                    if lo <= max_buy_ratio <= hi:
                        return FilterResult(
                            should_trade=False,
                            reason=(
                                f"Intraday buy ratio {max_buy_ratio:.2f}x in "
                                f"danger range [{lo}, {hi}]"
                            ),
                            metrics=metrics,
                        )
            
            return FilterResult(should_trade=True, reason="", metrics=metrics)
        
        except Exception as e:
            return FilterResult(
                should_trade=True,
                reason=f"Buy/sell ratio check error: {e}",
                metrics={"buy_sell_ratio": None},
            )


def get_table_name(symbol: str, timeframe: str) -> str:
    """Generate PostgreSQL table name for kline data.
    
    Args:
        symbol: Trading pair (e.g., "BTCUSDT")
        timeframe: Candle timeframe (e.g., "1h", "5m")
        
    Returns:
        Table name (e.g., "KBTCUSDT_1h")
    """
    return f"K{symbol}_{timeframe}"
