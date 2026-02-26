"""
Binance USDS-Margined Futures Market Data Models

Pydantic models for Binance Futures REST API responses.
Reference: https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api
"""

from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

# =============================================================================
# Enumerations
# =============================================================================


class ContractType(str, Enum):
    """Contract type for futures trading."""

    PERPETUAL = "PERPETUAL"
    CURRENT_MONTH = "CURRENT_MONTH"
    NEXT_MONTH = "NEXT_MONTH"
    CURRENT_QUARTER = "CURRENT_QUARTER"
    NEXT_QUARTER = "NEXT_QUARTER"
    PERPETUAL_DELIVERING = "PERPETUAL_DELIVERING"
    TRADIFI_PERPETUAL = "TRADIFI_PERPETUAL"


class ContractStatus(str, Enum):
    """Contract trading status."""

    PENDING_TRADING = "PENDING_TRADING"
    TRADING = "TRADING"
    PRE_DELIVERING = "PRE_DELIVERING"
    DELIVERING = "DELIVERING"
    DELIVERED = "DELIVERED"
    PRE_SETTLE = "PRE_SETTLE"
    SETTLING = "SETTLING"
    CLOSE = "CLOSE"


class KlineInterval(str, Enum):
    """Kline/Candlestick chart intervals."""

    MINUTE_1 = "1m"
    MINUTE_3 = "3m"
    MINUTE_5 = "5m"
    MINUTE_15 = "15m"
    MINUTE_30 = "30m"
    HOUR_1 = "1h"
    HOUR_2 = "2h"
    HOUR_4 = "4h"
    HOUR_6 = "6h"
    HOUR_8 = "8h"
    HOUR_12 = "12h"
    DAY_1 = "1d"
    DAY_3 = "3d"
    WEEK_1 = "1w"
    MONTH_1 = "1M"


class StatisticsPeriod(str, Enum):
    """Period for statistics endpoints."""

    MINUTE_5 = "5m"
    MINUTE_15 = "15m"
    MINUTE_30 = "30m"
    HOUR_1 = "1h"
    HOUR_2 = "2h"
    HOUR_4 = "4h"
    HOUR_6 = "6h"
    HOUR_12 = "12h"
    DAY_1 = "1d"


class OrderType(str, Enum):
    """Order types supported by the exchange."""

    LIMIT = "LIMIT"
    MARKET = "MARKET"
    STOP = "STOP"
    STOP_MARKET = "STOP_MARKET"
    TAKE_PROFIT = "TAKE_PROFIT"
    TAKE_PROFIT_MARKET = "TAKE_PROFIT_MARKET"
    TRAILING_STOP_MARKET = "TRAILING_STOP_MARKET"


class TimeInForce(str, Enum):
    """Time in force options for orders."""

    GTC = "GTC"  # Good Till Cancel
    IOC = "IOC"  # Immediate or Cancel
    FOK = "FOK"  # Fill or Kill
    GTX = "GTX"  # Good Till Crossing (Post Only)
    GTD = "GTD"  # Good Till Date


class RateLimitType(str, Enum):
    """Rate limit types."""

    REQUEST_WEIGHT = "REQUEST_WEIGHT"
    ORDERS = "ORDERS"


class RateLimitInterval(str, Enum):
    """Rate limit interval units."""

    MINUTE = "MINUTE"
    SECOND = "SECOND"
    DAY = "DAY"


class FilterType(str, Enum):
    """Symbol filter types."""

    PRICE_FILTER = "PRICE_FILTER"
    LOT_SIZE = "LOT_SIZE"
    MARKET_LOT_SIZE = "MARKET_LOT_SIZE"
    MAX_NUM_ORDERS = "MAX_NUM_ORDERS"
    MAX_NUM_ALGO_ORDERS = "MAX_NUM_ALGO_ORDERS"
    MIN_NOTIONAL = "MIN_NOTIONAL"
    PERCENT_PRICE = "PERCENT_PRICE"
    POSITION_RISK_CONTROL = "POSITION_RISK_CONTROL"


