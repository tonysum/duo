"""Backtest results storage using PostgreSQL."""

import json
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Optional

import psycopg2
import psycopg2.extras

from backend.backtest.metrics import BacktestMetrics
from backend.data.postgres import get_postgres_db


class ResultsDB:
    """PostgreSQL database for storing backtest results.

    Stores backtest metrics, configurations, and equity curves
    for historical analysis and comparison.
    """

    def __init__(self):
        self._db = None

    def connect(self) -> "ResultsDB":
        """Establish database connection."""
        self._db = get_postgres_db()
        self._db.connect()
        self._init_schema()
        return self

    def close(self) -> None:
        """Close database connection."""
        if self._db:
            self._db.close()
            self._db = None

    def __enter__(self) -> "ResultsDB":
        return self.connect()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    @property
    def conn(self):
        if not self._db or not self._db.conn:
            raise RuntimeError("Database not connected")
        return self._db.conn

    def _init_schema(self) -> None:
        """Initialize database schema."""
        cursor = self.conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS backtests (
                id SERIAL PRIMARY KEY,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                
                -- Config
                symbol TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                strategy_name TEXT NOT NULL,
                strategy_params TEXT,
                
                -- Period
                start_date TIMESTAMP NOT NULL,
                end_date TIMESTAMP NOT NULL,
                duration_days INTEGER NOT NULL,
                
                -- Capital
                initial_capital DOUBLE PRECISION NOT NULL,
                final_capital DOUBLE PRECISION NOT NULL,
                total_return DOUBLE PRECISION NOT NULL,
                net_profit DOUBLE PRECISION NOT NULL,
                
                -- Trades
                total_trades INTEGER NOT NULL,
                winning_trades INTEGER NOT NULL,
                losing_trades INTEGER NOT NULL,
                win_rate DOUBLE PRECISION NOT NULL,
                
                -- PnL
                gross_profit DOUBLE PRECISION NOT NULL,
                gross_loss DOUBLE PRECISION NOT NULL,
                profit_factor DOUBLE PRECISION NOT NULL,
                avg_trade_pnl DOUBLE PRECISION NOT NULL,
                best_trade DOUBLE PRECISION NOT NULL,
                worst_trade DOUBLE PRECISION NOT NULL,
                
                -- Risk
                max_drawdown DOUBLE PRECISION NOT NULL,
                max_drawdown_abs DOUBLE PRECISION NOT NULL,
                sharpe_ratio DOUBLE PRECISION NOT NULL,
                sortino_ratio DOUBLE PRECISION NOT NULL,
                calmar_ratio DOUBLE PRECISION NOT NULL,
                
                -- Costs
                total_commission DOUBLE PRECISION NOT NULL,
                exposure_time DOUBLE PRECISION NOT NULL,
                
                -- Equity curve (JSON)
                equity_curve TEXT
            );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_backtests_symbol ON backtests(symbol);")
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_backtests_strategy ON backtests(strategy_name);"
        )
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_backtests_created ON backtests(created_at);")
        self.conn.commit()

    def save_backtest(
        self,
        metrics: BacktestMetrics,
        strategy_name: str,
        strategy_params: Optional[dict] = None,
    ) -> int:
        """Save backtest results to database.

        Returns:
            The ID of the saved backtest
        """
        # Handle equity_curve (may not exist in SignalEngineMetrics)
        if hasattr(metrics, "equity_curve") and metrics.equity_curve:
            equity_json = json.dumps(
                [[ts.isoformat(), float(eq)] for ts, eq in metrics.equity_curve]
            )
        else:
            equity_json = None

        # Get symbol and timeframe (may not exist in SignalEngineMetrics)
        symbol = getattr(metrics, "symbol", "ALL")
        timeframe = getattr(metrics, "timeframe", "1h")

        # Calculate duration_days
        duration_days = (metrics.end_date - metrics.start_date).days

        # Handle gross_profit/gross_loss (may not exist)
        if hasattr(metrics, "gross_profit"):
            gross_profit = float(metrics.gross_profit)
            gross_loss = float(metrics.gross_loss)
        else:
            gross_profit = float(metrics.total_pnl) if metrics.total_pnl > 0 else 0.0
            gross_loss = float(abs(metrics.total_pnl)) if metrics.total_pnl < 0 else 0.0

        # Handle max_drawdown
        max_drawdown = float(getattr(metrics, "max_drawdown", 0.0))

        # Handle max_drawdown_abs
        if hasattr(metrics, "max_drawdown_abs"):
            max_drawdown_abs = float(metrics.max_drawdown_abs)
        else:
            max_drawdown_abs = (
                float(abs(metrics.initial_capital * Decimal(str(max_drawdown / 100))))
                if max_drawdown
                else 0.0
            )

        # Handle risk ratios (may not exist)
        sharpe_ratio = getattr(metrics, "sharpe_ratio", 0.0)
        sortino_ratio = getattr(metrics, "sortino_ratio", 0.0)
        calmar_ratio = getattr(metrics, "calmar_ratio", 0.0)

        # Handle other optional fields
        total_commission = float(getattr(metrics, "total_commission", 0))
        exposure_time = float(getattr(metrics, "exposure_time", 0))

        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO backtests (
                symbol, timeframe, strategy_name, strategy_params,
                start_date, end_date, duration_days,
                initial_capital, final_capital, total_return, net_profit,
                total_trades, winning_trades, losing_trades, win_rate,
                gross_profit, gross_loss, profit_factor, avg_trade_pnl,
                best_trade, worst_trade,
                max_drawdown, max_drawdown_abs, sharpe_ratio, sortino_ratio, calmar_ratio,
                total_commission, exposure_time, equity_curve
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """,
            (
                symbol,
                timeframe,
                strategy_name,
                json.dumps(strategy_params) if strategy_params else None,
                metrics.start_date.isoformat(),
                metrics.end_date.isoformat(),
                duration_days,
                float(metrics.initial_capital),
                float(metrics.final_capital),
                metrics.total_return,
                float(getattr(metrics, "total_pnl", metrics.final_capital - metrics.initial_capital)),
                metrics.total_trades,
                metrics.winning_trades,
                metrics.losing_trades,
                metrics.win_rate,
                gross_profit,
                gross_loss,
                metrics.profit_factor,
                float(getattr(metrics, "avg_trade_pnl", 0)),
                float(getattr(metrics, "best_trade", 0)),
                float(getattr(metrics, "worst_trade", 0)),
                max_drawdown,
                max_drawdown_abs,
                sharpe_ratio,
                sortino_ratio,
                calmar_ratio,
                total_commission,
                exposure_time,
                equity_json,
            ),
        )
        self.conn.commit()

        row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Failed to insert backtest record")
        return row[0]

    def get_backtest(self, backtest_id: int) -> Optional[dict]:
        """Get a single backtest by ID."""
        cursor = self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute("SELECT * FROM backtests WHERE id = %s", (backtest_id,))
        row = cursor.fetchone()
        if row:
            return dict(row)
        return None

    def list_backtests(
        self,
        symbol: Optional[str] = None,
        strategy: Optional[str] = None,
        limit: int = 20,
    ) -> list[dict]:
        """List recent backtests with optional filters."""
        query = "SELECT * FROM backtests WHERE 1=1"
        params = []

        if symbol:
            query += " AND symbol = %s"
            params.append(symbol)
        if strategy:
            query += " AND strategy_name LIKE %s"
            params.append(f"%{strategy}%")

        query += " ORDER BY created_at DESC LIMIT %s"
        params.append(limit)

        cursor = self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]

    def get_best_backtests(
        self,
        symbol: Optional[str] = None,
        metric: str = "total_return",
        limit: int = 10,
    ) -> list[dict]:
        """Get top performing backtests by a metric."""
        valid_metrics = [
            "total_return",
            "sharpe_ratio",
            "sortino_ratio",
            "profit_factor",
            "win_rate",
            "net_profit",
        ]
        if metric not in valid_metrics:
            raise ValueError(f"Invalid metric. Choose from: {valid_metrics}")

        query = f"SELECT * FROM backtests WHERE 1=1"
        params = []

        if symbol:
            query += " AND symbol = %s"
            params.append(symbol)

        query += f" ORDER BY {metric} DESC LIMIT %s"
        params.append(limit)

        cursor = self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]

    def delete_backtest(self, backtest_id: int) -> bool:
        """Delete a backtest by ID."""
        cursor = self.conn.cursor()
        cursor.execute("DELETE FROM backtests WHERE id = %s", (backtest_id,))
        self.conn.commit()
        return cursor.rowcount > 0

    def get_strategy_stats(self, strategy_name: str) -> dict:
        """Get aggregate statistics for a strategy."""
        cursor = self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(
            """
            SELECT 
                COUNT(*) as run_count,
                AVG(total_return) as avg_return,
                MAX(total_return) as best_return,
                MIN(total_return) as worst_return,
                AVG(sharpe_ratio) as avg_sharpe,
                AVG(max_drawdown) as avg_drawdown,
                AVG(win_rate) as avg_win_rate
            FROM backtests
            WHERE strategy_name LIKE %s
        """,
            (f"%{strategy_name}%",),
        )

        row = cursor.fetchone()
        return dict(row) if row else {}
