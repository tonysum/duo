"""
Binance USDS-Margined Futures Trade Models

Pydantic models for Binance Futures Trade REST API requests and responses.
Reference: https://developers.binance.com/docs/derivatives/usds-margined-futures/trade/rest-api
"""

from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


# =============================================================================
# Enumerations
# =============================================================================


class OrderSide(str, Enum):
    """Order side - buy or sell."""

    BUY = "BUY"
    SELL = "SELL"


class PositionSide(str, Enum):
    """Position side for hedge mode."""

    BOTH = "BOTH"  # One-way mode
    LONG = "LONG"  # Hedge mode long
    SHORT = "SHORT"  # Hedge mode short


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


class OrderStatus(str, Enum):
    """Order status."""

    NEW = "NEW"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELED = "CANCELED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    EXPIRED_IN_MATCH = "EXPIRED_IN_MATCH"


class WorkingType(str, Enum):
    """Price type for stop orders."""

    MARK_PRICE = "MARK_PRICE"
    CONTRACT_PRICE = "CONTRACT_PRICE"


class NewOrderRespType(str, Enum):
    """Response type for new order."""

    ACK = "ACK"
    RESULT = "RESULT"


class PriceMatch(str, Enum):
    """Price match mode for limit orders."""

    NONE = "NONE"
    OPPONENT = "OPPONENT"
    OPPONENT_5 = "OPPONENT_5"
    OPPONENT_10 = "OPPONENT_10"
    OPPONENT_20 = "OPPONENT_20"
    QUEUE = "QUEUE"
    QUEUE_5 = "QUEUE_5"
    QUEUE_10 = "QUEUE_10"
    QUEUE_20 = "QUEUE_20"


class SelfTradePreventionMode(str, Enum):
    """Self trade prevention mode."""

    NONE = "NONE"
    EXPIRE_TAKER = "EXPIRE_TAKER"
    EXPIRE_MAKER = "EXPIRE_MAKER"
    EXPIRE_BOTH = "EXPIRE_BOTH"


class MarginType(str, Enum):
    """Margin type for positions."""

    ISOLATED = "ISOLATED"
    CROSSED = "CROSSED"


class PositionMarginChangeType(int, Enum):
    """Type of position margin modification."""

    ADD = 1
    REDUCE = 2


# =============================================================================
# Base Models
# =============================================================================


class BinanceBaseModel(BaseModel):
    """Base model with common configuration."""

    model_config = {"populate_by_name": True, "str_strip_whitespace": True}


class ApiResponse(BinanceBaseModel):
    """Generic API response with code and message."""

    code: int
    msg: str


# =============================================================================
# Order Request Models
# =============================================================================