# =============================================================================
# Base Models
# =============================================================================


class BinanceBaseModel(BaseModel):
    """Base model with common configuration."""

    model_config = {"populate_by_name": True, "str_strip_whitespace": True, "extra": "ignore"}


# =============================================================================
# Basic Endpoint Models
# =============================================================================


class PingResponse(BinanceBaseModel):
    """Response for GET /fapi/v1/ping - Test connectivity."""

    pass  # Returns empty dict {}


class ServerTimeResponse(BinanceBaseModel):
    """Response for GET /fapi/v1/time - Check server time."""

    server_time: int = Field(alias="serverTime", description="Server timestamp in milliseconds")


# =============================================================================
# Exchange Information Models
# =============================================================================


class RateLimit(BinanceBaseModel):
    """Rate limit configuration."""

    rate_limit_type: RateLimitType = Field(alias="rateLimitType")
    interval: RateLimitInterval
    interval_num: int = Field(alias="intervalNum")
    limit: int


class SymbolFilter(BinanceBaseModel):
    """Symbol trading filter - union of all filter types."""

    filter_type: FilterType = Field(alias="filterType")
    # PRICE_FILTER
    min_price: Decimal | None = Field(default=None, alias="minPrice")
    max_price: Decimal | None = Field(default=None, alias="maxPrice")
    tick_size: Decimal | None = Field(default=None, alias="tickSize")
    # LOT_SIZE / MARKET_LOT_SIZE
    min_qty: Decimal | None = Field(default=None, alias="minQty")
    max_qty: Decimal | None = Field(default=None, alias="maxQty")
    step_size: Decimal | None = Field(default=None, alias="stepSize")
    # MAX_NUM_ORDERS / MAX_NUM_ALGO_ORDERS
    limit: int | None = None
    # MIN_NOTIONAL
    notional: Decimal | None = None
    # PERCENT_PRICE
    multiplier_up: Decimal | None = Field(default=None, alias="multiplierUp")
    multiplier_down: Decimal | None = Field(default=None, alias="multiplierDown")
    multiplier_decimal: int | None = Field(default=None, alias="multiplierDecimal")


class Asset(BinanceBaseModel):
    """Asset information in exchange info."""

    asset: str
    margin_available: bool = Field(alias="marginAvailable")
    auto_asset_exchange: Decimal | None = Field(default=None, alias="autoAssetExchange")


class SymbolInfo(BinanceBaseModel):
    """Symbol/contract information."""

    symbol: str
    pair: str
    contract_type: ContractType = Field(alias="contractType")
    delivery_date: int = Field(alias="deliveryDate")
    onboard_date: int = Field(alias="onboardDate")
    status: ContractStatus
    maint_margin_percent: Decimal = Field(alias="maintMarginPercent")
    required_margin_percent: Decimal = Field(alias="requiredMarginPercent")
    base_asset: str = Field(alias="baseAsset")
    quote_asset: str = Field(alias="quoteAsset")
    margin_asset: str = Field(alias="marginAsset")
    price_precision: int = Field(alias="pricePrecision")
    quantity_precision: int = Field(alias="quantityPrecision")
    base_asset_precision: int = Field(alias="baseAssetPrecision")
    quote_precision: int = Field(alias="quotePrecision")
    underlying_type: str = Field(alias="underlyingType")
    underlying_sub_type: list[str] = Field(default_factory=list, alias="underlyingSubType")
    settle_plan: int = Field(default=0, alias="settlePlan")
    trigger_protect: Decimal = Field(default=Decimal("0"), alias="triggerProtect")
    liquidation_fee: Decimal = Field(default=Decimal("0"), alias="liquidationFee")
    market_take_bound: Decimal = Field(default=Decimal("0"), alias="marketTakeBound")
    filters: list[SymbolFilter] = Field(default_factory=list)
    order_types: list[OrderType] = Field(default_factory=list, alias="OrderType")
    time_in_force: list[TimeInForce] = Field(default_factory=list, alias="timeInForce")


