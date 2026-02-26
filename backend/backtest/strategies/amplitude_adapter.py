"""AmplitudeV2Adapter — wraps engine_v2.Runner to produce core.RunResult.

This adapter bridges the existing amplitude backtesting engine and the new
platform's unified Result format WITHOUT porting the amplitude state machine.

The amplitude strategy has a multi-day state machine that cannot be trivially
expressed as a bar-by-bar on_bar() callback, so this adapter delegates all
trading logic to engine_v2.Runner and only converts the output format.

Usage
-----
::

    from backend.backtest.strategies.amplitude_adapter import AmplitudeV2Adapter
    from datetime import datetime, timezone

    adapter = AmplitudeV2Adapter("ETHUSDT")
    result = adapter.run(
        start=datetime(2025, 1, 1, tzinfo=timezone.utc),
        end=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    print(result.summary())
"""
from __future__ import annotations

from datetime import datetime, timezone

from backend.backtest.core.order import Trade
from backend.backtest.core.result import RunResult


class AmplitudeV2Adapter:
    """Run an amplitude backtest via engine_v2 and return a core.RunResult.

    Parameters
    ----------
    symbol:
        Trading pair, e.g. "ETHUSDT".
    initial_capital:
        Starting capital in USD.
    """

    def __init__(
        self,
        symbol:                  str,
        initial_capital:         float = 10_000.0,
        cooling_period_hours:    int   | None = None,
        consolidation_threshold: float | None = None,
        weekly_lookback_days:    int   | None = None,
    ) -> None:
        self.symbol          = symbol.upper()
        self.initial_capital = initial_capital
        # Optional parameter overrides (used by AmplitudeGridSearch)
        self._cooling    = cooling_period_hours
        self._consol     = consolidation_threshold
        self._lookback   = weekly_lookback_days

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def run(
        self,
        start: datetime,
        end:   datetime | None = None,
    ) -> RunResult:
        """Execute the amplitude backtest and return a core.RunResult."""
        end = end or datetime.now(tz=timezone.utc)

        v2_result = self._run_v2(start, end)
        return self._convert(v2_result, start, end)

    # ------------------------------------------------------------------
    # Internal: run engine_v2
    # ------------------------------------------------------------------

    def _run_v2(self, start: datetime, end: datetime):
        """Delegate to engine_v2's full Runner pipeline."""
        from backend.data.postgres import get_postgres_db
        from backend.backtest.engine_v2.data_feed import DataFeed
        from backend.backtest.engine_v2.execution import Execution
        from backend.backtest.engine_v2.account import Account
        from backend.backtest.engine_v2.runner import Runner
        from backend.backtest.engine_v2.coin_config import get_config, resolve_strategy

        cfg      = get_config(self.symbol)
        strategy = resolve_strategy(cfg)
        db       = get_postgres_db()
        db.connect()
        feed      = DataFeed(db)
        execution = Execution(feed, strategy, self.symbol)
        account   = Account(
            self.initial_capital, strategy,
            commission_rate=cfg.commission_rate,
            slippage_pct=cfg.slippage_pct,
        )
        # Apply param overrides (from AmplitudeGridSearch) or fall back to coin_config
        runner = Runner(
            feed=feed,
            strategy=strategy,
            execution=execution,
            account=account,
            verbose=False,
            cooling_period_hours    = self._cooling  or cfg.cooling_period_hours,
            consolidation_threshold = self._consol   or cfg.consolidation_threshold,
            weekly_lookback_days    = self._lookback or cfg.weekly_lookback_days,
        )
        try:
            return runner.run(self.symbol, start, end, model=cfg.model)
        finally:
            db.close()


    # ------------------------------------------------------------------
    # Internal: convert engine_v2.RunResult → core.RunResult
    # ------------------------------------------------------------------

    def _convert(self, v2: object, start: datetime, end: datetime) -> RunResult:
        """Map engine_v2.RunResult fields to core.RunResult."""
        # Convert AmplitudeTrade list → core.Trade list
        core_trades = [self._convert_trade(t) for t in v2.trades]  # type: ignore[attr-defined]

        result = RunResult(
            symbol           = self.symbol,
            timeframe        = "1h",
            strategy_name    = "AmplitudeV2",
            strategy_params  = {
                "cooling_period_hours":    getattr(v2, "cooling_period_hours", None),
                "consolidation_threshold": getattr(v2, "consolidation_threshold", None),
            },
            data_source      = "PostgresDataFeed (engine_v2)",
            start            = start,
            end              = end,
            initial_capital  = v2.initial_capital,  # type: ignore[attr-defined]
            final_capital    = v2.final_capital,     # type: ignore[attr-defined]
            trades           = core_trades,
            equity_curve     = v2.equity_curve,      # type: ignore[attr-defined]
        )
        result.max_drawdown_pct = v2.max_drawdown_pct  # type: ignore[attr-defined]
        return result

    @staticmethod
    def _convert_trade(amp_trade) -> Trade:
        """Convert an AmplitudeTrade to a core.Trade.

        AmplitudeTrade.result values: "pending" | "success" | "failed" | "cancelled"
        AmplitudeTrade.direction:     "long" | "short"
        """
        t = Trade()
        t.symbol      = getattr(amp_trade, "symbol", "")
        t.side        = amp_trade.direction         # "long" | "short"
        t.entry_time  = amp_trade.entry_time
        t.entry_price = amp_trade.entry_price or 0.0
        t.size        = amp_trade.position_size or 0.0
        t.invest      = amp_trade.invest_amount or 0.0
        t.tag         = f"level:{amp_trade.level}" if hasattr(amp_trade, "level") else ""

        if amp_trade.result in ("success", "failed"):
            t.exit_time   = amp_trade.exit_time
            t.exit_price  = amp_trade.exit_price
            t.pnl         = amp_trade.profit_amount
            t.pnl_pct     = amp_trade.profit_pct     # profit_pct is already percentage
            t.status      = "closed"
            t.exit_reason = "tp" if amp_trade.result == "success" else "sl"
        elif amp_trade.result == "cancelled" or amp_trade.status == "cancelled":
            t.status = "cancelled"
        else:
            t.status = "open"

        return t