class NewOrderRequest(BinanceBaseModel):
    """Request parameters for POST /fapi/v1/order - New Order."""

    symbol: str
    side: OrderSide
    type: OrderType
    position_side: PositionSide | None = Field(default=None, alias="positionSide")
    time_in_force: TimeInForce | None = Field(default=None, alias="timeInForce")
    quantity: Decimal | None = None
    reduce_only: bool | None = Field(default=None, alias="reduceOnly")
    price: Decimal | None = None
    new_client_order_id: str | None = Field(default=None, alias="newClientOrderId")
    stop_price: Decimal | None = Field(default=None, alias="stopPrice")
    close_position: bool | None = Field(default=None, alias="closePosition")
    activation_price: Decimal | None = Field(default=None, alias="activationPrice")
    callback_rate: Decimal | None = Field(default=None, alias="callbackRate")
    working_type: WorkingType | None = Field(default=None, alias="workingType")
    price_protect: bool | None = Field(default=None, alias="priceProtect")
    new_order_resp_type: NewOrderRespType | None = Field(default=None, alias="newOrderRespType")
    price_match: PriceMatch | None = Field(default=None, alias="priceMatch")
    self_trade_prevention_mode: SelfTradePreventionMode | None = Field(
        default=None, alias="selfTradePreventionMode"
    )
    good_till_date: int | None = Field(default=None, alias="goodTillDate")
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class ModifyOrderRequest(BinanceBaseModel):
    """Request parameters for PUT /fapi/v1/order - Modify Order."""

    symbol: str
    side: OrderSide
    quantity: Decimal
    price: Decimal
    order_id: int | None = Field(default=None, alias="orderId")
    orig_client_order_id: str | None = Field(default=None, alias="origClientOrderId")
    price_match: PriceMatch | None = Field(default=None, alias="priceMatch")
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class CancelOrderRequest(BinanceBaseModel):
    """Request parameters for DELETE /fapi/v1/order - Cancel Order."""

    symbol: str
    order_id: int | None = Field(default=None, alias="orderId")
    orig_client_order_id: str | None = Field(default=None, alias="origClientOrderId")
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class QueryOrderRequest(BinanceBaseModel):
    """Request parameters for GET /fapi/v1/order - Query Order."""

    symbol: str
    order_id: int | None = Field(default=None, alias="orderId")
    orig_client_order_id: str | None = Field(default=None, alias="origClientOrderId")
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class AllOrdersRequest(BinanceBaseModel):
    """Request parameters for GET /fapi/v1/allOrders - All Orders."""

    symbol: str
    order_id: int | None = Field(default=None, alias="orderId")
    start_time: int | None = Field(default=None, alias="startTime")
    end_time: int | None = Field(default=None, alias="endTime")
    limit: int | None = Field(default=None, ge=1, le=1000)
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class OpenOrdersRequest(BinanceBaseModel):
    """Request parameters for GET /fapi/v1/openOrders - Current All Open Orders."""

    symbol: str | None = None
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class CancelAllOrdersRequest(BinanceBaseModel):
    """Request parameters for DELETE /fapi/v1/allOpenOrders - Cancel All Open Orders."""

    symbol: str
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class AutoCancelAllOrdersRequest(BinanceBaseModel):
    """Request parameters for POST /fapi/v1/countdownCancelAll - Auto-Cancel All Open Orders."""

    symbol: str
    countdown_time: int = Field(alias="countdownTime", description="Countdown time in milliseconds, 0 to cancel")
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class AccountTradeListRequest(BinanceBaseModel):
    """Request parameters for GET /fapi/v1/userTrades - Account Trade List."""

    symbol: str
    order_id: int | None = Field(default=None, alias="orderId")
    start_time: int | None = Field(default=None, alias="startTime")
    end_time: int | None = Field(default=None, alias="endTime")
    from_id: int | None = Field(default=None, alias="fromId")
    limit: int | None = Field(default=None, ge=1, le=1000)
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


# =============================================================================
# Position & Margin Request Models
# =============================================================================


class ChangeLeverageRequest(BinanceBaseModel):
    """Request parameters for POST /fapi/v1/leverage - Change Initial Leverage."""

    symbol: str
    leverage: int = Field(ge=1, le=125)
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class ChangeMarginTypeRequest(BinanceBaseModel):
    """Request parameters for POST /fapi/v1/marginType - Change Margin Type."""

    symbol: str
    margin_type: MarginType = Field(alias="marginType")
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class ModifyPositionMarginRequest(BinanceBaseModel):
    """Request parameters for POST /fapi/v1/positionMargin - Modify Isolated Position Margin."""

    symbol: str
    position_side: PositionSide | None = Field(default=None, alias="positionSide")
    amount: Decimal
    type: PositionMarginChangeType
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class ChangePositionModeRequest(BinanceBaseModel):
    """Request parameters for POST /fapi/v1/positionSide/dual - Change Position Mode."""

    dual_side_position: bool = Field(alias="dualSidePosition", description="true: Hedge Mode, false: One-way Mode")
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class PositionInfoRequest(BinanceBaseModel):
    """Request parameters for GET /fapi/v3/positionRisk - Position Information."""

    symbol: str | None = None
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


# =============================================================================
# Order Response Models
# =============================================================================


