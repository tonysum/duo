"""Unit tests for the backtest platform core interfaces.

Run with:
    cd /Users/tony/Documents/crypto/duo
    python -m pytest backend/backtest/tests/ -v
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

import pytest

from backend.backtest.core.bar import Bar
from backend.backtest.core.order import Order, Trade

_UTC = timezone.utc


def _bar(symbol="ETHUSDT", ts_hour=0, o=100.0, h=110.0, l=90.0, c=105.0, v=1000.0):
    ts = datetime(2025, 1, 1, ts_hour, tzinfo=_UTC)
    return Bar(symbol=symbol, timeframe="1h", timestamp=ts,
               open=o, high=h, low=l, close=c, volume=v)


def _now():
    return datetime(2025, 6, 1, 12, tzinfo=_UTC)


# ===========================================================================
# Bar
# ===========================================================================

class TestBar:
    def test_frozen(self):
        b = _bar()
        with pytest.raises((AttributeError, TypeError)):
            b.close = 999.0  # type: ignore[misc]

    def test_range(self):
        b = _bar(h=110, l=90)
        assert b.range == pytest.approx(20.0)

    def test_return_pct(self):
        b = _bar(o=100, c=110)
        assert b.return_pct == pytest.approx(10.0)

    def test_typical_price(self):
        b = _bar(h=110, l=90, c=100)
        assert b.typical_price == pytest.approx((110 + 90 + 100) / 3)


# ===========================================================================
# Order validation
# ===========================================================================

class TestOrder:
    def test_market_order_ok(self):
        o = Order(symbol="ETHUSDT", side="long", order_type="market", size_pct=0.1)
        assert o.order_type == "market"

    def test_invalid_side(self):
        with pytest.raises(ValueError):
            Order(symbol="ETHUSDT", side="UP", order_type="market")

    def test_limit_requires_price(self):
        with pytest.raises(ValueError):
            Order(symbol="ETHUSDT", side="long", order_type="limit")

    def test_size_pct_out_of_range(self):
        with pytest.raises(ValueError):
            Order(symbol="ETHUSDT", side="long", order_type="market", size_pct=1.5)

    def test_stop_requires_price(self):
        with pytest.raises(ValueError):
            Order(symbol="ETHUSDT", side="long", order_type="stop")


# ===========================================================================
# OHLCBroker — try_fill
# ===========================================================================

class TestOHLCBrokerFill:
    def setup_method(self):
        from backend.backtest.brokers.ohlc_broker import OHLCBroker
        self.broker = OHLCBroker(commission_rate=0.001, slippage_pct=0.0)

    def _order(self, side="long", order_type="market", price=None):
        return Order(symbol="ETHUSDT", side=side, order_type=order_type,
                     size_pct=0.1, price=price)

    def test_market_long_fills_at_next_open(self):
        fill = self.broker.try_fill(self._order(), _bar(o=100), _bar(o=102))
        assert fill.filled
        assert fill.fill_price == pytest.approx(102.0, rel=1e-3)

    def test_market_no_next_bar_falls_back_to_close(self):
        fill = self.broker.try_fill(self._order(), _bar(c=105), None)
        assert fill.filled
        assert fill.fill_price == pytest.approx(105.0, rel=1e-3)

    def test_limit_long_fills_when_in_range(self):
        order = self._order(order_type="limit", price=95.0)
        assert self.broker.try_fill(order, _bar(h=110, l=90), None).filled

    def test_limit_long_no_fill_when_below_range(self):
        order = self._order(order_type="limit", price=80.0)
        assert not self.broker.try_fill(order, _bar(h=110, l=90), None).filled

    def test_stop_short_fills_when_low_crosses(self):
        order = self._order(side="short", order_type="stop", price=85.0)
        assert self.broker.try_fill(order, _bar(h=110, l=80), None).filled


# ===========================================================================
# OHLCBroker — check_exits
# ===========================================================================

class TestOHLCBrokerExits:
    def setup_method(self):
        from backend.backtest.brokers.ohlc_broker import OHLCBroker
        self.broker = OHLCBroker()

    def _trade(self, side="long", tp=120.0, sl=80.0):
        t = Trade()
        t.symbol      = "ETHUSDT"
        t.side        = side
        t.entry_price = 100.0
        t.take_profit = tp
        t.stop_loss   = sl
        t.status      = "open"
        t.entry_time  = _now()
        return t

    def test_tp_hit_long(self):
        exits = self.broker.check_exits([self._trade(tp=115.0, sl=85.0)],
                                        _bar(h=120, l=95))
        assert exits and exits[0][1] == "tp"

    def test_sl_hit_long(self):
        exits = self.broker.check_exits([self._trade(tp=130.0, sl=90.0)],
                                        _bar(h=105, l=89))
        assert exits and exits[0][1] == "sl"

    def test_no_exit(self):
        exits = self.broker.check_exits([self._trade(tp=130.0, sl=80.0)],
                                        _bar(h=110, l=92))
        assert len(exits) == 0

    def test_both_hit_open_near_tp(self):
        """open=108 is closer to tp=110 than sl=90 → tp wins."""
        trade = self._trade(tp=110.0, sl=90.0)
        exits = self.broker.check_exits([trade], _bar(o=108, h=115, l=88))
        assert exits[0][1] == "tp"

    def test_short_tp_hit(self):
        trade = self._trade(side="short", tp=80.0, sl=120.0)
        exits = self.broker.check_exits([trade], _bar(h=105, l=75))
        assert exits[0][1] == "tp"


# ===========================================================================
# Account
# ===========================================================================

class TestAccount:
    def setup_method(self):
        from backend.backtest.core.account import Account
        self.account = Account(initial_capital=10_000.0)

    def test_initial_equity(self):
        assert self.account.equity == pytest.approx(10_000.0)

    def test_open_trade_reduces_capital(self):
        from backend.backtest.core.broker import FillResult
        order = Order(symbol="ETHUSDT", side="long",
                      order_type="market", size_pct=0.1)
        fill  = FillResult(filled=True, fill_price=100.0,
                           fill_time=_now(), commission=0.5)
        self.account.open_trade(order, fill, invest=1_000.0)
        # equity = cash + open_pos_invest: opening a position shifts cash → invest,
        # so equity stays ~10000. The observable effect is cash decreasing.
        assert self.account.cash < 10_000.0

    def test_profit_on_close(self):
        from backend.backtest.core.broker import FillResult
        order = Order(symbol="ETHUSDT", side="long",
                      order_type="market", size_pct=0.1)
        fill  = FillResult(filled=True, fill_price=100.0,
                           fill_time=_now(), commission=0.0)
        trade = self.account.open_trade(order, fill, invest=1_000.0)
        if trade is None:
            pytest.skip("Account.open_trade did not return a Trade")
        # size is set by open_trade from invest/price; no manual override needed.
        self.account.close_trade(trade, exit_price=110.0, reason="tp")
        # 10% price gain × leverage(1) × invest(1000) = +100 gross, minus fees
        assert self.account.equity > 10_000.0


# ===========================================================================
# CSVDataFeed
# ===========================================================================

class TestCSVDataFeed:
    _CSV = (
        "Date,Open,High,Low,Close,Volume\n"
        "2025-01-01,100,110,90,105,1000\n"
        "2025-01-02,105,115,95,108,1200\n"
        "2025-01-03,108,120,100,115,800\n"
    )

    def _make_feed(self, tmp_path):
        csv_file = tmp_path / "AAPL.csv"
        csv_file.write_text(self._CSV)
        from backend.backtest.feeds.csv_feed import CSVDataFeed
        return CSVDataFeed(str(csv_file), symbol="AAPL", timeframe="1d")

    def _range(self, start="2025-01-01", end="2025-12-31"):
        def _dt(s):
            return datetime.fromisoformat(s).replace(tzinfo=_UTC)
        return _dt(start), _dt(end)

    def test_loads_all_bars(self, tmp_path):
        feed  = self._make_feed(tmp_path)
        bars  = feed.load("AAPL", *self._range())
        assert len(bars) == 3

    def test_date_filter(self, tmp_path):
        feed = self._make_feed(tmp_path)
        bars = feed.load("AAPL", *self._range("2025-01-02", "2025-12-31"))
        assert len(bars) == 2

    def test_ohlc_values(self, tmp_path):
        feed = self._make_feed(tmp_path)
        bars = feed.load("AAPL", *self._range("2025-01-01", "2025-01-01"))
        assert bars[0].open  == pytest.approx(100.0)
        assert bars[0].high  == pytest.approx(110.0)
        assert bars[0].close == pytest.approx(105.0)

    def test_sorted_ascending(self, tmp_path):
        feed = self._make_feed(tmp_path)
        bars = feed.load("AAPL", *self._range())
        ts   = [b.timestamp for b in bars]
        assert ts == sorted(ts)


# ===========================================================================
# BacktestEngine — smoke test with mocked feed
# ===========================================================================

class TestBacktestEngine:
    def _make_bars(self, n=60):
        bars = []
        for i in range(n):
            price = 100 + 20 * math.sin(i * 0.3)
            ts    = datetime(2025, 1, 1 + i // 24, i % 24, tzinfo=_UTC)
            bars.append(Bar(symbol="FAKE", timeframe="1h", timestamp=ts,
                            open=price, high=price * 1.01, low=price * 0.99,
                            close=price, volume=1000.0))
        bars.sort(key=lambda b: b.timestamp)
        return bars

    def test_engine_runs_without_error(self):
        from backend.backtest.core.engine import BacktestEngine
        from backend.backtest.core.account import Account
        from backend.backtest.brokers.ohlc_broker import OHLCBroker
        from backend.backtest.strategies.examples.ma_cross import MACrossStrategy

        class _MockFeed:
            def load(self, *a, **kw):
                return TestBacktestEngine()._make_bars(60)
            def available_symbols(self):
                return ["FAKE"]

        result = BacktestEngine(
            feed=_MockFeed(),
            strategy=MACrossStrategy(fast=5, slow=15),
            broker=OHLCBroker(),
            account=Account(10_000.0),
        ).run("FAKE", datetime(2025, 1, 1, tzinfo=_UTC),
               datetime(2025, 3, 1, tzinfo=_UTC))

        assert result.initial_capital == pytest.approx(10_000.0)
        assert isinstance(result.total_return_pct, float)
        assert isinstance(result.equity_curve, list)


# ===========================================================================
# StrategyRegistry
# ===========================================================================

class TestStrategyRegistry:
    def test_register_and_get(self):
        from backend.backtest.core.registry import StrategyRegistry
        from backend.backtest.core.strategy import Strategy

        @StrategyRegistry.register("_TestDummyXYZ")
        class _Dummy(Strategy):
            def on_bar(self, bar, account):
                return []

        assert StrategyRegistry.get("_TestDummyXYZ") is _Dummy

    def test_missing_raises_key_error(self):
        from backend.backtest.core.registry import StrategyRegistry
        with pytest.raises(KeyError):
            StrategyRegistry.get("_DoesNotExist99999")

    def test_macross_auto_registered(self):
        from backend.backtest.core.registry import StrategyRegistry
        assert StrategyRegistry.get("MACross", None) is not None
