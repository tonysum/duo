"""
Binance Futures Models Package

This package contains Pydantic models and async client for Binance USDS-Margined Futures API.

Usage:
    ```python
    from modles import BinanceFuturesClient, OrderSide, OrderType
    from decimal import Decimal

    async with BinanceFuturesClient(api_key, secret_key) as client:
        # Get market data
        ticker = await client.get_ticker_price("BTCUSDT")

        # Place an order
        order = await client.new_order(
            symbol="BTCUSDT",
            side="BUY",
            order_type="MARKET",
            quantity=Decimal("0.001"),
        )
    ```
"""

from .client import BinanceFuturesClient, BinanceAPIError
from .trade_model import (
    # Trade Enums
    OrderSide,
    PositionSide,
    OrderType as TradeOrderType,
    TimeInForce as TradeTimeInForce,
    OrderStatus,
    WorkingType,
    NewOrderRespType,
    PriceMatch,
    SelfTradePreventionMode,
    MarginType,
    PositionMarginChangeType,
    # Trade Request Models
    NewOrderRequest,
    ModifyOrderRequest,
    CancelOrderRequest,
    QueryOrderRequest,
    AllOrdersRequest,
    OpenOrdersRequest,
    CancelAllOrdersRequest,
    AutoCancelAllOrdersRequest,
    AccountTradeListRequest,
    ChangeLeverageRequest,
    ChangeMarginTypeRequest,
    ModifyPositionMarginRequest,
    ChangePositionModeRequest,
    PositionInfoRequest,
    PlaceMultipleOrdersRequest,
    ForceOrdersRequest,
    AdlQuantileRequest,
    CommissionRateRequest,
    BatchOrderRequest,
    CancelMultipleOrdersRequest,
    # Trade Response Models
    ApiResponse,
    Order,
    NewOrderResponse,
    ModifyOrderResponse,
    CancelOrderResponse,
    AutoCancelResponse,
    AccountTrade,
    ChangeLeverageResponse,
    ModifyPositionMarginResponse,
    PositionInfo,
    PositionModeResponse,
    BatchOrderResponse,
    ForceOrder,
    AdlQuantile,
    CommissionRate,
    # Type Aliases
    OrdersResponse,
    OpenOrdersResponse,
    AccountTradesResponse,
    PositionInfoResponse,
    BatchOrdersResponse,
    ForceOrdersResponse,
    AdlQuantileResponse,
)
from .market_data_model import (
    # Enumerations
    ContractType,
    ContractStatus,
    KlineInterval,
    StatisticsPeriod,
    OrderType,
    TimeInForce,
    RateLimitType,
    RateLimitInterval,
    FilterType,
    # Base Models
    BinanceBaseModel,
    # Basic Endpoint Models
    PingResponse,
    ServerTimeResponse,
    # Exchange Information Models
    RateLimit,
    SymbolFilter,
    Asset,
    SymbolInfo,
    ExchangeInfoResponse,
    # Order Book Models
    PriceLevel,
    OrderBookResponse,
    RPIOrderBookResponse,
    # Trade Models
    Trade,
    AggregatedTrade,
    # Kline Models
    Kline,
    IndexPriceKline,
    MarkPriceKline,
    PremiumIndexKline,
    # Mark Price & Funding Rate Models
    MarkPrice,
    FundingRateHistory,
    FundingRateInfo,
    # Ticker Models
    Ticker24hr,
    TickerPrice,
    BookTicker,
    # Open Interest Models
    OpenInterest,
    OpenInterestStatistics,
    # Long/Short Ratio Models
    LongShortRatio,
    TopTraderLongShortPositionRatio,
    TopTraderLongShortAccountRatio,
    GlobalLongShortAccountRatio,
    # Taker Volume Models
    TakerBuySellVolume,
    # Basis Models
    Basis,
    # Delivery Price Models
    DeliveryPrice,
    # Index Information Models
    BaseAssetComponent,
    CompositeIndexInfo,
    IndexConstituent,
    IndexPriceConstituents,
    # Asset Index Models
    AssetIndex,
    # Request Parameter Models
    KlineRequest,
    ContinuousKlineRequest,
    DepthRequest,
    TradesRequest,
    HistoricalTradesRequest,
    AggTradesRequest,
    FundingRateRequest,
    StatisticsRequest,
    BasisRequest,
    # Type Aliases
    TradesResponse,
    AggTradesResponse,
    KlinesResponse,
    MarkPriceListResponse,
    FundingRateHistoryResponse,
    FundingRateInfoResponse,
    Ticker24hrListResponse,
    TickerPriceListResponse,
    BookTickerListResponse,
    OpenInterestStatisticsResponse,
    LongShortRatioResponse,
    TakerBuySellVolumeResponse,
    BasisResponse,
    DeliveryPriceResponse,
    CompositeIndexInfoResponse,
    AssetIndexListResponse,
)

