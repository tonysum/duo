# 🎯 Duo — Crypto Amplitude Backtest Platform

A crypto futures backtesting platform focused on the **Amplitude strategy** — capturing price swings across 44+ coins using weekly high/low ranges as dynamic entry levels.

## Features

- 📊 **Amplitude Backtesting** (`amplitude-v2`) — Single-symbol backtest with fee/slippage modeling, level breakdown, Sharpe, MaxDD, equity curve
- 🔄 **Walk-Forward Optimization** (`amplitude-wf`) — Automated train/test parameter search, finds robust `cooling_period` and `consolidation_threshold` per symbol
- ⚡ **Batch WF Optimization** (`amplitude-wf-batch`) — Run WF for all coins in parallel, auto-patch `coin_config.py`
- 📉 **Correlation Analysis** (`amplitude-corr-analysis`) — Pairwise Pearson correlation + greedy low-corr subset selection for portfolio construction
- 💼 **Portfolio Backtest** (`amplitude-portfolio`) — Multi-symbol shared capital pool simulation with configurable position sizing
- 📈 **Equity Curve Visualization** — ASCII equity curve in terminal
- 🗃️ **44+ Coin Config** — Walk-forward optimized parameters per symbol in `coin_config.py`
- 🏦 **Fee & Slippage Modeling** — Commission + slippage deducted from every trade
- 🖥️ **CLI-First** — All features accessible via `duo backtest ...`

## Installation

```bash
git clone <repo-url>
cd duo
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Set up `.env`:
```env
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=duo
POSTGRES_USER=...
POSTGRES_PASSWORD=...
```

## CLI Commands

### Single-Symbol Backtest

```bash
# Full backtest with equity curve
duo backtest amplitude-v2 -s ETHUSDT --start 2025-01-01

# Skip chart
duo backtest amplitude-v2 -s BTCUSDT --start 2024-06-01 --no-chart
```

### Walk-Forward Optimization

Automatically grid-searches `cooling_period_hours` × `consolidation_threshold`, then validates top combos on a held-out test period.

```bash
# Quick: 2025 train → recent test
duo backtest amplitude-wf -s ETHUSDT

# Full-cycle: 2022-2024 train (covers bear+recovery), 2025+ test
duo backtest amplitude-wf -s XRPUSDT \
    --train-start 2022-01-01 --train-end 2024-12-31 \
    --test-start  2025-01-01
```

Output includes combo scores and updates `coin_config.py` hint for best params.

### Batch Walk-Forward (All Coins at Once)

Run WF optimization for every pending coin in `coin_config.py` in parallel, then auto-patch the file with the best parameters.

```bash
# Optimize all pending coins (4 workers, full 2022-2024 train)
duo backtest amplitude-wf-batch

# Only specific coins
duo backtest amplitude-wf-batch --symbols ETHUSDT,BNBUSDT,LINKUSDT

# Force re-run even for already-optimized coins
duo backtest amplitude-wf-batch --force

# More parallelism
duo backtest amplitude-wf-batch --workers 8
```

Summary at the end groups coins into ✅ positive / ⚠️ negative test return.

### Correlation Analysis & Portfolio Subset Selection

Run backtests for candidate coins, compute pairwise daily-return correlations, and use a greedy algorithm to pick a low-correlation subset.

```bash
# Full analysis: default 19 positive-WF coins, threshold=0.5, max 12 coins
duo backtest amplitude-corr-analysis

# Custom subset
duo backtest amplitude-corr-analysis --symbols ETHUSDT,BNBUSDT,LINKUSDT,TRXUSDT

# Stricter threshold (0.4) → smaller, more independent subset
duo backtest amplitude-corr-analysis --threshold 0.4 --max-subset 8

# Export correlation matrix to CSV
duo backtest amplitude-corr-analysis --output reports/corr_matrix.csv
```

Output:
- Color-coded 19×19 Pearson correlation matrix (green < 0.3, yellow 0.3–0.6, red > 0.6)
- Recommended low-correlation subset table with test returns and max in-portfolio correlation
- Optional CSV export for offline analysis


### Portfolio Backtest

Runs all specified symbols independently (Phase 1), then replays all trades chronologically against a shared capital pool (Phase 2), respecting position limits.

```bash
# Basic: 5 symbols, $10k capital, max 5 concurrent positions
duo backtest amplitude-portfolio \
    --symbols ETHUSDT,SOLUSDT,BTCUSDT,BNBUSDT,XRPUSDT \
    --capital 10000 --max-positions 5

