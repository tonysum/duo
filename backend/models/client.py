"""
Binance USDS-Margined Futures API Client

A complete async client for Binance Futures REST API.
Reference: https://developers.binance.com/docs/derivatives/usds-margined-futures/general-info
"""

from __future__ import annotations

import hashlib
import hmac
import time
from decimal import Decimal
from typing import Any, TypeVar
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel

from .trade_model import (
    AccountTrade,
    AccountTradesResponse,
    AdlQuantile,
    AdlQuantileResponse,
    AutoCancelResponse,
    CancelOrderResponse,
    ChangeLeverageResponse,
    CommissionRate,
    ForceOrder,
    ForceOrdersResponse,
    ModifyOrderResponse,
    ModifyPositionMarginResponse,
    NewOrderResponse,
    OpenOrdersResponse,
    Order,
    OrdersResponse,
    PositionInfo,
    PositionInfoResponse,
    PositionModeResponse,
    ApiResponse,
)
from .market_data_model import (
    ServerTimeResponse,
    ExchangeInfoResponse,
    OrderBookResponse,
    Trade,
    AggregatedTrade,
    Kline,
    MarkPrice,
    FundingRateHistory,
    FundingRateInfo,
    Ticker24hr,
    TickerPrice,
    BookTicker,
    OpenInterest,
    OpenInterestStatistics,
    LongShortRatio,
    TakerBuySellVolume,
    Basis,
    DeliveryPrice,
    CompositeIndexInfo,
    IndexPriceConstituents,
    AssetIndex,
)

T = TypeVar("T", bound=BaseModel)


class BinanceAPIError(Exception):
    """Binance API error with code and message."""

    def __init__(self, code: int, msg: str):
        self.code = code
        self.msg = msg
        super().__init__(f"Binance API Error [{code}]: {msg}")