class ExchangeInfoResponse(BinanceBaseModel):
    """Response for GET /fapi/v1/exchangeInfo - Exchange information."""

    timezone: str
    server_time: int = Field(alias="serverTime")
    futures_type: str | None = Field(default=None, alias="futuresType")
    rate_limits: list[RateLimit] = Field(alias="rateLimits")
    exchange_filters: list = Field(default_factory=list, alias="exchangeFilters")
    assets: list[Asset]
    symbols: list[SymbolInfo]


# =============================================================================
# Order Book Models
# =============================================================================


PriceLevel = Annotated[tuple[Decimal, Decimal], Field(description="[price, quantity]")]


class OrderBookResponse(BinanceBaseModel):
    """Response for GET /fapi/v1/depth - Order book."""

    last_update_id: int = Field(alias="lastUpdateId")
    message_time: int = Field(alias="E", description="Message output time")
    transaction_time: int = Field(alias="T", description="Transaction time")
    bids: list[list[str]]  # [[price, qty], ...]
    asks: list[list[str]]  # [[price, qty], ...]


class RPIOrderBookResponse(OrderBookResponse):
    """Response for GET /fapi/v1/rpiDepth - RPI Order book."""

    pass


# =============================================================================
# Trade Models
# =============================================================================


class Trade(BinanceBaseModel):
    """Single trade information."""

    id: int
    price: Decimal
    qty: Decimal
    quote_qty: Decimal = Field(alias="quoteQty")
    time: int
    is_buyer_maker: bool = Field(alias="isBuyerMaker")
    is_rpi_trade: bool | None = Field(default=None, alias="isRPITrade")


class AggregatedTrade(BinanceBaseModel):
    """Aggregated trade information."""

    agg_trade_id: int = Field(alias="a", description="Aggregate trade ID")
    price: Decimal = Field(alias="p")
    quantity: Decimal = Field(alias="q")
    first_trade_id: int = Field(alias="f")
    last_trade_id: int = Field(alias="l")
    timestamp: int = Field(alias="T")
    is_buyer_maker: bool = Field(alias="m")


# =============================================================================
# Kline/Candlestick Models
# =============================================================================


class Kline(BinanceBaseModel):
    """Kline/Candlestick data - parsed from array response."""

    open_time: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    close_time: int
    quote_asset_volume: Decimal
    number_of_trades: int
    taker_buy_base_volume: Decimal
    taker_buy_quote_volume: Decimal

    @classmethod
    def from_array(cls, data: list) -> Kline:
        """Parse kline from API array format."""
        return cls(
            open_time=data[0],
            open=Decimal(data[1]),
            high=Decimal(data[2]),
            low=Decimal(data[3]),
            close=Decimal(data[4]),
            volume=Decimal(data[5]),
            close_time=data[6],
            quote_asset_volume=Decimal(data[7]),
            number_of_trades=data[8],
            taker_buy_base_volume=Decimal(data[9]),
            taker_buy_quote_volume=Decimal(data[10]),
        )


class IndexPriceKline(BinanceBaseModel):
    """Index price kline data - parsed from array response."""

    open_time: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    close_time: int

    @classmethod
    def from_array(cls, data: list) -> IndexPriceKline:
        """Parse index price kline from API array format."""
        return cls(
            open_time=data[0],
            open=Decimal(data[1]),
            high=Decimal(data[2]),
            low=Decimal(data[3]),
            close=Decimal(data[4]),
            close_time=data[6],
        )


class MarkPriceKline(IndexPriceKline):
    """Mark price kline data."""

    pass


class PremiumIndexKline(IndexPriceKline):
    """Premium index kline data."""

    pass