class Order(BinanceBaseModel):
    """Order information - response for order queries."""

    symbol: str
    order_id: int = Field(alias="orderId")
    client_order_id: str = Field(alias="clientOrderId")
    price: Decimal
    orig_qty: Decimal = Field(alias="origQty")
    executed_qty: Decimal = Field(alias="executedQty")
    cum_qty: Decimal = Field(alias="cumQty")
    cum_quote: Decimal = Field(alias="cumQuote")
    status: OrderStatus
    time_in_force: TimeInForce = Field(alias="timeInForce")
    type: OrderType
    orig_type: OrderType = Field(alias="origType")
    side: OrderSide
    position_side: PositionSide = Field(alias="positionSide")
    stop_price: Decimal = Field(alias="stopPrice")
    working_type: WorkingType = Field(alias="workingType")
    price_protect: bool = Field(alias="priceProtect")
    reduce_only: bool = Field(alias="reduceOnly")
    close_position: bool = Field(alias="closePosition")
    time: int | None = None
    update_time: int = Field(alias="updateTime")
    avg_price: Decimal = Field(alias="avgPrice")
    activate_price: Decimal | None = Field(default=None, alias="activatePrice")
    price_rate: Decimal | None = Field(default=None, alias="priceRate")
    price_match: PriceMatch = Field(default=PriceMatch.NONE, alias="priceMatch")
    self_trade_prevention_mode: SelfTradePreventionMode = Field(
        default=SelfTradePreventionMode.NONE, alias="selfTradePreventionMode"
    )
    good_till_date: int = Field(default=0, alias="goodTillDate")


class NewOrderResponse(BinanceBaseModel):
    """Response for POST /fapi/v1/order - New Order (ACK/RESULT response)."""

    symbol: str
    order_id: int = Field(alias="orderId")
    client_order_id: str = Field(alias="clientOrderId")
    price: Decimal
    orig_qty: Decimal = Field(alias="origQty")
    executed_qty: Decimal = Field(alias="executedQty")
    cum_qty: Decimal = Field(alias="cumQty")
    cum_quote: Decimal = Field(alias="cumQuote")
    status: OrderStatus
    time_in_force: TimeInForce = Field(alias="timeInForce")
    type: OrderType
    orig_type: OrderType = Field(alias="origType")
    side: OrderSide
    position_side: PositionSide = Field(alias="positionSide")
    stop_price: Decimal = Field(alias="stopPrice")
    working_type: WorkingType = Field(alias="workingType")
    price_protect: bool = Field(alias="priceProtect")
    reduce_only: bool = Field(alias="reduceOnly")
    close_position: bool = Field(alias="closePosition")
    update_time: int = Field(alias="updateTime")
    avg_price: Decimal = Field(alias="avgPrice")
    activate_price: Decimal | None = Field(default=None, alias="activatePrice")
    price_rate: Decimal | None = Field(default=None, alias="priceRate")
    price_match: PriceMatch = Field(default=PriceMatch.NONE, alias="priceMatch")
    self_trade_prevention_mode: SelfTradePreventionMode = Field(
        default=SelfTradePreventionMode.NONE, alias="selfTradePreventionMode"
    )
    good_till_date: int = Field(default=0, alias="goodTillDate")


class ModifyOrderResponse(BinanceBaseModel):
    """Response for PUT /fapi/v1/order - Modify Order."""

    symbol: str
    pair: str
    order_id: int = Field(alias="orderId")
    client_order_id: str = Field(alias="clientOrderId")
    price: Decimal
    orig_qty: Decimal = Field(alias="origQty")
    executed_qty: Decimal = Field(alias="executedQty")
    cum_qty: Decimal = Field(alias="cumQty")
    cum_base: Decimal = Field(alias="cumBase")
    status: OrderStatus
    time_in_force: TimeInForce = Field(alias="timeInForce")
    type: OrderType
    orig_type: OrderType = Field(alias="origType")
    side: OrderSide
    position_side: PositionSide = Field(alias="positionSide")
    stop_price: Decimal = Field(alias="stopPrice")
    working_type: WorkingType = Field(alias="workingType")
    price_protect: bool = Field(alias="priceProtect")
    reduce_only: bool = Field(alias="reduceOnly")
    close_position: bool = Field(alias="closePosition")
    avg_price: Decimal = Field(alias="avgPrice")
    update_time: int = Field(alias="updateTime")
    price_match: PriceMatch = Field(default=PriceMatch.NONE, alias="priceMatch")
    self_trade_prevention_mode: SelfTradePreventionMode = Field(
        default=SelfTradePreventionMode.NONE, alias="selfTradePreventionMode"
    )
    good_till_date: int = Field(default=0, alias="goodTillDate")


