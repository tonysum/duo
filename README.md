# 🎯 Duo - Crypto Futures Backtest Platform

A high-performance crypto futures backtesting platform with CLI-first design.

## Features

- 📊 **Market Data**: Fetch and store historical OHLCV data from Binance Futures
- 🔬 **Backtesting**: Run strategies against historical data with realistic simulation
- 📈 **Strategy Framework**: Extensible base class with built-in technical indicators
- 💾 **Data Storage**: DuckDB for efficient time-series data handling
- 🖥️ **CLI Interface**: Rich terminal UI for all operations

## Installation

```bash
# Clone the repository
git clone <repo-url>
cd duo

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # or `.venv\Scripts\activate` on Windows

# Install in development mode
pip install -e ".[dev]"
```

## Quick Start

### Fetch Market Data

```bash
# Fetch 30 days of 1h candles for BTCUSDT
duo data fetch BTCUSDT --timeframe 1h --days 30

# Fetch specific date range
duo data fetch ETHUSDT -t 15m -s 2024-01-01 -e 2024-06-01

# List available data
duo data list
```

### Create a Strategy

```bash
# Generate strategy template
duo strategy new my_strategy --desc "My awesome strategy"

# List available strategies
duo strategy list

# Validate strategy syntax
duo strategy validate strategies/my_strategy.py
```

### Run Backtest

```bash
# Run backtest with default settings
duo backtest run strategies/sma_cross.py -s BTCUSDT

# Custom parameters
duo backtest run strategies/my_strategy.py \
    --symbol BTCUSDT \
    --timeframe 1h \
    --capital 10000 \
    --leverage 5
```

## Project Structure

```
duo/
├── backend/
│   ├── cli/              # CLI commands
│   │   ├── main.py       # Entry point
│   │   └── commands/     # Subcommands
│   ├── core/             # Core domain models
│   │   └── models.py     # OHLCV, Signal, Position, Portfolio
│   ├── data/             # Data layer
│   │   └── database.py   # DuckDB integration
│   ├── models/           # Binance API models & client
│   │   ├── client.py     # Async API client
│   │   ├── market_data_model.py
│   │   └── trade_model.py
│   └── strategies/       # Strategy framework
│       ├── base.py       # BaseStrategy class
│       └── sma_cross.py  # Example strategy
├── strategies/           # User strategies
├── data/                 # Database files
├── pyproject.toml        # Project configuration
└── README.md
```

## Writing Strategies

```python
from backend.core.models import OHLCV, Signal, SignalType
from backend.strategies.base import BaseStrategy

class MyStrategy(BaseStrategy):
    def __init__(self, **params):
        super().__init__(**params)
        self.rsi_period = params.get("rsi_period", 14)
    
    def on_candle(self, candle: OHLCV) -> Signal | None:
        self.add_candle(candle)
        
        rsi = self.rsi(self.rsi_period)
        if rsi is None:
            return None
        
        if rsi < 30 and not self.has_position:
            return Signal(
                timestamp=candle.timestamp,
                symbol=candle.symbol,
                signal_type=SignalType.LONG,
                price=candle.close,
            )
        
        if rsi > 70 and self.has_position:
            return Signal(
                timestamp=candle.timestamp,
                symbol=candle.symbol,
                signal_type=SignalType.CLOSE_LONG,
                price=candle.close,
            )
        
        return None
    
    @property
    def name(self) -> str:
        return "RSI Strategy"
```

## Built-in Indicators

The `BaseStrategy` class provides these indicators:

- `sma(period)` - Simple Moving Average
- `ema(period)` - Exponential Moving Average  
- `rsi(period)` - Relative Strength Index
- `atr(period)` - Average True Range
- `bollinger_bands(period, std_dev)` - Bollinger Bands
- `macd(fast, slow, signal)` - MACD

## Configuration

Create `.env` file for API credentials:

```env
BINANCE_API_KEY=your_api_key
BINANCE_API_SECRET=your_api_secret
```

## Roadmap

- [x] Core data models (OHLCV, Signal, Position, Portfolio)
- [x] Binance Futures API client
- [x] DuckDB data storage
- [x] CLI framework
- [x] Strategy base class
- [ ] Backtest engine
- [ ] Performance metrics & reporting
- [ ] FastAPI REST API
- [ ] Next.js frontend

## License

MIT