# =============================================================================
# Mark Price & Funding Rate Models
# =============================================================================


class MarkPrice(BinanceBaseModel):
    """Response for GET /fapi/v1/premiumIndex - Mark price."""

    symbol: str
    mark_price: Decimal = Field(alias="markPrice")
    index_price: Decimal = Field(alias="indexPrice")
    estimated_settle_price: Decimal = Field(alias="estimatedSettlePrice")
    last_funding_rate: Decimal = Field(alias="lastFundingRate")
    interest_rate: Decimal = Field(alias="interestRate")
    next_funding_time: int = Field(alias="nextFundingTime")
    time: int


class FundingRateHistory(BinanceBaseModel):
    """Response for GET /fapi/v1/fundingRate - Funding rate history."""

    symbol: str
    funding_rate: Decimal = Field(alias="fundingRate")
    funding_time: int = Field(alias="fundingTime")
    mark_price: Decimal | None = Field(default=None, alias="markPrice")

    @field_validator("mark_price", mode="before")
    @classmethod
    def empty_str_to_none(cls, v: object) -> object:
        """Binance returns empty string instead of null for historical records."""
        if v == "" or v is None:
            return None
        return v


class FundingRateInfo(BinanceBaseModel):
    """Response for GET /fapi/v1/fundingInfo - Funding rate info."""

    symbol: str
    adjusted_funding_rate_cap: Decimal = Field(alias="adjustedFundingRateCap")
    adjusted_funding_rate_floor: Decimal = Field(alias="adjustedFundingRateFloor")
    funding_interval_hours: int = Field(alias="fundingIntervalHours")
    disclaimer: bool = False


# =============================================================================
# Ticker Models
# =============================================================================


class Ticker24hr(BinanceBaseModel):
    """Response for GET /fapi/v1/ticker/24hr - 24hr price change statistics."""

    symbol: str
    price_change: Decimal = Field(alias="priceChange")
    price_change_percent: Decimal = Field(alias="priceChangePercent")
    weighted_avg_price: Decimal = Field(alias="weightedAvgPrice")
    last_price: Decimal = Field(alias="lastPrice")
    last_qty: Decimal = Field(alias="lastQty")
    open_price: Decimal = Field(alias="openPrice")
    high_price: Decimal = Field(alias="highPrice")
    low_price: Decimal = Field(alias="lowPrice")
    volume: Decimal
    quote_volume: Decimal = Field(alias="quoteVolume")
    open_time: int = Field(alias="openTime")
    close_time: int = Field(alias="closeTime")
    first_id: int = Field(alias="firstId")
    last_id: int = Field(alias="lastId")
    count: int


class TickerPrice(BinanceBaseModel):
    """Response for GET /fapi/v2/ticker/price - Symbol price ticker."""

    symbol: str
    price: Decimal
    time: int


class BookTicker(BinanceBaseModel):
    """Response for GET /fapi/v1/ticker/bookTicker - Symbol order book ticker."""

    symbol: str
    bid_price: Decimal = Field(alias="bidPrice")
    bid_qty: Decimal = Field(alias="bidQty")
    ask_price: Decimal = Field(alias="askPrice")
    ask_qty: Decimal = Field(alias="askQty")
    time: int


# =============================================================================
# Open Interest Models
# =============================================================================


class OpenInterest(BinanceBaseModel):
    """Response for GET /fapi/v1/openInterest - Open interest."""

    symbol: str
    open_interest: Decimal = Field(alias="openInterest")
    time: int


class OpenInterestStatistics(BinanceBaseModel):
    """Response for GET /futures/data/openInterestHist - Open interest statistics."""

    symbol: str
    sum_open_interest: Decimal = Field(alias="sumOpenInterest")
    sum_open_interest_value: Decimal = Field(alias="sumOpenInterestValue")
    timestamp: int


# =============================================================================
# Long/Short Ratio Models
# =============================================================================