class BinanceFuturesClient:
    """
    Async client for Binance USDS-Margined Futures API.

    Example:
        ```python
        async with BinanceFuturesClient(api_key, secret_key) as client:
            # Market data (no authentication required)
            ticker = await client.get_ticker_price("BTCUSDT")

            # Trade operations (authentication required)
            order = await client.new_order(
                symbol="BTCUSDT",
                side="BUY",
                order_type="LIMIT",
                quantity=Decimal("0.001"),
                price=Decimal("50000"),
                time_in_force="GTC",
            )
        ```
    """

    # Base URLs
    BASE_URL = "https://fapi.binance.com"
    TESTNET_URL = "https://testnet.binancefuture.com"

    def __init__(
        self,
        api_key: str | None = None,
        secret_key: str | None = None,
        testnet: bool = False,
        recv_window: int = 5000,
        timeout: float = 30.0,
    ):
        """
        Initialize Binance Futures client.

        Args:
            api_key: Binance API key (required for authenticated endpoints)
            secret_key: Binance secret key (required for signed endpoints)
            testnet: Use testnet instead of production
            recv_window: Request validity window in milliseconds
            timeout: HTTP request timeout in seconds
        """
        self.api_key = api_key
        self.secret_key = secret_key
        self.base_url = self.TESTNET_URL if testnet else self.BASE_URL
        self.recv_window = recv_window
        self.timeout = timeout
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "BinanceFuturesClient":
        """Async context manager entry."""
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout,
            headers={"X-MBX-APIKEY": self.api_key} if self.api_key else {},
        )
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """Async context manager exit."""
        if self._client:
            await self._client.aclose()
            self._client = None

    @property
    def client(self) -> httpx.AsyncClient:
        """Get HTTP client, ensuring it's initialized."""
        if self._client is None:
            raise RuntimeError("Client not initialized. Use 'async with' context manager.")
        return self._client

    def _get_timestamp(self) -> int:
        """Get current timestamp in milliseconds."""
        return int(time.time() * 1000)

    def _generate_signature(self, params: dict[str, Any]) -> str:
        """
        Generate HMAC SHA256 signature for request parameters.

        Args:
            params: Request parameters to sign

        Returns:
            Hex-encoded signature string
        """
        if not self.secret_key:
            raise ValueError("Secret key required for signed requests")

        query_string = urlencode(params)
        signature = hmac.new(
            self.secret_key.encode("utf-8"),
            query_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return signature

    def _prepare_params(
        self,
        params: dict[str, Any] | None = None,
        signed: bool = False,
    ) -> dict[str, Any]:
        """
        Prepare request parameters, optionally adding signature.

        Args:
            params: Raw request parameters
            signed: Whether to add timestamp and signature

        Returns:
            Prepared parameters dictionary
        """
        result = {}
        if params:
            for key, value in params.items():
                if value is not None:
                    if isinstance(value, bool):
                        result[key] = str(value).lower()
                    elif isinstance(value, Decimal):
                        result[key] = str(value)
                    elif isinstance(value, list):
                        result[key] = str(value)
                    else:
                        result[key] = value

        if signed:
            result["timestamp"] = self._get_timestamp()
            if self.recv_window:
                result["recvWindow"] = self.recv_window
            result["signature"] = self._generate_signature(result)

        return result

    async def _request(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        signed: bool = False,
    ) -> Any:
        """
        Make HTTP request to Binance API.

        Args:
            method: HTTP method (GET, POST, PUT, DELETE)
            endpoint: API endpoint path
            params: Request parameters
            signed: Whether request requires signature

        Returns:
            JSON response data

        Raises:
            BinanceAPIError: If API returns an error
            httpx.HTTPStatusError: If HTTP request fails
        """
        prepared_params = self._prepare_params(params, signed)

        if method == "GET":
            response = await self.client.get(endpoint, params=prepared_params)
        elif method == "POST":
            response = await self.client.post(endpoint, params=prepared_params)
        elif method == "PUT":
            response = await self.client.put(endpoint, params=prepared_params)
        elif method == "DELETE":
            response = await self.client.delete(endpoint, params=prepared_params)
        else:
            raise ValueError(f"Unsupported HTTP method: {method}")

        # Check for HTTP errors
        response.raise_for_status()

        data = response.json()

        # Check for API errors
        if isinstance(data, dict) and "code" in data and data["code"] < 0:
            raise BinanceAPIError(data["code"], data.get("msg", "Unknown error"))

        return data

    # =========================================================================
    # Market Data Endpoints (No Authentication Required)
    # =========================================================================

    async def ping(self) -> bool:
        """
        Test connectivity to the API.

        Returns:
            True if connection successful
        """
        await self._request("GET", "/fapi/v1/ping")
        return True

    async def get_server_time(self) -> ServerTimeResponse:
        """
        Get server time.

        Returns:
            Server timestamp
        """
        data = await self._request("GET", "/fapi/v1/time")
        return ServerTimeResponse.model_validate(data)

    async def get_exchange_info(self) -> ExchangeInfoResponse:
        """
        Get exchange trading rules and symbol information.

        Returns:
            Exchange information including symbols, rate limits, filters
        """
        data = await self._request("GET", "/fapi/v1/exchangeInfo")
        return ExchangeInfoResponse.model_validate(data)

    async def get_order_book(self, symbol: str, limit: int | None = None) -> OrderBookResponse:
        """
        Get order book depth.

        Args:
            symbol: Trading pair symbol (e.g., "BTCUSDT")
            limit: Depth limit (5, 10, 20, 50, 100, 500, 1000)

        Returns:
            Order book with bids and asks
        """
        params: dict[str, Any] = {"symbol": symbol}
        if limit:
            params["limit"] = limit
        data = await self._request("GET", "/fapi/v1/depth", params)
        return OrderBookResponse.model_validate(data)

    async def get_recent_trades(self, symbol: str, limit: int | None = None) -> list[Trade]:
        """
        Get recent trades.

        Args:
            symbol: Trading pair symbol
            limit: Number of trades (default 500, max 1000)

        Returns:
            List of recent trades
        """
        params: dict[str, Any] = {"symbol": symbol}
        if limit:
            params["limit"] = limit
        data = await self._request("GET", "/fapi/v1/trades", params)
        return [Trade.model_validate(t) for t in data]

    async def get_agg_trades(
        self,
        symbol: str,
        from_id: int | None = None,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int | None = None,
    ) -> list[AggregatedTrade]:
        """
        Get compressed/aggregate trades.

        Args:
            symbol: Trading pair symbol
            from_id: Trade ID to fetch from
            start_time: Start timestamp in milliseconds
            end_time: End timestamp in milliseconds
            limit: Number of trades (max 1000)

        Returns:
            List of aggregated trades
        """
        params: dict[str, Any] = {"symbol": symbol}
        if from_id:
            params["fromId"] = from_id
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if limit:
            params["limit"] = limit
        data = await self._request("GET", "/fapi/v1/aggTrades", params)
        return [AggregatedTrade.model_validate(t) for t in data]

    async def get_klines(
        self,
        symbol: str,
        interval: str,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int | None = None,
    ) -> list[Kline]:
        """
        Get kline/candlestick data.

        Args:
            symbol: Trading pair symbol
            interval: Kline interval (1m, 3m, 5m, 15m, 30m, 1h, 2h, 4h, 6h, 8h, 12h, 1d, 3d, 1w, 1M)
            start_time: Start timestamp in milliseconds
            end_time: End timestamp in milliseconds
            limit: Number of klines (max 1500)

        Returns:
            List of klines
        """
        params: dict[str, Any] = {"symbol": symbol, "interval": interval}
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if limit:
            params["limit"] = limit
        data = await self._request("GET", "/fapi/v1/klines", params)
        return [Kline.from_array(k) for k in data]

    async def get_continuous_klines(
        self,
        pair: str,
        contract_type: str,
        interval: str,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int | None = None,
    ) -> list[Kline]:
        """
        Get continuous contract kline data.

        Args:
            pair: Trading pair (e.g., "BTCUSDT")
            contract_type: PERPETUAL, CURRENT_QUARTER, NEXT_QUARTER
            interval: Kline interval
            start_time: Start timestamp
            end_time: End timestamp
            limit: Number of klines

        Returns:
            List of klines
        """
        params: dict[str, Any] = {"pair": pair, "contractType": contract_type, "interval": interval}
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if limit:
            params["limit"] = limit
        data = await self._request("GET", "/fapi/v1/continuousKlines", params)
        return [Kline.from_array(k) for k in data]

    async def get_mark_price(self, symbol: str | None = None) -> MarkPrice | list[MarkPrice]:
        """
        Get mark price and funding rate.

        Args:
            symbol: Trading pair symbol (optional, returns all if not specified)

        Returns:
            Mark price info (single or list)
        """
        params: dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol
        data = await self._request("GET", "/fapi/v1/premiumIndex", params)
        if isinstance(data, list):
            return [MarkPrice.model_validate(m) for m in data]
        return MarkPrice.model_validate(data)

    async def get_funding_rate(
        self,
        symbol: str | None = None,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int | None = None,
    ) -> list[FundingRateHistory]:
        """
        Get funding rate history.

        Args:
            symbol: Trading pair symbol
            start_time: Start timestamp
            end_time: End timestamp
            limit: Number of records (max 1000)

        Returns:
            List of funding rate records
        """
        params: dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if limit:
            params["limit"] = limit
        data = await self._request("GET", "/fapi/v1/fundingRate", params)
        return [FundingRateHistory.model_validate(f) for f in data]

    async def get_funding_info(self) -> list[FundingRateInfo]:
        """
        Get funding rate info for all symbols.

        Returns:
            List of funding rate info
        """
        data = await self._request("GET", "/fapi/v1/fundingInfo")
        return [FundingRateInfo.model_validate(f) for f in data]

    async def get_ticker_24hr(self, symbol: str | None = None) -> Ticker24hr | list[Ticker24hr]:
        """
        Get 24hr price change statistics.

        Args:
            symbol: Trading pair symbol (optional)

        Returns:
            24hr ticker data
        """
        params: dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol
        data = await self._request("GET", "/fapi/v1/ticker/24hr", params)
        if isinstance(data, list):
            return [Ticker24hr.model_validate(t) for t in data]
        return Ticker24hr.model_validate(data)

    async def get_ticker_price(self, symbol: str | None = None) -> TickerPrice | list[TickerPrice]:
        """
        Get latest price for symbol(s).

        Args:
            symbol: Trading pair symbol (optional)

        Returns:
            Price ticker data
        """
        params: dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol
        data = await self._request("GET", "/fapi/v2/ticker/price", params)
        if isinstance(data, list):
            return [TickerPrice.model_validate(t) for t in data]
        return TickerPrice.model_validate(data)

    async def get_book_ticker(self, symbol: str | None = None) -> BookTicker | list[BookTicker]:
        """
        Get best price/qty on the order book.

        Args:
            symbol: Trading pair symbol (optional)

        Returns:
            Book ticker data
        """
        params: dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol
        data = await self._request("GET", "/fapi/v1/ticker/bookTicker", params)
        if isinstance(data, list):
            return [BookTicker.model_validate(t) for t in data]
        return BookTicker.model_validate(data)

    async def get_open_interest(self, symbol: str) -> OpenInterest:
        """
        Get current open interest.

        Args:
            symbol: Trading pair symbol

        Returns:
            Open interest data
        """
        data = await self._request("GET", "/fapi/v1/openInterest", {"symbol": symbol})
        return OpenInterest.model_validate(data)

    async def get_open_interest_hist(
        self,
        symbol: str,
        period: str,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int | None = None,
    ) -> list[OpenInterestStatistics]:
        """
        Get open interest statistics history.

        Args:
            symbol: Trading pair symbol
            period: "5m","15m","30m","1h","2h","4h","6h","12h","1d"
            start_time: Start timestamp
            end_time: End timestamp
            limit: Number of records

        Returns:
            List of open interest statistics
        """
        params: dict[str, Any] = {"symbol": symbol, "period": period}
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if limit:
            params["limit"] = limit
        data = await self._request("GET", "/futures/data/openInterestHist", params)
        return [OpenInterestStatistics.model_validate(o) for o in data]

    async def get_top_long_short_position_ratio(
        self,
        symbol: str,
        period: str,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int | None = None,
    ) -> list[LongShortRatio]:
        """
        Get top trader long/short ratio (positions).

        Args:
            symbol: Trading pair symbol
            period: Statistics period
            start_time: Start timestamp
            end_time: End timestamp
            limit: Number of records

        Returns:
            List of long/short ratio data
        """
        params: dict[str, Any] = {"symbol": symbol, "period": period}
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if limit:
            params["limit"] = limit
        data = await self._request("GET", "/futures/data/topLongShortPositionRatio", params)
        return [LongShortRatio.model_validate(r) for r in data]

    async def get_global_long_short_ratio(
        self,
        symbol: str,
        period: str,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int | None = None,
    ) -> list[LongShortRatio]:
        """
        Get global long/short account ratio.

        Args:
            symbol: Trading pair symbol
            period: Statistics period
            start_time: Start timestamp
            end_time: End timestamp
            limit: Number of records

        Returns:
            List of long/short ratio data
        """
        params: dict[str, Any] = {"symbol": symbol, "period": period}
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if limit:
            params["limit"] = limit
        data = await self._request("GET", "/futures/data/globalLongShortAccountRatio", params)
        return [LongShortRatio.model_validate(r) for r in data]

    async def get_taker_buy_sell_volume(
        self,
        symbol: str,
        period: str,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int | None = None,
    ) -> list[TakerBuySellVolume]:
        """
        Get taker buy/sell volume.

        Args:
            symbol: Trading pair symbol
            period: Statistics period
            start_time: Start timestamp
            end_time: End timestamp
            limit: Number of records

        Returns:
            List of taker volume data
        """
        params: dict[str, Any] = {"symbol": symbol, "period": period}
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if limit:
            params["limit"] = limit
        data = await self._request("GET", "/futures/data/takerlongshortRatio", params)
        return [TakerBuySellVolume.model_validate(v) for v in data]

    async def get_basis(
        self,
        pair: str,
        contract_type: str,
        period: str,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int | None = None,
    ) -> list[Basis]:
        """
        Get basis data.

        Args:
            pair: Trading pair
            contract_type: PERPETUAL, CURRENT_QUARTER, NEXT_QUARTER
            period: Statistics period
            start_time: Start timestamp
            end_time: End timestamp
            limit: Number of records

        Returns:
            List of basis data
        """
        params: dict[str, Any] = {"pair": pair, "contractType": contract_type, "period": period}
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if limit:
            params["limit"] = limit
        data = await self._request("GET", "/futures/data/basis", params)
        return [Basis.model_validate(b) for b in data]

    # =========================================================================
    # Trade Endpoints (Authentication Required)
    # =========================================================================

    async def new_order(
        self,
        symbol: str,
        side: str,
        order_type: str,
        quantity: Decimal | None = None,
        price: Decimal | None = None,
        position_side: str | None = None,
        time_in_force: str | None = None,
        reduce_only: bool | None = None,
        new_client_order_id: str | None = None,
        stop_price: Decimal | None = None,
        close_position: bool | None = None,
        activation_price: Decimal | None = None,
        callback_rate: Decimal | None = None,
        working_type: str | None = None,
        price_protect: bool | None = None,
        new_order_resp_type: str | None = None,
        price_match: str | None = None,
        self_trade_prevention_mode: str | None = None,
        good_till_date: int | None = None,
    ) -> NewOrderResponse:
        """
        Place a new order.

        Args:
            symbol: Trading pair symbol (e.g., "BTCUSDT")
            side: "BUY" or "SELL"
            order_type: "LIMIT", "MARKET", "STOP", "STOP_MARKET", "TAKE_PROFIT",
                       "TAKE_PROFIT_MARKET", "TRAILING_STOP_MARKET"
            quantity: Order quantity
            price: Order price (required for LIMIT orders)
            position_side: "BOTH", "LONG", "SHORT" (required for hedge mode)
            time_in_force: "GTC", "IOC", "FOK", "GTX", "GTD"
            reduce_only: Reduce only flag
            new_client_order_id: Custom order ID
            stop_price: Stop price for stop orders
            close_position: Close all position flag
            activation_price: Activation price for trailing stop
            callback_rate: Callback rate for trailing stop
            working_type: "MARK_PRICE" or "CONTRACT_PRICE"
            price_protect: Price protection flag
            new_order_resp_type: "ACK" or "RESULT"
            price_match: Price match mode
            self_trade_prevention_mode: STP mode
            good_till_date: GTD timestamp

        Returns:
            New order response

        Example:
            ```python
            # Market order
            order = await client.new_order(
                symbol="BTCUSDT",
                side="BUY",
                order_type="MARKET",
                quantity=Decimal("0.001"),
            )

            # Limit order
            order = await client.new_order(
                symbol="BTCUSDT",
                side="BUY",
                order_type="LIMIT",
                quantity=Decimal("0.001"),
                price=Decimal("50000"),
                time_in_force="GTC",
            )
            ```
        """
        params: dict[str, Any] = {
            "symbol": symbol,
            "side": side,
            "type": order_type,
        }
        if quantity is not None:
            params["quantity"] = str(quantity)
        if price is not None:
            params["price"] = str(price)
        if position_side:
            params["positionSide"] = position_side
        if time_in_force:
            params["timeInForce"] = time_in_force
        if reduce_only is not None:
            params["reduceOnly"] = str(reduce_only).lower()
        if new_client_order_id:
            params["newClientOrderId"] = new_client_order_id
        if stop_price is not None:
            params["stopPrice"] = str(stop_price)
        if close_position is not None:
            params["closePosition"] = str(close_position).lower()
        if activation_price is not None:
            params["activationPrice"] = str(activation_price)
        if callback_rate is not None:
            params["callbackRate"] = str(callback_rate)
        if working_type:
            params["workingType"] = working_type
        if price_protect is not None:
            params["priceProtect"] = str(price_protect).lower()
        if new_order_resp_type:
            params["newOrderRespType"] = new_order_resp_type
        if price_match:
            params["priceMatch"] = price_match
        if self_trade_prevention_mode:
            params["selfTradePreventionMode"] = self_trade_prevention_mode
        if good_till_date:
            params["goodTillDate"] = good_till_date

        data = await self._request("POST", "/fapi/v1/order", params, signed=True)
        return NewOrderResponse.model_validate(data)

    async def modify_order(
        self,
        symbol: str,
        side: str,
        quantity: Decimal,
        price: Decimal,
        order_id: int | None = None,
        orig_client_order_id: str | None = None,
        price_match: str | None = None,
    ) -> ModifyOrderResponse:
        """
        Modify an existing LIMIT order.

        Args:
            symbol: Trading pair symbol
            side: Order side
            quantity: New quantity
            price: New price
            order_id: Order ID to modify
            orig_client_order_id: Client order ID to modify
            price_match: Price match mode

        Returns:
            Modified order response
        """
        params: dict[str, Any] = {
            "symbol": symbol,
            "side": side,
            "quantity": str(quantity),
            "price": str(price),
        }
        if order_id:
            params["orderId"] = order_id
        if orig_client_order_id:
            params["origClientOrderId"] = orig_client_order_id
        if price_match:
            params["priceMatch"] = price_match

        data = await self._request("PUT", "/fapi/v1/order", params, signed=True)
        return ModifyOrderResponse.model_validate(data)

    async def cancel_order(
        self,
        symbol: str,
        order_id: int | None = None,
        orig_client_order_id: str | None = None,
    ) -> CancelOrderResponse:
        """
        Cancel an active order.

        Args:
            symbol: Trading pair symbol
            order_id: Order ID to cancel
            orig_client_order_id: Client order ID to cancel

        Returns:
            Cancelled order response
        """
        params: dict[str, Any] = {"symbol": symbol}
        if order_id:
            params["orderId"] = order_id
        if orig_client_order_id:
            params["origClientOrderId"] = orig_client_order_id

        data = await self._request("DELETE", "/fapi/v1/order", params, signed=True)
        return CancelOrderResponse.model_validate(data)

    async def cancel_all_orders(self, symbol: str) -> ApiResponse:
        """
        Cancel all open orders on a symbol.

        Args:
            symbol: Trading pair symbol

        Returns:
            API response with status
        """
        data = await self._request("DELETE", "/fapi/v1/allOpenOrders", {"symbol": symbol}, signed=True)
        return ApiResponse.model_validate(data)

    async def auto_cancel_all_orders(self, symbol: str, countdown_time: int) -> AutoCancelResponse:
        """
        Set auto-cancel countdown for all orders.

        Args:
            symbol: Trading pair symbol
            countdown_time: Countdown in milliseconds (0 to cancel timer)

        Returns:
            Auto-cancel response
        """
        params: dict[str, Any] = {"symbol": symbol, "countdownTime": countdown_time}
        data = await self._request("POST", "/fapi/v1/countdownCancelAll", params, signed=True)
        return AutoCancelResponse.model_validate(data)

    async def get_order(
        self,
        symbol: str,
        order_id: int | None = None,
        orig_client_order_id: str | None = None,
    ) -> Order:
        """
        Query order status.

        Args:
            symbol: Trading pair symbol
            order_id: Order ID
            orig_client_order_id: Client order ID

        Returns:
            Order details
        """
        params: dict[str, Any] = {"symbol": symbol}
        if order_id:
            params["orderId"] = order_id
        if orig_client_order_id:
            params["origClientOrderId"] = orig_client_order_id

        data = await self._request("GET", "/fapi/v1/order", params, signed=True)
        return Order.model_validate(data)

    async def get_open_orders(self, symbol: str | None = None) -> OpenOrdersResponse:
        """
        Get all open orders.

        Args:
            symbol: Trading pair symbol (optional, returns all if not specified)

        Returns:
            List of open orders
        """
        params: dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol
        data = await self._request("GET", "/fapi/v1/openOrders", params, signed=True)
        return [Order.model_validate(o) for o in data]

    async def get_all_orders(
        self,
        symbol: str,
        order_id: int | None = None,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int | None = None,
    ) -> OrdersResponse:
        """
        Get all orders (active, canceled, filled).

        Args:
            symbol: Trading pair symbol
            order_id: Order ID to start from
            start_time: Start timestamp
            end_time: End timestamp
            limit: Number of orders (max 1000)

        Returns:
            List of orders
        """
        params: dict[str, Any] = {"symbol": symbol}
        if order_id:
            params["orderId"] = order_id
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if limit:
            params["limit"] = limit

        data = await self._request("GET", "/fapi/v1/allOrders", params, signed=True)
        return [Order.model_validate(o) for o in data]

    async def get_account_trades(
        self,
        symbol: str,
        order_id: int | None = None,
        start_time: int | None = None,
        end_time: int | None = None,
        from_id: int | None = None,
        limit: int | None = None,
    ) -> AccountTradesResponse:
        """
        Get account trade history.

        Args:
            symbol: Trading pair symbol
            order_id: Filter by order ID
            start_time: Start timestamp
            end_time: End timestamp
            from_id: Trade ID to start from
            limit: Number of trades (max 1000)

        Returns:
            List of trades
        """
        params: dict[str, Any] = {"symbol": symbol}
        if order_id:
            params["orderId"] = order_id
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if from_id:
            params["fromId"] = from_id
        if limit:
            params["limit"] = limit

        data = await self._request("GET", "/fapi/v1/userTrades", params, signed=True)
        return [AccountTrade.model_validate(t) for t in data]

    # =========================================================================
    # Position & Margin Endpoints
    # =========================================================================

    async def change_leverage(self, symbol: str, leverage: int) -> ChangeLeverageResponse:
        """
        Change initial leverage for a symbol.

        Args:
            symbol: Trading pair symbol
            leverage: Target leverage (1-125)

        Returns:
            Leverage change response
        """
        params: dict[str, Any] = {"symbol": symbol, "leverage": leverage}
        data = await self._request("POST", "/fapi/v1/leverage", params, signed=True)
        return ChangeLeverageResponse.model_validate(data)

    async def change_margin_type(self, symbol: str, margin_type: str) -> ApiResponse:
        """
        Change margin type for a symbol.

        Args:
            symbol: Trading pair symbol
            margin_type: "ISOLATED" or "CROSSED"

        Returns:
            API response
        """
        params: dict[str, Any] = {"symbol": symbol, "marginType": margin_type}
        data = await self._request("POST", "/fapi/v1/marginType", params, signed=True)
        return ApiResponse.model_validate(data)

    async def modify_position_margin(
        self,
        symbol: str,
        amount: Decimal,
        margin_type: int,
        position_side: str | None = None,
    ) -> ModifyPositionMarginResponse:
        """
        Modify isolated position margin.

        Args:
            symbol: Trading pair symbol
            amount: Margin amount
            margin_type: 1 for add, 2 for reduce
            position_side: Position side for hedge mode

        Returns:
            Margin modification response
        """
        params: dict[str, Any] = {"symbol": symbol, "amount": str(amount), "type": margin_type}
        if position_side:
            params["positionSide"] = position_side

        data = await self._request("POST", "/fapi/v1/positionMargin", params, signed=True)
        return ModifyPositionMarginResponse.model_validate(data)

    async def change_position_mode(self, dual_side_position: bool) -> ApiResponse:
        """
        Change position mode (hedge/one-way).

        Args:
            dual_side_position: True for hedge mode, False for one-way mode

        Returns:
            API response
        """
        params: dict[str, Any] = {"dualSidePosition": str(dual_side_position).lower()}
        data = await self._request("POST", "/fapi/v1/positionSide/dual", params, signed=True)
        return ApiResponse.model_validate(data)

    async def get_position_mode(self) -> PositionModeResponse:
        """
        Get current position mode.

        Returns:
            Position mode response
        """
        data = await self._request("GET", "/fapi/v1/positionSide/dual", signed=True)
        return PositionModeResponse.model_validate(data)

    async def get_position_risk(self, symbol: str | None = None) -> PositionInfoResponse:
        """
        Get current position information.

        Args:
            symbol: Trading pair symbol (optional)

        Returns:
            List of position information
        """
        params: dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol
        data = await self._request("GET", "/fapi/v3/positionRisk", params, signed=True)
        return [PositionInfo.model_validate(p) for p in data]

    async def get_force_orders(
        self,
        symbol: str | None = None,
        auto_close_type: str | None = None,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int | None = None,
    ) -> ForceOrdersResponse:
        """
        Get user's force orders (liquidation orders).

        Args:
            symbol: Trading pair symbol
            auto_close_type: "LIQUIDATION" or "ADL"
            start_time: Start timestamp
            end_time: End timestamp
            limit: Number of orders (max 100)

        Returns:
            List of force orders
        """
        params: dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol
        if auto_close_type:
            params["autoCloseType"] = auto_close_type
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if limit:
            params["limit"] = limit

        data = await self._request("GET", "/fapi/v1/forceOrders", params, signed=True)
        return [ForceOrder.model_validate(o) for o in data]

    async def get_adl_quantile(self, symbol: str | None = None) -> AdlQuantileResponse:
        """
        Get ADL quantile estimation.

        Args:
            symbol: Trading pair symbol (optional)

        Returns:
            List of ADL quantile data
        """
        params: dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol
        data = await self._request("GET", "/fapi/v1/adlQuantile", params, signed=True)
        return [AdlQuantile.model_validate(a) for a in data]

    async def get_commission_rate(self, symbol: str) -> CommissionRate:
        """
        Get user commission rate for a symbol.

        Args:
            symbol: Trading pair symbol

        Returns:
            Commission rate information
        """
        data = await self._request("GET", "/fapi/v1/commissionRate", {"symbol": symbol}, signed=True)
        return CommissionRate.model_validate(data)