__all__ = [
    # Enumerations
    "ContractType",
    "ContractStatus",
    "KlineInterval",
    "StatisticsPeriod",
    "OrderType",
    "TimeInForce",
    "RateLimitType",
    "RateLimitInterval",
    "FilterType",
    # Base Models
    "BinanceBaseModel",
    # Basic Endpoint Models
    "PingResponse",
    "ServerTimeResponse",
    # Exchange Information Models
    "RateLimit",
    "SymbolFilter",
    "Asset",
    "SymbolInfo",
    "ExchangeInfoResponse",
    # Order Book Models
    "PriceLevel",
    "OrderBookResponse",
    "RPIOrderBookResponse",
    # Trade Models
    "Trade",
    "AggregatedTrade",
    # Kline Models
    "Kline",
    "IndexPriceKline",
    "MarkPriceKline",
    "PremiumIndexKline",
    # Mark Price & Funding Rate Models
    "MarkPrice",
    "FundingRateHistory",
    "FundingRateInfo",
    # Ticker Models
    "Ticker24hr",
    "TickerPrice",
    "BookTicker",
    # Open Interest Models
    "OpenInterest",
    "OpenInterestStatistics",
    # Long/Short Ratio Models
    "LongShortRatio",
    "TopTraderLongShortPositionRatio",
    "TopTraderLongShortAccountRatio",
    "GlobalLongShortAccountRatio",
    # Taker Volume Models
    "TakerBuySellVolume",
    # Basis Models
    "Basis",
    # Delivery Price Models
    "DeliveryPrice",
    # Index Information Models
    "BaseAssetComponent",
    "CompositeIndexInfo",
    "IndexConstituent",
    "IndexPriceConstituents",
    # Asset Index Models
    "AssetIndex",
    # Request Parameter Models
    "KlineRequest",
    "ContinuousKlineRequest",
    "DepthRequest",
    "TradesRequest",
    "HistoricalTradesRequest",
    "AggTradesRequest",
    "FundingRateRequest",
    "StatisticsRequest",
    "BasisRequest",
    # Type Aliases
    "TradesResponse",
    "AggTradesResponse",
    "KlinesResponse",
    "MarkPriceListResponse",
    "FundingRateHistoryResponse",
    "FundingRateInfoResponse",
    "Ticker24hrListResponse",
    "TickerPriceListResponse",
    "BookTickerListResponse",
    "OpenInterestStatisticsResponse",
    "LongShortRatioResponse",
    "TakerBuySellVolumeResponse",
    "BasisResponse",
    "DeliveryPriceResponse",
    "CompositeIndexInfoResponse",
    "AssetIndexListResponse",
    # ====== Client ======
    "BinanceFuturesClient",
    "BinanceAPIError",
    # ====== Trade Enums ======
    "OrderSide",
    "PositionSide",
    "TradeOrderType",
    "TradeTimeInForce",
    "OrderStatus",
    "WorkingType",
    "NewOrderRespType",
    "PriceMatch",
    "SelfTradePreventionMode",
    "MarginType",
    "PositionMarginChangeType",
    # ====== Trade Request Models ======
    "NewOrderRequest",
    "ModifyOrderRequest",
    "CancelOrderRequest",
    "QueryOrderRequest",
    "AllOrdersRequest",
    "OpenOrdersRequest",
    "CancelAllOrdersRequest",
    "AutoCancelAllOrdersRequest",
    "AccountTradeListRequest",
    "ChangeLeverageRequest",
    "ChangeMarginTypeRequest",
    "ModifyPositionMarginRequest",
    "ChangePositionModeRequest",
    "PositionInfoRequest",
    "PlaceMultipleOrdersRequest",
    "ForceOrdersRequest",
    "AdlQuantileRequest",
    "CommissionRateRequest",
    "BatchOrderRequest",
    "CancelMultipleOrdersRequest",
    # ====== Trade Response Models ======
    "ApiResponse",
    "Order",
    "NewOrderResponse",
    "ModifyOrderResponse",
    "CancelOrderResponse",
    "AutoCancelResponse",
    "AccountTrade",
    "ChangeLeverageResponse",
    "ModifyPositionMarginResponse",
    "PositionInfo",
    "PositionModeResponse",
    "BatchOrderResponse",
    "ForceOrder",
    "AdlQuantile",
    "CommissionRate",
    # ====== Trade Type Aliases ======
    "OrdersResponse",
    "OpenOrdersResponse",
    "AccountTradesResponse",
    "PositionInfoResponse",
    "BatchOrdersResponse",
    "ForceOrdersResponse",
    "AdlQuantileResponse",
]