class LongShortRatio(BinanceBaseModel):
    """Response for long/short ratio endpoints."""

    symbol: str
    long_short_ratio: Decimal = Field(alias="longShortRatio")
    long_account: Decimal = Field(alias="longAccount")
    short_account: Decimal = Field(alias="shortAccount")
    timestamp: int


class TopTraderLongShortPositionRatio(LongShortRatio):
    """Response for GET /futures/data/topLongShortPositionRatio."""

    pass


class TopTraderLongShortAccountRatio(LongShortRatio):
    """Response for GET /futures/data/topLongShortAccountRatio."""

    pass


class GlobalLongShortAccountRatio(LongShortRatio):
    """Response for GET /futures/data/globalLongShortAccountRatio."""

    pass


# =============================================================================
# Taker Volume Models
# =============================================================================


class TakerBuySellVolume(BinanceBaseModel):
    """Response for GET /futures/data/takerlongshortRatio - Taker buy/sell volume."""

    buy_sell_ratio: Decimal = Field(alias="buySellRatio")
    buy_vol: Decimal = Field(alias="buyVol")
    sell_vol: Decimal = Field(alias="sellVol")
    timestamp: int


# =============================================================================
# Basis Models
# =============================================================================


class Basis(BinanceBaseModel):
    """Response for GET /futures/data/basis - Basis data."""

    pair: str
    contract_type: ContractType = Field(alias="contractType")
    futures_price: Decimal = Field(alias="futuresPrice")
    index_price: Decimal = Field(alias="indexPrice")
    basis: Decimal
    basis_rate: Decimal = Field(alias="basisRate")
    annualized_basis_rate: str | None = Field(default=None, alias="annualizedBasisRate")
    timestamp: int


# =============================================================================
# Delivery Price Models
# =============================================================================


class DeliveryPrice(BinanceBaseModel):
    """Response for GET /futures/data/delivery-price - Quarterly settlement price."""

    delivery_time: int = Field(alias="deliveryTime")
    delivery_price: Decimal = Field(alias="deliveryPrice")


# =============================================================================
# Index Information Models
# =============================================================================


class BaseAssetComponent(BinanceBaseModel):
    """Base asset component in composite index."""

    base_asset: str = Field(alias="baseAsset")
    quote_asset: str = Field(alias="quoteAsset")
    weight_in_quantity: Decimal = Field(alias="weightInQuantity")
    weight_in_percentage: Decimal = Field(alias="weightInPercentage")


class CompositeIndexInfo(BinanceBaseModel):
    """Response for GET /fapi/v1/indexInfo - Composite index symbol info."""

    symbol: str
    time: int
    component: str
    base_asset_list: list[BaseAssetComponent] = Field(alias="baseAssetList")


class IndexConstituent(BinanceBaseModel):
    """Index price constituent."""

    exchange: str
    symbol: str
    price: Decimal
    weight: Decimal


class IndexPriceConstituents(BinanceBaseModel):
    """Response for GET /fapi/v1/constituents - Index price constituents."""

    symbol: str
    time: int
    constituents: list[IndexConstituent]


# =============================================================================
# Asset Index Models
# =============================================================================


class AssetIndex(BinanceBaseModel):
    """Response for GET /fapi/v1/assetIndex - Multi-assets mode asset index."""

    symbol: str
    time: int
    index: Decimal
    bid_buffer: Decimal = Field(alias="bidBuffer")
    ask_buffer: Decimal = Field(alias="askBuffer")
    bid_rate: Decimal = Field(alias="bidRate")
    ask_rate: Decimal = Field(alias="askRate")
    auto_exchange_bid_buffer: Decimal = Field(alias="autoExchangeBidBuffer")
    auto_exchange_ask_buffer: Decimal = Field(alias="autoExchangeAskBuffer")
    auto_exchange_bid_rate: Decimal = Field(alias="autoExchangeBidRate")
    auto_exchange_ask_rate: Decimal = Field(alias="autoExchangeAskRate")


