# Binance Futures Market Data Models

Comprehensive Pydantic models for all 31 Binance USDS-Margined Futures REST API market data endpoints.

## Overview

This package provides type-safe, validated data models for interacting with Binance Futures API, featuring:

- **Complete API Coverage**: All 31 market data endpoints
- **Type Safety**: Full type hints with Pydantic validation
- **Decimal Precision**: Uses `Decimal` for all price/quantity fields
- **Field Aliases**: Automatic conversion between camelCase (API) and snake_case (Python)
- **Request Models**: Validation for query parameters
- **Response Models**: Structured parsing of API responses

## Installation

Dependencies are listed in `requirements.txt`:

```bash
pip install -r requirements.txt
```

Required packages:
- `pydantic>=2.0` - Data validation and parsing
- `httpx>=0.25.0` - HTTP client for API calls

## Usage

### Basic Import

```python
from backend.models.market_data_model import (
    ContractType,
    KlineInterval,
    MarkPrice,
    Ticker24hr,
    ExchangeInfoResponse,
)
```

### Working with Response Models

```python
from decimal import Decimal
from backend.models.market_data_model import MarkPrice

# Parse API response
data = {
    "symbol": "BTCUSDT",
    "markPrice": "50000.50",
    "indexPrice": "50001.00",
    "estimatedSettlePrice": "50000.75",
    "lastFundingRate": "0.0001",
    "interestRate": "0.0003",
    "nextFundingTime": 1707381120000,
    "time": 1707377520000
}

mark_price = MarkPrice(**data)
print(f"{mark_price.symbol}: {mark_price.mark_price}")
# Output: BTCUSDT: 50000.50
```

### Parsing Kline Data

```python
from backend.models.market_data_model import Kline

# API returns klines as arrays
kline_array = [
    1707377520000,   # open_time
    "50000.00",      # open
    "50100.00",      # high
    "49900.00",      # low
    "50050.00",      # close
    "100.5",         # volume
    1707381120000,   # close_time
    "5025000.00",    # quote_asset_volume
    1500,            # number_of_trades
    "50.25",         # taker_buy_base_volume
    "2512500.00",    # taker_buy_quote_volume
    "0"              # ignore
]

kline = Kline.from_array(kline_array)
print(f"OHLC: {kline.open}/{kline.high}/{kline.low}/{kline.close}")
```

### Using Request Models

```python
from backend.models.market_data_model import KlineRequest, KlineInterval

# Validate request parameters
request = KlineRequest(
    symbol="BTCUSDT",
    interval=KlineInterval.HOUR_1,
    startTime=1707377520000,
    limit=100
)

# Convert to query parameters
params = request.model_dump(by_alias=True, exclude_none=True)
# Returns: {"symbol": "BTCUSDT", "interval": "1h", "startTime": 1707377520000, "limit": 100}
```

## Model Categories

### 1. Enumerations

- **ContractType**: PERPETUAL, CURRENT_QUARTER, etc.
- **ContractStatus**: TRADING, DELIVERING, etc.
- **KlineInterval**: 1m, 5m, 1h, 1d, etc.
- **StatisticsPeriod**: For historical data queries
- **OrderType**: LIMIT, MARKET, STOP, etc.
- **TimeInForce**: GTC, IOC, FOK, GTX, GTD

### 2. Basic Endpoints

- **PingResponse**: Test connectivity
- **ServerTimeResponse**: Server timestamp

### 3. Exchange Information

- **ExchangeInfoResponse**: Full exchange info
- **SymbolInfo**: Symbol/contract details
- **Asset**: Asset configuration
- **RateLimit**: API rate limits
- **SymbolFilter**: Trading filters (price, lot size, etc.)

### 4. Order Book

- **OrderBookResponse**: Depth/order book data
- **RPIOrderBookResponse**: RPI-specific order book

### 5. Trades

- **Trade**: Individual trade
- **AggregatedTrade**: Compressed aggregate trades

### 6. Klines (Candlesticks)

- **Kline**: Standard kline data
- **IndexPriceKline**: Index price klines
- **MarkPriceKline**: Mark price klines
- **PremiumIndexKline**: Premium index klines

### 7. Mark Price & Funding

- **MarkPrice**: Current mark price and funding info
- **FundingRateHistory**: Historical funding rates
- **FundingRateInfo**: Funding rate configuration

### 8. Tickers

- **Ticker24hr**: 24-hour price statistics
- **TickerPrice**: Latest price
- **BookTicker**: Best bid/ask prices

### 9. Open Interest

- **OpenInterest**: Current open interest
- **OpenInterestStatistics**: Historical open interest

### 10. Long/Short Ratios

- **TopTraderLongShortPositionRatio**: Top trader positions
- **TopTraderLongShortAccountRatio**: Top trader accounts
- **GlobalLongShortAccountRatio**: Global account ratios

### 11. Taker Volume

- **TakerBuySellVolume**: Taker buy/sell volume ratio

### 12. Basis Data

- **Basis**: Futures vs spot basis

### 13. Delivery Price

- **DeliveryPrice**: Quarterly contract settlement prices

### 14. Index Information

- **CompositeIndexInfo**: Composite index components
- **IndexPriceConstituents**: Index constituent exchanges
- **AssetIndex**: Multi-asset mode index

## API Endpoint Coverage

All 31 Binance USDS-Margined Futures market data endpoints:

1. ✅ Test Connectivity (`/fapi/v1/ping`)
2. ✅ Check Server Time (`/fapi/v1/time`)
3. ✅ Exchange Information (`/fapi/v1/exchangeInfo`)
4. ✅ Order Book (`/fapi/v1/depth`)
5. ✅ RPI Order Book (`/fapi/v1/rpiDepth`)
6. ✅ Recent Trades (`/fapi/v1/trades`)
7. ✅ Old Trades (`/fapi/v1/historicalTrades`)
8. ✅ Aggregate Trades (`/fapi/v1/aggTrades`)
9. ✅ Kline/Candlestick Data (`/fapi/v1/klines`)
10. ✅ Continuous Contract Klines (`/fapi/v1/continuousKlines`)
11. ✅ Index Price Klines (`/fapi/v1/indexPriceKlines`)
12. ✅ Mark Price Klines (`/fapi/v1/markPriceKlines`)
13. ✅ Premium Index Klines (`/fapi/v1/premiumIndexKlines`)
14. ✅ Mark Price (`/fapi/v1/premiumIndex`)
15. ✅ Funding Rate History (`/fapi/v1/fundingRate`)
16. ✅ Funding Rate Info (`/fapi/v1/fundingInfo`)
17. ✅ 24hr Ticker Price Change (`/fapi/v1/ticker/24hr`)
18. ✅ Symbol Price Ticker (`/fapi/v2/ticker/price`)
19. ✅ Symbol Order Book Ticker (`/fapi/v1/ticker/bookTicker`)
20. ✅ Open Interest (`/fapi/v1/openInterest`)
21. ✅ Open Interest Statistics (`/futures/data/openInterestHist`)
22. ✅ Top Trader Long/Short Position Ratio (`/futures/data/topLongShortPositionRatio`)
23. ✅ Top Trader Long/Short Account Ratio (`/futures/data/topLongShortAccountRatio`)
24. ✅ Global Long/Short Account Ratio (`/futures/data/globalLongShortAccountRatio`)
25. ✅ Taker Buy/Sell Volume (`/futures/data/takerlongshortRatio`)
26. ✅ Basis (`/futures/data/basis`)
27. ✅ Delivery Price (`/futures/data/delivery-price`)
28. ✅ Composite Index Symbol Information (`/fapi/v1/indexInfo`)
29. ✅ Index Price Constituents (`/fapi/v1/constituents`)
30. ✅ Multi-Asset Mode Asset Index (`/fapi/v1/assetIndex`)
31. ✅ Query Index Price Constituents (`/fapi/v1/constituents`)

## Best Practices

### 1. Use Decimal for Financial Data

All price and quantity fields use `Decimal` to avoid floating-point precision issues:

```python
from decimal import Decimal
from backend.models.market_data_model import MarkPrice

# Good - uses Decimal
mark_price = MarkPrice(
    symbol="BTCUSDT",
    markPrice=Decimal("50000.50"),
    # ...
)

# Also works - Pydantic converts strings to Decimal
mark_price = MarkPrice(
    symbol="BTCUSDT",
    markPrice="50000.50",  # String converted to Decimal
    # ...
)
```

### 2. Leverage Field Aliases

Models use snake_case in Python but accept camelCase from API:

```python
from backend.models.market_data_model import ServerTimeResponse

# API uses camelCase
data = {"serverTime": 1707377520000}
response = ServerTimeResponse(**data)

# Python uses snake_case
print(response.server_time)  # 1707377520000
```

### 3. Export for API Requests

Convert models to dict for API calls:

```python
from backend.models.market_data_model import KlineRequest, KlineInterval

request = KlineRequest(
    symbol="BTCUSDT",
    interval=KlineInterval.HOUR_1,
    limit=100
)

# Use by_alias=True for API-compatible keys
# Use exclude_none=True to omit optional fields
params = request.model_dump(by_alias=True, exclude_none=True)
```

### 4. Type Hints for Response Lists

Use the provided type aliases for list responses:

```python
from backend.models.market_data_model import (
    Ticker24hr,
    Ticker24hrListResponse,
)

def get_all_tickers() -> Ticker24hrListResponse:
    # API returns list of tickers
    data = [...]
    return [Ticker24hr(**item) for item in data]
```

## Testing

Basic validation test:

```python
import pytest
from decimal import Decimal
from backend.models.market_data_model import MarkPrice, ContractType

def test_mark_price():
    data = {
        "symbol": "BTCUSDT",
        "markPrice": "50000.50",
        "indexPrice": "50001.00",
        "estimatedSettlePrice": "50000.75",
        "lastFundingRate": "0.0001",
        "interestRate": "0.0003",
        "nextFundingTime": 1707381120000,
        "time": 1707377520000
    }
    
    mark = MarkPrice(**data)
    
    assert mark.symbol == "BTCUSDT"
    assert mark.mark_price == Decimal("50000.50")
    assert isinstance(mark.mark_price, Decimal)

def test_contract_type_enum():
    assert ContractType.PERPETUAL.value == "PERPETUAL"
    assert ContractType.CURRENT_QUARTER.value == "CURRENT_QUARTER"
```

## Reference

- [Binance Futures API Documentation](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data)
- [Pydantic Documentation](https://docs.pydantic.dev/)

## Notes

### Continuous Kline Model

The `Kline` model is reused for continuous contract klines as the response format is identical.

### Symbol Filter Union Type

`SymbolFilter` uses optional fields to represent all filter types (PRICE_FILTER, LOT_SIZE, etc.) in a single model, with `filter_type` indicating which fields are relevant.
