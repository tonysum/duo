"""PostgreSQL persistence for paper trading.

Stores open positions, closed trades, equity snapshots, and signal events.
Designed for crash-recovery: all state is persisted so the paper trader
can resume after restart.
"""

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional

import psycopg2
import psycopg2.extras

from backend.core.time_utils import utc_now
from backend.data.postgres import get_postgres_db


# ──────────────────────────────────────────────────────────────────────
# Data classes for the store (lightweight, serialisable)
# ──────────────────────────────────────────────────────────────────────

@dataclass
class PaperPosition:
    """An open paper-trade position (mirrors PositionStateV2 essentials)."""
    symbol: str
    side: str  # "short"
    entry_price: str  # stored as string for Decimal fidelity
    entry_time: str    # ISO-8601 UTC
    size: str
    margin: str
    leverage: int
    signal_price: str
    signal_time: str
    signal_surge_ratio: float
    tp_pct: float
    strength: str = "strong"  # strong / medium / weak
    status: str = "normal"    # normal / observing / virtual_tracking
    max_price: str = "0"
    min_price: str = "999999999"
    evaluated_2h: bool = False
    evaluated_12h: bool = False
    checked_2h_early_stop: bool = False
    checked_12h_early_stop: bool = False
    # Observing fields
    observing_since: Optional[str] = None
    observing_entry_price: Optional[str] = None
    capital_already_returned: bool = False
    # Virtual tracking
    is_virtual_tracking: bool = False
    virtual_entry_price: Optional[str] = None
    # Extra signal data
    signal_data_json: str = "{}"


@dataclass
class PaperTrade:
    """A completed paper trade (mirrors TradeRecordV2)."""
    symbol: str
    side: str
    signal_time: str
    signal_price: str
    entry_time: str
    exit_time: str
    entry_price: str
    exit_price: str
    size: str
    pnl: str
    pnl_pct: str
    exit_reason: str
    hold_hours: float
    signal_surge_ratio: float
    coin_strength: str
    status_at_exit: str
    tp_pct_used: float


@dataclass
class SignalEvent:
    """A signal detection event + risk filter result."""
    timestamp: str
    symbol: str
    surge_ratio: float
    price: str
    accepted: bool
    reject_reason: str = ""
    risk_metrics_json: str = "{}"


# ──────────────────────────────────────────────────────────────────────
# Schema
# ──────────────────────────────────────────────────────────────────────

_SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS paper_positions (
        symbol TEXT PRIMARY KEY,
        side TEXT NOT NULL,
        entry_price TEXT NOT NULL,
        entry_time TEXT NOT NULL,
        size TEXT NOT NULL,
        margin TEXT NOT NULL,
        leverage INTEGER NOT NULL,
        signal_price TEXT NOT NULL,
        signal_time TEXT NOT NULL,
        signal_surge_ratio DOUBLE PRECISION NOT NULL,
        tp_pct DOUBLE PRECISION NOT NULL,
        strength TEXT NOT NULL DEFAULT 'strong',
        status TEXT NOT NULL DEFAULT 'normal',
        max_price TEXT NOT NULL DEFAULT '0',
        min_price TEXT NOT NULL DEFAULT '999999999',
        evaluated_2h INTEGER NOT NULL DEFAULT 0,
        evaluated_12h INTEGER NOT NULL DEFAULT 0,
        checked_2h_early_stop INTEGER NOT NULL DEFAULT 0,
        checked_12h_early_stop INTEGER NOT NULL DEFAULT 0,
        observing_since TEXT,
        observing_entry_price TEXT,
        capital_already_returned INTEGER NOT NULL DEFAULT 0,
        is_virtual_tracking INTEGER NOT NULL DEFAULT 0,
        virtual_entry_price TEXT,
        signal_data_json TEXT NOT NULL DEFAULT '{}'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS paper_trades (
        id SERIAL PRIMARY KEY,
        symbol TEXT NOT NULL,
        side TEXT NOT NULL,
        signal_time TEXT NOT NULL,
        signal_price TEXT NOT NULL,
        entry_time TEXT NOT NULL,
        exit_time TEXT NOT NULL,
        entry_price TEXT NOT NULL,
        exit_price TEXT NOT NULL,
        size TEXT NOT NULL,
        pnl TEXT NOT NULL,
        pnl_pct TEXT NOT NULL,
        exit_reason TEXT NOT NULL,
        hold_hours DOUBLE PRECISION NOT NULL,
        signal_surge_ratio DOUBLE PRECISION NOT NULL,
        coin_strength TEXT NOT NULL,
        status_at_exit TEXT NOT NULL DEFAULT 'normal',
        tp_pct_used DOUBLE PRECISION NOT NULL DEFAULT 0.0,
        created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS paper_equity_snapshots (
        id SERIAL PRIMARY KEY,
        timestamp TEXT NOT NULL,
        equity TEXT NOT NULL,
        cash TEXT NOT NULL,
        open_positions INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS paper_signal_events (
        id SERIAL PRIMARY KEY,
        timestamp TEXT NOT NULL,
        symbol TEXT NOT NULL,
        surge_ratio DOUBLE PRECISION NOT NULL,
        price TEXT NOT NULL,
        accepted INTEGER NOT NULL,
        reject_reason TEXT NOT NULL DEFAULT '',
        risk_metrics_json TEXT NOT NULL DEFAULT '{}'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS paper_state (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
]


# ──────────────────────────────────────────────────────────────────────
# Store
# ──────────────────────────────────────────────────────────────────────

class PaperStore:
    """PostgreSQL-backed persistence for paper trading state."""

    def __init__(self):
        self._db = get_postgres_db()
        self._db.connect()
        self._init_schema()

    def _init_schema(self):
        cursor = self._db.conn.cursor()
        for stmt in _SCHEMA_STATEMENTS:
            cursor.execute(stmt)
        self._db.conn.commit()

    def close(self):
        self._db.close()

    # ── State (capital, etc.) ──────────────────────────────────────────

    def get_state(self, key: str, default: str = "") -> str:
        cursor = self._db.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(
            "SELECT value FROM paper_state WHERE key = %s", (key,)
        )
        row = cursor.fetchone()
        return row["value"] if row else default

    def set_state(self, key: str, value: str):
        cursor = self._db.conn.cursor()
        cursor.execute(
            "INSERT INTO paper_state (key, value) VALUES (%s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            (key, value),
        )
        self._db.conn.commit()

    # ── Positions ────────────────────────────────────────────────────

    def save_position(self, pos: PaperPosition):
        d = asdict(pos)
        # Convert booleans to int for consistency
        for k in ("evaluated_2h", "evaluated_12h", "checked_2h_early_stop",
                   "checked_12h_early_stop", "capital_already_returned",
                   "is_virtual_tracking"):
            d[k] = int(d[k])
        cols = ", ".join(d.keys())
        placeholders = ", ".join(["%s"] * len(d))
        update_cols = ", ".join(
            f"{k} = EXCLUDED.{k}" for k in d.keys() if k != "symbol"
        )
        cursor = self._db.conn.cursor()
        cursor.execute(
            f"INSERT INTO paper_positions ({cols}) VALUES ({placeholders}) "
            f"ON CONFLICT (symbol) DO UPDATE SET {update_cols}",
            list(d.values()),
        )
        self._db.conn.commit()

    def get_open_positions(self) -> list[PaperPosition]:
        cursor = self._db.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute("SELECT * FROM paper_positions")
        rows = cursor.fetchall()
        result = []
        for row in rows:
            d = dict(row)
            # Convert int back to bool
            for k in ("evaluated_2h", "evaluated_12h", "checked_2h_early_stop",
                       "checked_12h_early_stop", "capital_already_returned",
                       "is_virtual_tracking"):
                d[k] = bool(d[k])
            result.append(PaperPosition(**d))
        return result

    def get_position(self, symbol: str) -> Optional[PaperPosition]:
        cursor = self._db.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(
            "SELECT * FROM paper_positions WHERE symbol = %s", (symbol,)
        )
        row = cursor.fetchone()
        if not row:
            return None
        d = dict(row)
        for k in ("evaluated_2h", "evaluated_12h", "checked_2h_early_stop",
                   "checked_12h_early_stop", "capital_already_returned",
                   "is_virtual_tracking"):
            d[k] = bool(d[k])
        return PaperPosition(**d)

    def remove_position(self, symbol: str):
        cursor = self._db.conn.cursor()
        cursor.execute(
            "DELETE FROM paper_positions WHERE symbol = %s", (symbol,)
        )
        self._db.conn.commit()

    def position_count(self) -> int:
        cursor = self._db.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(
            "SELECT COUNT(*) as cnt FROM paper_positions"
        )
        row = cursor.fetchone()
        return row["cnt"]

    # ── Trades ───────────────────────────────────────────────────────

    def save_trade(self, trade: PaperTrade):
        d = asdict(trade)
        cols = ", ".join(d.keys())
        placeholders = ", ".join(["%s"] * len(d))
        cursor = self._db.conn.cursor()
        cursor.execute(
            f"INSERT INTO paper_trades ({cols}) VALUES ({placeholders})",
            list(d.values()),
        )
        self._db.conn.commit()

    def get_trades(self, limit: int = 100) -> list[PaperTrade]:
        cursor = self._db.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(
            "SELECT * FROM paper_trades ORDER BY id DESC LIMIT %s", (limit,)
        )
        rows = cursor.fetchall()
        cols = [c for c in PaperTrade.__dataclass_fields__]
        return [PaperTrade(**{k: row[k] for k in cols}) for row in rows]

    def get_trade_count(self) -> int:
        cursor = self._db.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(
            "SELECT COUNT(*) as cnt FROM paper_trades"
        )
        row = cursor.fetchone()
        return row["cnt"]

    # ── Equity Snapshots ─────────────────────────────────────────────

    def save_equity_snapshot(
        self,
        equity: Decimal,
        cash: Decimal,
        open_positions: int,
        timestamp: Optional[str] = None,
    ):
        ts = timestamp or utc_now().isoformat()
        cursor = self._db.conn.cursor()
        cursor.execute(
            "INSERT INTO paper_equity_snapshots "
            "(timestamp, equity, cash, open_positions) VALUES (%s, %s, %s, %s)",
            (ts, str(equity), str(cash), open_positions),
        )
        self._db.conn.commit()

    def get_equity_curve(
        self, limit: int = 1000
    ) -> list[tuple[str, Decimal]]:
        cursor = self._db.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(
            "SELECT timestamp, equity FROM paper_equity_snapshots "
            "ORDER BY id DESC LIMIT %s",
            (limit,),
        )
        rows = cursor.fetchall()
        return [(r["timestamp"], Decimal(r["equity"])) for r in reversed(rows)]

    # ── Signal Events ────────────────────────────────────────────────

    def save_signal_event(self, event: SignalEvent):
        d = asdict(event)
        d["accepted"] = int(d["accepted"])
        cols = ", ".join(d.keys())
        placeholders = ", ".join(["%s"] * len(d))
        cursor = self._db.conn.cursor()
        cursor.execute(
            f"INSERT INTO paper_signal_events ({cols}) VALUES ({placeholders})",
            list(d.values()),
        )
        self._db.conn.commit()

    def get_signal_events(self, limit: int = 100) -> list[SignalEvent]:
        cursor = self._db.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(
            "SELECT * FROM paper_signal_events ORDER BY id DESC LIMIT %s",
            (limit,),
        )
        rows = cursor.fetchall()
        cols = [c for c in SignalEvent.__dataclass_fields__]
        result = []
        for row in rows:
            d = {k: row[k] for k in cols}
            d["accepted"] = bool(d["accepted"])
            result.append(SignalEvent(**d))
        return result

    # ── Today's entry count ──────────────────────────────────────────

    def get_entries_today(self) -> int:
        """Count trades entered today (UTC)."""
        today = utc_now().strftime("%Y-%m-%d")
        cursor = self._db.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(
            "SELECT COUNT(*) as cnt FROM paper_trades WHERE entry_time LIKE %s",
            (f"{today}%",),
        )
        row = cursor.fetchone()
        cursor.execute(
            "SELECT COUNT(*) as cnt FROM paper_positions WHERE entry_time LIKE %s",
            (f"{today}%",),
        )
        pos_row = cursor.fetchone()
        return row["cnt"] + pos_row["cnt"]