# =============================================================================
# Request Parameter Models
# =============================================================================


class KlineRequest(BinanceBaseModel):
    """Request parameters for kline endpoints."""

    symbol: str
    interval: KlineInterval
    start_time: int | None = Field(default=None, alias="startTime")
    end_time: int | None = Field(default=None, alias="endTime")
    limit: int | None = Field(default=None, ge=1, le=1500)


class ContinuousKlineRequest(BinanceBaseModel):
    """Request parameters for continuous contract kline endpoint."""

    pair: str
    contract_type: ContractType = Field(alias="contractType")
    interval: KlineInterval
    start_time: int | None = Field(default=None, alias="startTime")
    end_time: int | None = Field(default=None, alias="endTime")
    limit: int | None = Field(default=None, ge=1, le=1500)


class DepthRequest(BinanceBaseModel):
    """Request parameters for order book depth endpoint."""

    symbol: str
    limit: Literal[5, 10, 20, 50, 100, 500, 1000] | None = None


class TradesRequest(BinanceBaseModel):
    """Request parameters for trades endpoints."""

    symbol: str
    limit: int | None = Field(default=None, ge=1, le=1000)


class HistoricalTradesRequest(BinanceBaseModel):
    """Request parameters for historical trades endpoint."""

    symbol: str
    limit: int | None = Field(default=None, ge=1, le=500)
    from_id: int | None = Field(default=None, alias="fromId")


class AggTradesRequest(BinanceBaseModel):
    """Request parameters for aggregate trades endpoint."""

    symbol: str
    from_id: int | None = Field(default=None, alias="fromId")
    start_time: int | None = Field(default=None, alias="startTime")
    end_time: int | None = Field(default=None, alias="endTime")
    limit: int | None = Field(default=None, ge=1, le=1000)


class FundingRateRequest(BinanceBaseModel):
    """Request parameters for funding rate endpoint."""

    symbol: str | None = None
    start_time: int | None = Field(default=None, alias="startTime")
    end_time: int | None = Field(default=None, alias="endTime")
    limit: int | None = Field(default=None, ge=1, le=1000)


class StatisticsRequest(BinanceBaseModel):
    """Request parameters for statistics endpoints (open interest hist, long/short ratio, etc.)."""

    symbol: str
    period: StatisticsPeriod
    start_time: int | None = Field(default=None, alias="startTime")
    end_time: int | None = Field(default=None, alias="endTime")
    limit: int | None = Field(default=None, ge=1, le=500)


class BasisRequest(BinanceBaseModel):
    """Request parameters for basis endpoint."""

    pair: str
    contract_type: ContractType = Field(alias="contractType")
    period: StatisticsPeriod
    start_time: int | None = Field(default=None, alias="startTime")
    end_time: int | None = Field(default=None, alias="endTime")
    limit: int = Field(ge=1, le=500)


# =============================================================================
# Type Aliases for List Responses
# =============================================================================

TradesResponse = list[Trade]
AggTradesResponse = list[AggregatedTrade]
KlinesResponse = list[list]  # Raw array format, use Kline.from_array() to parse
MarkPriceListResponse = list[MarkPrice]
FundingRateHistoryResponse = list[FundingRateHistory]
FundingRateInfoResponse = list[FundingRateInfo]
Ticker24hrListResponse = list[Ticker24hr]
TickerPriceListResponse = list[TickerPrice]
BookTickerListResponse = list[BookTicker]
OpenInterestStatisticsResponse = list[OpenInterestStatistics]
LongShortRatioResponse = list[LongShortRatio]
TakerBuySellVolumeResponse = list[TakerBuySellVolume]
BasisResponse = list[Basis]
DeliveryPriceResponse = list[DeliveryPrice]
CompositeIndexInfoResponse = list[CompositeIndexInfo]
AssetIndexListResponse = list[AssetIndex]