class CancelOrderResponse(Order):
    """Response for DELETE /fapi/v1/order - Cancel Order."""

    pass


class AutoCancelResponse(BinanceBaseModel):
    """Response for POST /fapi/v1/countdownCancelAll - Auto-Cancel All Open Orders."""

    symbol: str
    countdown_time: str = Field(alias="countdownTime")


# =============================================================================
# Account Trade Models
# =============================================================================


class AccountTrade(BinanceBaseModel):
    """Single trade in account trade list."""

    id: int
    symbol: str
    order_id: int = Field(alias="orderId")
    side: OrderSide
    position_side: PositionSide = Field(alias="positionSide")
    price: Decimal
    qty: Decimal
    quote_qty: Decimal = Field(alias="quoteQty")
    realized_pnl: Decimal = Field(alias="realizedPnl")
    commission: Decimal
    commission_asset: str = Field(alias="commissionAsset")
    time: int
    buyer: bool
    maker: bool


# =============================================================================
# Position & Margin Response Models
# =============================================================================


class ChangeLeverageResponse(BinanceBaseModel):
    """Response for POST /fapi/v1/leverage - Change Initial Leverage."""

    symbol: str
    leverage: int
    max_notional_value: Decimal = Field(alias="maxNotionalValue")


class ModifyPositionMarginResponse(BinanceBaseModel):
    """Response for POST /fapi/v1/positionMargin - Modify Isolated Position Margin."""

    code: int
    msg: str
    amount: Decimal
    type: PositionMarginChangeType


class PositionInfo(BinanceBaseModel):
    """Position information - response for GET /fapi/v3/positionRisk."""

    symbol: str
    position_side: PositionSide = Field(alias="positionSide")
    position_amt: Decimal = Field(alias="positionAmt")
    entry_price: Decimal = Field(alias="entryPrice")
    break_even_price: Decimal = Field(alias="breakEvenPrice")
    mark_price: Decimal = Field(alias="markPrice")
    unrealized_profit: Decimal = Field(alias="unRealizedProfit")
    liquidation_price: Decimal = Field(alias="liquidationPrice")
    isolated_margin: Decimal = Field(alias="isolatedMargin")
    notional: Decimal
    margin_asset: str = Field(alias="marginAsset")
    isolated_wallet: Decimal = Field(alias="isolatedWallet")
    initial_margin: Decimal = Field(alias="initialMargin")
    maint_margin: Decimal = Field(alias="maintMargin")
    position_initial_margin: Decimal = Field(alias="positionInitialMargin")
    open_order_initial_margin: Decimal = Field(alias="openOrderInitialMargin")
    adl: int
    bid_notional: Decimal = Field(alias="bidNotional")
    ask_notional: Decimal = Field(alias="askNotional")
    update_time: int = Field(alias="updateTime")


class PositionModeResponse(BinanceBaseModel):
    """Response for GET /fapi/v1/positionSide/dual - Get Current Position Mode."""

    dual_side_position: bool = Field(alias="dualSidePosition")


# =============================================================================
# Batch Order Models
# =============================================================================


class BatchOrderRequest(BinanceBaseModel):
    """Single order in batch order request."""

    symbol: str
    side: OrderSide
    type: OrderType
    position_side: PositionSide | None = Field(default=None, alias="positionSide")
    time_in_force: TimeInForce | None = Field(default=None, alias="timeInForce")
    quantity: Decimal | None = None
    reduce_only: bool | None = Field(default=None, alias="reduceOnly")
    price: Decimal | None = None
    new_client_order_id: str | None = Field(default=None, alias="newClientOrderId")
    stop_price: Decimal | None = Field(default=None, alias="stopPrice")
    activation_price: Decimal | None = Field(default=None, alias="activationPrice")
    callback_rate: Decimal | None = Field(default=None, alias="callbackRate")
    working_type: WorkingType | None = Field(default=None, alias="workingType")
    price_protect: bool | None = Field(default=None, alias="priceProtect")
    price_match: PriceMatch | None = Field(default=None, alias="priceMatch")
    self_trade_prevention_mode: SelfTradePreventionMode | None = Field(
        default=None, alias="selfTradePreventionMode"
    )
    good_till_date: int | None = Field(default=None, alias="goodTillDate")