# From 2022 (full bear+bull cycle)
duo backtest amplitude-portfolio \
    --symbols ETHUSDT,SOLUSDT,BTCUSDT \
    --capital 30000 --start 2022-01-01

# Custom date range, no chart, no CSV
duo backtest amplitude-portfolio \
    --symbols ETHUSDT,XRPUSDT \
    --start 2025-06-01 --end 2025-12-31 \
    --no-chart --no-csv
```

#### Position Sizing Modes

| Flag | Formula | Behaviour |
|------|---------|-----------|
| *(default)* `--no-reinvest` | `initial × pct` | Fixed allocation, may deplete on sustained loss |
| `--adaptive` ⭐ | `min(running, initial) × pct` | Scales down on loss, capped on gain — **recommended for realistic simulation** |
| `--reinvest` | `running × pct` | Full compounding — beware of snowball effect |
| `--per-position-usd 1000` | fixed `$1000/trade` | Overrides all percentage-based modes |

```bash
# Adaptive sizing (recommended)
duo backtest amplitude-portfolio \
    --symbols ETHUSDT,SOLUSDT,BTCUSDT,BNBUSDT,XRPUSDT \
    --capital 10000 --adaptive

# Fixed $500 per trade
duo backtest amplitude-portfolio \
    --symbols ETHUSDT,SOLUSDT \
    --capital 20000 --per-position-usd 500
```

#### CSV Export

Portfolio results are automatically saved to `reports/` (disable with `--no-csv`):

```
reports/portfolio_eth_sol_btc_20260219_165535.csv
```

The CSV contains three sections: **PORTFOLIO SUMMARY**, **ACTIVE TRADES** (per row: symbol, entry/exit time, level, direction, result, invest, profit), and **SKIPPED TRADES** (with reason: `max_positions` or `insufficient_capital`).

## Project Structure

```
duo/
├── backend/
│   ├── backtest/
│   │   └── engine_v2/
│   │       ├── account.py          # Account with fee/slippage modeling
│   │       ├── coin_config.py      # Per-symbol optimized params (44 coins)
│   │       ├── data_feed.py        # PostgreSQL candle feed
│   │       ├── execution.py        # Trade execution & TP/SL logic
│   │       ├── param_optimizer.py  # Grid search over cooling × consolidation
│   │       ├── portfolio_backtest.py  # Shared capital pool portfolio engine
│   │       ├── runner.py           # Single-symbol backtest runner
│   │       ├── visualization.py    # ASCII equity curve
│   │       └── walk_forward.py     # Automated walk-forward analysis
│   ├── cli/
│   │   └── commands/
│   │       └── backtest.py         # CLI: amplitude-v2, amplitude-wf, amplitude-wf-batch,
│   │       │                       #      amplitude-corr-analysis, amplitude-portfolio
│   ├── data/postgres.py            # PostgreSQL connection
│   └── strategies/
│       └── btc_amplitude.py        # Amplitude strategy + AmplitudeTrade dataclass
├── reports/                        # Auto-generated CSV reports
└── README.md
```

## Coin Configuration (`coin_config.py`)

44+ coins pre-configured with walk-forward optimized parameters (all re-optimized 2026-02-19 on 2022–2024 train / 2025+ test):

```python
"XRPUSDT": CoinConfig(
    model="weekly", strategy="eth",
    cooling_period_hours=15,
    consolidation_threshold=1.8,   # %
    amplitude_levels="eth",
    note="Full-cycle WF: cooling=15h consol=1.8% (test+1417% WR=77%)",
    last_optimized="2026-02-19",
)
```

Key parameters:
- **`cooling_period_hours`** — Minimum hours between consecutive signals for the same symbol
- **`consolidation_threshold`** — Required % price consolidation before entry filter engages
- **`commission_rate`** / **`slippage_pct`** — Fee modeling per trade

## Walk-Forward Best Practices

1. Use **2022-2024 as training** (covers full bear→recovery→bull cycle) and **2025+ as test**
2. Pick the combo with the best **combined rank** (train rank + test rank), not just highest train return
3. Re-optimize every **60 days** — the `amplitude-v2` command will remind you if params are stale

## License

MIT
