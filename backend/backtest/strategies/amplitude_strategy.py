"""AmplitudeStrategy — native Strategy subclass for the weekly amplitude model.

This is the **canonical** implementation that fully replaces AmplitudeV2Adapter.
The entire ETH/SOL weekly state machine lives in ``on_bar()`` as instance-level
state, so it works transparently with:

  - ``BacktestEngine``       (single symbol)
  - ``PortfolioEngine``      (multi-symbol, shared capital)
  - ``GridSearchOptimizer``  (param sweep)
  - ``WalkForwardOptimizer`` (train/test split)

State Machine
~~~~~~~~~~~~~
::

    ready → consolidating → monitoring ┐
                                       ├─ breakout → cooling → ready
                                       └─ timeout  → cooling → ready

Differences from engine_v2 Adapter
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
- Entry confirmation (5m) is handled by ``FiveMinBroker.try_fill()``
- TP/SL drill-down is handled by ``FiveMinBroker.check_exits()``
- Capital management is handled by ``BacktestEngine`` / ``Account``
- Weekly level query is done when cooling ends (same timing as runner.py)

Usage
~~~~~
::

    from backend.backtest.strategies.amplitude_strategy import AmplitudeStrategy
    from backend.backtest.core.engine import BacktestEngine
    from backend.backtest.core.account import Account
    from backend.backtest.brokers.fivemin_broker import FiveMinBroker
    from backend.backtest.feeds.postgres_feed import PostgresDataFeed

    feed   = PostgresDataFeed()
    feed5m = PostgresDataFeed(timeframe="5m")
    broker = FiveMinBroker(feed_5m=feed5m)

    result = BacktestEngine(
        feed     = feed,
        strategy = AmplitudeStrategy(
            symbol                  = "ETHUSDT",
            cooling_period_hours    = 20,
            consolidation_threshold = 1.5,
            weekly_lookback_days    = 7,
        ),
        broker   = broker,
        account  = Account(10_000.0),
    ).run("ETHUSDT", start, end)
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING

from ..core.bar import Bar
from ..core.order import Order
from ..core.strategy import Strategy, BacktestContext

if TYPE_CHECKING:
    from ..core.account import AccountView


# ---------------------------------------------------------------------------
# AmplitudeStrategy
# ---------------------------------------------------------------------------

class AmplitudeStrategy(Strategy):
    """Weekly amplitude model as a native Strategy.

    Parameters
    ----------
    symbol:
        Trading pair (used for weekly level DB query).
        Each strategy instance is symbol-specific.
    cooling_period_hours:
        Hours to wait after a trade before re-entering.
    consolidation_threshold:
        Max H-L amplitude % to qualify as consolidation.
    weekly_lookback_days:
        Days of historical daily candles used to compute weekly amplitude level.
    consolidation_hours:
        Number of consecutive 1h candles that must show consolidation.
    cycle_days:
        Max days to wait for a breakout before resetting (timeout).
    amplitude_levels:
        Override the level list (default: ETH_AMPLITUDE_LEVELS).
    verbose:
        Print state transitions (useful for debugging).
    """

    # ── State constants ────────────────────────────────────────────────
    _STATE_READY         = "ready"
    _STATE_CONSOLIDATING = "consolidating"
    _STATE_MONITORING    = "monitoring"
    _STATE_COOLING       = "cooling"

    def __init__(
        self,
        symbol:                  str   = "ETHUSDT",
        cooling_period_hours:    int   = 20,
        consolidation_threshold: float = 1.5,
        weekly_lookback_days:    int   = 7,
        consolidation_hours:     int   = 4,
        cycle_days:              int   = 15,
        amplitude_levels:        Optional[list] = None,
        verbose:                 bool  = False,
    ) -> None:
        from backend.strategies.eth_amplitude import ETH_AMPLITUDE_LEVELS, ETHAmplitudeStrategy
        from backend.strategies.btc_amplitude import AmplitudeLevel

        self._symbol = symbol.upper()
        self.cooling_period_hours    = cooling_period_hours
        self.consolidation_threshold = consolidation_threshold
        self.weekly_lookback_days    = weekly_lookback_days
        self.consolidation_hours     = consolidation_hours
        self.cycle_days              = cycle_days
        self._verbose                = verbose

        # Build the inner ETH strategy object (reuse level logic unchanged)
        self._inner = ETHAmplitudeStrategy(
            amplitude_levels        = amplitude_levels,
            cooling_period_hours    = cooling_period_hours,
            consolidation_hours     = consolidation_hours,
            consolidation_threshold = consolidation_threshold,
            cycle_days              = cycle_days,
            weekly_lookback_days    = weekly_lookback_days,
        )

        # State machine
        self._state:              str            = self._STATE_READY
        self._current_level_key:  str            = "micro"
        self._base_price:         Optional[float] = None
        self._base_bar_idx:       int            = 0
        self._cooling_start_idx:  int            = 0
        self._bar_idx:            int            = 0

        # Rolling window of recent 1h bars for consolidation check
        # (we only need the last consolidation_hours bars)
        self._recent_bars: list[Bar] = []

        # Weekly level cache: (date_str, level_key)
        self._weekly_cache: dict[str, str] = {}

        # DB feed for weekly high/low queries — injected lazily
        self._v2_feed = None

        # Signals detected but blocked because a position was already open
        # Each entry: {side, entry_time, entry_price, level, tag}
        self._blocked_signals: list[dict] = []

    # ------------------------------------------------------------------
    # Strategy interface — param_space
    # ------------------------------------------------------------------

    @classmethod
    def param_space(cls) -> dict[str, list]:
        """Parameter grid for GridSearchOptimizer / WalkForwardOptimizer."""
        return {
            "cooling_period_hours":    [5, 10, 15, 20, 24, 36, 48],
            "consolidation_threshold": [0.8, 1.0, 1.2, 1.5, 1.8, 2.0, 2.5],
            "weekly_lookback_days":    [7],
            # Uncomment to sweep additional params:
            # "consolidation_hours": [3, 4, 6],
            # "cycle_days":          [10, 15, 20],
        }

    @classmethod
    def from_coin_config(cls, symbol: str, **overrides) -> "AmplitudeStrategy":
        """Construct using per-symbol params from coins_extra.json.

        Falls back to class defaults if the symbol is not in the config file.

        Parameters
        ----------
        symbol:
            Trading pair, e.g. "ETHUSDT".
        **overrides:
            Any kwargs passed here override the config values, e.g.
            ``from_coin_config("ETHUSDT", cooling_period_hours=10)``.
        """
        try:
            from backend.backtest.engine_v2.coin_config import get_config
            cfg = get_config(symbol.upper())
            params = dict(
                symbol                  = symbol,
                cooling_period_hours    = cfg.cooling_period_hours,
                consolidation_threshold = cfg.consolidation_threshold,
                weekly_lookback_days    = cfg.weekly_lookback_days,
            )
        except Exception:
            # coin not in config or config unavailable — use class defaults
            params = dict(symbol=symbol)
        params.update(overrides)
        return cls(**params)


    # ------------------------------------------------------------------
    # Strategy interface — lifecycle hooks
    # ------------------------------------------------------------------

    def on_start(self, context: BacktestContext) -> None:
        """Reset state machine; pre-warm weekly level from backtest start date."""
        self._state             = self._STATE_READY
        self._current_level_key = "micro"
        self._base_price        = None
        self._base_bar_idx      = 0
        self._cooling_start_idx = 0
        self._bar_idx           = 0
        self._recent_bars       = []
        self._blocked_signals   = []
        # Pre-warm: query level at backtest start so first cycle uses correct level
        sym = context.symbol or self._symbol
        self._current_level_key = self._query_weekly_level(sym, context.start)

    @property
    def blocked_signals(self) -> list[dict]:
        """Breakout signals that were skipped due to an already-open position.

        Each entry is a dict with keys:
            side, entry_time, entry_price, level, tag
        """
        return list(self._blocked_signals)

    def on_end(self, context: BacktestContext) -> None:
        pass

    # ------------------------------------------------------------------
    # Strategy interface — on_bar
    # ------------------------------------------------------------------

    def on_bar(self, bar: Bar, account: "AccountView") -> list[Order]:
        """Advance the weekly amplitude state machine by one 1h bar.

        Returns a single Order when a breakout is detected, empty list otherwise.
        """
        idx = self._bar_idx
        self._bar_idx += 1

        # Maintain rolling window for consolidation check
        self._recent_bars.append(bar)
        if len(self._recent_bars) > self.consolidation_hours + 2:
            self._recent_bars.pop(0)

        current_price = bar.close

        # ── ready ─────────────────────────────────────────────────────
        # (same as runner: immediately transition to consolidating,
        #  no consolidation check on the very first bar of a new cycle)
        if self._state == self._STATE_READY:
            if self._verbose:
                lv = self._inner.level_map[self._current_level_key]
                print(f"  📅 新周期 {bar.timestamp.strftime('%m-%d %H:%M')} "
                      f"级别:{lv.name} 确认:{lv.confirm}% TP:{lv.target}%")
            self._state = self._STATE_CONSOLIDATING
            return []

        # ── consolidating ─────────────────────────────────────────────
        elif self._state == self._STATE_CONSOLIDATING:
            if self._check_consolidation_bars():
                self._base_price    = current_price
                self._base_bar_idx  = idx
                if self._verbose:
                    lv = self._inner.level_map[self._current_level_key]
                    print(f"  📍 基准价 {bar.timestamp.strftime('%m-%d %H:%M')} "
                          f"${current_price:,.2f} 级别:{lv.name}")
                self._state = self._STATE_MONITORING
            return []

        # ── monitoring ────────────────────────────────────────────────
        elif self._state == self._STATE_MONITORING:
            hours_since_base = idx - self._base_bar_idx
            change_pct = self._inner.breakout_pct(current_price, self._base_price)
            lv = self._inner.level_map[self._current_level_key]

            if self._inner.should_enter_long(change_pct, self._current_level_key):
                tp, sl = self._inner.calculate_tp_sl(
                    current_price, "long", self._current_level_key)
                if self._verbose:
                    print(f"  🚀 向上突破 {bar.timestamp.strftime('%m-%d %H:%M')} "
                          f"${current_price:,.0f} +{change_pct:.2f}%")
                self._state           = self._STATE_COOLING
                self._cooling_start_idx = idx
                self._base_price      = None
                return [Order(
                    symbol      = bar.symbol,
                    side        = "long",
                    order_type  = "market",
                    size_pct    = lv.invest_ratio,
                    leverage    = lv.leverage,
                    take_profit = tp,
                    stop_loss   = sl,
                    tag         = f"amp:{self._current_level_key}",
                )]

            elif self._inner.should_enter_short(change_pct, self._current_level_key):
                tp, sl = self._inner.calculate_tp_sl(
                    current_price, "short", self._current_level_key)
                if self._verbose:
                    print(f"  🔻 向下突破 {bar.timestamp.strftime('%m-%d %H:%M')} "
                          f"${current_price:,.0f} {change_pct:.2f}%")
                self._state           = self._STATE_COOLING
                self._cooling_start_idx = idx
                self._base_price      = None
                return [Order(
                    symbol      = bar.symbol,
                    side        = "short",
                    order_type  = "market",
                    size_pct    = lv.invest_ratio,
                    leverage    = lv.leverage,
                    take_profit = tp,
                    stop_loss   = sl,
                    tag         = f"amp:{self._current_level_key}",
                )]

            elif hours_since_base > self.cycle_days * 24:
                # Timeout — start cooling, recalculate level after cooldown
                if self._verbose:
                    print(f"  ⏰ 监控超时 {bar.timestamp.strftime('%m-%d %H:%M')} 进入冷却")
                self._state           = self._STATE_COOLING
                self._cooling_start_idx = idx
                self._base_price      = None
            return []

        # ── cooling ───────────────────────────────────────────────────
        elif self._state == self._STATE_COOLING:
            if idx - self._cooling_start_idx >= self.cooling_period_hours:
                # Recalculate weekly amplitude level
                self._current_level_key = self._query_weekly_level(
                    bar.symbol, bar.timestamp)
                if self._verbose:
                    lv = self._inner.level_map[self._current_level_key]
                    print(f"  🔄 冷却结束 {bar.timestamp.strftime('%m-%d %H:%M')} "
                          f"新级别:{lv.name}")
                self._state = self._STATE_READY
            return []

        return []

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _check_consolidation_bars(self) -> bool:
        """Check if the rolling recent_bars window forms a consolidation."""
        from backend.strategies.btc_amplitude import Candle
        from datetime import timezone as _tz

        if len(self._recent_bars) < self.consolidation_hours:
            return False
        window = self._recent_bars[-self.consolidation_hours:]
        # Convert Bar → Candle-like namedtuple for ETHAmplitudeStrategy.check_consolidation
        candle_likes = [
            _BarAsCandle(b.high, b.low)
            for b in window
        ]
        w_high = max(c.high for c in candle_likes)
        w_low  = min(c.low  for c in candle_likes)
        if w_low <= 0:
            return False
        w_amp = (w_high - w_low) / w_low * 100
        return w_amp < self.consolidation_threshold

    def _query_weekly_level(self, symbol: str, dt: datetime) -> str:
        """Query previous-N-day high/low from DB and map to level key.

        Caches results per calendar date to avoid redundant DB queries.
        Falls back to "micro" if DB is unavailable.
        """
        date_key = dt.strftime("%Y-%m-%d")
        if date_key in self._weekly_cache:
            return self._weekly_cache[date_key]

        try:
            feed = self._get_v2_feed()
            result = feed.load_weekly_high_low(
                symbol, dt, lookback_days=self.weekly_lookback_days)
            if result:
                weekly_high, weekly_low = result
                level = self._inner.determine_weekly_level(weekly_high, weekly_low)
            else:
                level = "micro"
        except Exception:
            level = "micro"

        self._weekly_cache[date_key] = level
        return level

    def _get_v2_feed(self):
        """Lazy-init the engine_v2 DataFeed for weekly level queries."""
        if self._v2_feed is None:
            from backend.data.postgres import get_postgres_db
            from backend.backtest.engine_v2.data_feed import DataFeed
            db = get_postgres_db()
            db.connect()
            self._v2_feed = DataFeed(db)
        return self._v2_feed

    def set_initial_weekly_level(self, symbol: str, dt: datetime) -> None:
        """Pre-warm the weekly level at backtest start.

        Call this before the first on_bar(), or let on_start() handle it
        by setting up via BacktestEngine's pre-run hook.
        """
        self._current_level_key = self._query_weekly_level(symbol, dt)


# ---------------------------------------------------------------------------
# Minimal struct for consolidation check (avoids Candle import dep)
# ---------------------------------------------------------------------------

class _BarAsCandle:
    """Minimal Candle-like object for consolidation checks."""
    __slots__ = ("high", "low")
    def __init__(self, high: float, low: float):
        self.high = high
        self.low  = low
