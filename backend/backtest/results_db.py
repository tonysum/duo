"""Backtest results storage using SQLite."""

import json
import sqlite3
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Optional
from dataclasses import asdict

from backend.backtest.metrics import BacktestMetrics


class ResultsDB:
    """SQLite database for storing backtest results.
    
    Stores backtest metrics, configurations, and equity curves
    for historical analysis and comparison.
    """
    
    def __init__(self, path: Path = Path("data/results.db")):
        self.path = path
        self._conn: Optional[sqlite3.Connection] = None

    def connect(self) -> "ResultsDB":
        """Establish database connection."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path))
        self._conn.row_factory = sqlite3.Row
        self._init_schema()
        return self

    def close(self) -> None:
        """Close database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "ResultsDB":
        return self.connect()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    @property
    def conn(self) -> sqlite3.Connection:
        if not self._conn:
            raise RuntimeError("Database not connected")
        return self._conn

    def _init_schema(self) -> None:
        """Initialize database schema."""
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS backtests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                initial_capital REAL NOT NULL,
                final_capital REAL NOT NULL,
                total_return REAL NOT NULL,
                net_profit REAL NOT NULL,
                
                -- Trades
                total_trades INTEGER NOT NULL,
                winning_trades INTEGER NOT NULL,
                losing_trades INTEGER NOT NULL,
                win_rate REAL NOT NULL,
                
                -- PnL
                gross_profit REAL NOT NULL,
                gross_loss REAL NOT NULL,
                profit_factor REAL NOT NULL,
                avg_trade_pnl REAL NOT NULL,
                best_trade REAL NOT NULL,
                worst_trade REAL NOT NULL,
                
                -- Risk
                max_drawdown REAL NOT NULL,
                max_drawdown_abs REAL NOT NULL,
                sharpe_ratio REAL NOT NULL,
                sortino_ratio REAL NOT NULL,
                calmar_ratio REAL NOT NULL,
                
                -- Costs
                total_commission REAL NOT NULL,
                exposure_time REAL NOT NULL,
                
                -- Equity curve (JSON)
                equity_curve TEXT
            );
            
            CREATE INDEX IF NOT EXISTS idx_backtests_symbol ON backtests(symbol);
            CREATE INDEX IF NOT EXISTS idx_backtests_strategy ON backtests(strategy_name);
            CREATE INDEX IF NOT EXISTS idx_backtests_created ON backtests(created_at);
        """)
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
        # Serialize equity curve
        equity_json = json.dumps([
            [ts.isoformat(), float(eq)] 
            for ts, eq in metrics.equity_curve
        ])
        
        cursor = self.conn.execute("""
            INSERT INTO backtests (
                symbol, timeframe, strategy_name, strategy_params,
                start_date, end_date, duration_days,
                initial_capital, final_capital, total_return, net_profit,
                total_trades, winning_trades, losing_trades, win_rate,
                gross_profit, gross_loss, profit_factor, avg_trade_pnl,
                best_trade, worst_trade,
                max_drawdown, max_drawdown_abs, sharpe_ratio, sortino_ratio, calmar_ratio,
                total_commission, exposure_time, equity_curve
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            metrics.symbol,
            metrics.timeframe,
            strategy_name,
            json.dumps(strategy_params) if strategy_params else None,
            metrics.start_date.isoformat(),
            metrics.end_date.isoformat(),
            metrics.duration_days,
            float(metrics.initial_capital),
            float(metrics.final_capital),
            float(metrics.total_return),
            float(metrics.net_profit),
            metrics.total_trades,
            metrics.winning_trades,
            metrics.losing_trades,
            metrics.win_rate,
            float(metrics.gross_profit),
            float(metrics.gross_loss),
            metrics.profit_factor,
            float(metrics.avg_trade_pnl),
            float(metrics.best_trade),
            float(metrics.worst_trade),
            float(metrics.max_drawdown),
            float(metrics.max_drawdown_abs),
            metrics.sharpe_ratio,
            metrics.sortino_ratio,
            metrics.calmar_ratio,
            float(metrics.total_commission),
            metrics.exposure_time,
            equity_json,
        ))
        self.conn.commit()
        
        if cursor.lastrowid is None:
            raise RuntimeError("Failed to insert backtest record")
        return cursor.lastrowid

    def get_backtest(self, backtest_id: int) -> Optional[dict]:
        """Get a single backtest by ID."""
        cursor = self.conn.execute(
            "SELECT * FROM backtests WHERE id = ?", 
            (backtest_id,)
        )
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
            query += " AND symbol = ?"
            params.append(symbol)
        if strategy:
            query += " AND strategy_name LIKE ?"
            params.append(f"%{strategy}%")
        
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        
        cursor = self.conn.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]

    def get_best_backtests(
        self, 
        symbol: Optional[str] = None,
        metric: str = "total_return",
        limit: int = 10,
    ) -> list[dict]:
        """Get top performing backtests by a metric."""
        valid_metrics = [
            "total_return", "sharpe_ratio", "sortino_ratio", 
            "profit_factor", "win_rate", "net_profit"
        ]
        if metric not in valid_metrics:
            raise ValueError(f"Invalid metric. Choose from: {valid_metrics}")
        
        query = f"SELECT * FROM backtests WHERE 1=1"
        params = []
        
        if symbol:
            query += " AND symbol = ?"
            params.append(symbol)
        
        query += f" ORDER BY {metric} DESC LIMIT ?"
        params.append(limit)
        
        cursor = self.conn.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]

    def delete_backtest(self, backtest_id: int) -> bool:
        """Delete a backtest by ID."""
        cursor = self.conn.execute(
            "DELETE FROM backtests WHERE id = ?", 
            (backtest_id,)
        )
        self.conn.commit()
        return cursor.rowcount > 0

    def get_strategy_stats(self, strategy_name: str) -> dict:
        """Get aggregate statistics for a strategy."""
        cursor = self.conn.execute("""
            SELECT 
                COUNT(*) as run_count,
                AVG(total_return) as avg_return,
                MAX(total_return) as best_return,
                MIN(total_return) as worst_return,
                AVG(sharpe_ratio) as avg_sharpe,
                AVG(max_drawdown) as avg_drawdown,
                AVG(win_rate) as avg_win_rate
            FROM backtests
            WHERE strategy_name LIKE ?
        """, (f"%{strategy_name}%",))
        
        row = cursor.fetchone()
        return dict(row) if row else {}