class PlaceMultipleOrdersRequest(BinanceBaseModel):
    """Request parameters for POST /fapi/v1/batchOrders - Place Multiple Orders."""

    batch_orders: list[BatchOrderRequest] = Field(alias="batchOrders", max_length=5)
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


class BatchOrderResponse(BinanceBaseModel):
    """Response for batch order - can be success or error."""

    # Success fields
    symbol: str | None = None
    order_id: int | None = Field(default=None, alias="orderId")
    client_order_id: str | None = Field(default=None, alias="clientOrderId")
    price: Decimal | None = None
    orig_qty: Decimal | None = Field(default=None, alias="origQty")
    executed_qty: Decimal | None = Field(default=None, alias="executedQty")
    cum_qty: Decimal | None = Field(default=None, alias="cumQty")
    cum_quote: Decimal | None = Field(default=None, alias="cumQuote")
    status: OrderStatus | None = None
    time_in_force: TimeInForce | None = Field(default=None, alias="timeInForce")
    type: OrderType | None = None
    side: OrderSide | None = None
    update_time: int | None = Field(default=None, alias="updateTime")
    # Error fields
    code: int | None = None
    msg: str | None = None


class CancelMultipleOrdersRequest(BinanceBaseModel):
    """Request parameters for DELETE /fapi/v1/batchOrders - Cancel Multiple Orders."""

    symbol: str
    order_id_list: list[int] | None = Field(default=None, alias="orderIdList")
    orig_client_order_id_list: list[str] | None = Field(default=None, alias="origClientOrderIdList")
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


# =============================================================================
# Force Order Models
# =============================================================================


class ForceOrder(BinanceBaseModel):
    """Force liquidation order information."""

    symbol: str
    order_id: int = Field(alias="orderId")
    side: OrderSide
    position_side: PositionSide = Field(alias="positionSide")
    type: OrderType
    orig_type: OrderType = Field(alias="origType")
    price: Decimal
    orig_qty: Decimal = Field(alias="origQty")
    executed_qty: Decimal = Field(alias="executedQty")
    average_price: Decimal = Field(alias="averagePrice")
    status: OrderStatus
    time_in_force: TimeInForce = Field(alias="timeInForce")
    time: int
    update_time: int = Field(alias="updateTime")


class ForceOrdersRequest(BinanceBaseModel):
    """Request parameters for GET /fapi/v1/forceOrders - Query Users Force Orders."""

    symbol: str | None = None
    auto_close_type: Literal["LIQUIDATION", "ADL"] | None = Field(default=None, alias="autoCloseType")
    start_time: int | None = Field(default=None, alias="startTime")
    end_time: int | None = Field(default=None, alias="endTime")
    limit: int | None = Field(default=None, ge=1, le=100)
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


# =============================================================================
# ADL Quantile Models
# =============================================================================


class AdlQuantile(BinanceBaseModel):
    """ADL quantile estimation."""

    symbol: str
    adl_quantile: dict[str, int] = Field(alias="adlQuantile")


class AdlQuantileRequest(BinanceBaseModel):
    """Request parameters for GET /fapi/v1/adlQuantile - Position ADL Quantile Estimation."""

    symbol: str | None = None
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


# =============================================================================
# Commission Rate Models
# =============================================================================


class CommissionRate(BinanceBaseModel):
    """Commission rate for a symbol."""

    symbol: str
    maker_commission_rate: Decimal = Field(alias="makerCommissionRate")
    taker_commission_rate: Decimal = Field(alias="takerCommissionRate")


class CommissionRateRequest(BinanceBaseModel):
    """Request parameters for GET /fapi/v1/commissionRate - User Commission Rate."""

    symbol: str
    recv_window: int | None = Field(default=None, alias="recvWindow")
    timestamp: int


# =============================================================================
# Type Aliases for List Responses
# =============================================================================

OrdersResponse = list[Order]
OpenOrdersResponse = list[Order]
AccountTradesResponse = list[AccountTrade]
PositionInfoResponse = list[PositionInfo]
BatchOrdersResponse = list[BatchOrderResponse]
ForceOrdersResponse = list[ForceOrder]
AdlQuantileResponse = list[AdlQuantile]
