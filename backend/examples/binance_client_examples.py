"""
Binance Futures API Client Usage Examples

This file demonstrates how to use the BinanceFuturesClient for various operations.
"""

import asyncio
import os
import sys
from decimal import Decimal

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import BinanceFuturesClient, BinanceAPIError


# Configuration - use environment variables for security
API_KEY = os.getenv("BINANCE_API_KEY", "your_api_key")
SECRET_KEY = os.getenv("BINANCE_SECRET_KEY", "your_secret_key")


async def market_data_examples():
    """Examples of market data endpoints (no authentication required)."""
    print("=" * 60)
    print("Market Data Examples (No Authentication)")
    print("=" * 60)

    # Market data endpoints don't require API keys
    async with BinanceFuturesClient() as client:
        # 1. Test connectivity
        print("\n1. Ping server:")
        is_alive = await client.ping()
        print(f"   Server is alive: {is_alive}")

        # 2. Get server time
        print("\n2. Server time:")
        server_time = await client.get_server_time()
        print(f"   Server time: {server_time.server_time}")

        # 3. Get ticker price
        print("\n3. Ticker price for BTCUSDT:")
        ticker = await client.get_ticker_price("BTCUSDT")
        if isinstance(ticker, list):
            ticker = ticker[0]
        print(f"   Price: {ticker.price}")

        # 4. Get 24hr ticker
        print("\n4. 24hr statistics for BTCUSDT:")
        ticker_24hr = await client.get_ticker_24hr("BTCUSDT")
        if isinstance(ticker_24hr, list):
            ticker_24hr = ticker_24hr[0]
        print(f"   High: {ticker_24hr.high_price}")
        print(f"   Low: {ticker_24hr.low_price}")
        print(f"   Volume: {ticker_24hr.volume}")

        # 5. Get order book
        print("\n5. Order book for BTCUSDT (top 5):")
        order_book = await client.get_order_book("BTCUSDT", limit=5)
        print(f"   Best bid: {order_book.bids[0] if order_book.bids else 'N/A'}")
        print(f"   Best ask: {order_book.asks[0] if order_book.asks else 'N/A'}")

        # 6. Get klines
        print("\n6. Recent klines for BTCUSDT (1h):")
        klines = await client.get_klines("BTCUSDT", "1h", limit=3)
        for kline in klines:
            print(f"   Open: {kline.open}, Close: {kline.close}, Volume: {kline.volume}")

        # 7. Get mark price and funding rate
        print("\n7. Mark price for BTCUSDT:")
        mark_price = await client.get_mark_price("BTCUSDT")
        if isinstance(mark_price, list):
            mark_price = mark_price[0]
        print(f"   Mark Price: {mark_price.mark_price}")
        print(f"   Index Price: {mark_price.index_price}")
        print(f"   Funding Rate: {mark_price.last_funding_rate}")

        # 8. Get funding rate info
        print("\n8. Funding rate info:")
        funding_info = await client.get_funding_info()
        print(f"   Total symbols: {len(funding_info)}")
        if funding_info:
            info = funding_info[0]
            print(f"   Example - {info.symbol}: {info.funding_interval_hours}h interval")

        # 9. Get open interest
        print("\n9. Open interest for BTCUSDT:")
        oi = await client.get_open_interest("BTCUSDT")
        print(f"   Open Interest: {oi.open_interest}")


async def trade_examples():
    """Examples of trade endpoints (authentication required)."""
    print("\n" + "=" * 60)
    print("Trade Examples (Authentication Required)")
    print("=" * 60)

    # Trade endpoints require API keys
    async with BinanceFuturesClient(
        api_key=API_KEY,
        secret_key=SECRET_KEY,
        testnet=True,  # Use testnet for safety!
    ) as client:
        try:
            # 1. Get position mode
            print("\n1. Current position mode:")
            position_mode = await client.get_position_mode()
            print(f"   Dual side position (Hedge Mode): {position_mode.dual_side_position}")

            # 2. Get position information
            print("\n2. Position information:")
            positions = await client.get_position_risk("BTCUSDT")
            for pos in positions:
                if float(pos.position_amt) != 0:
                    print(f"   {pos.symbol}: {pos.position_amt} @ {pos.entry_price}")
                    print(f"   Unrealized PnL: {pos.unrealized_profit}")

            # 3. Change leverage (example)
            print("\n3. Change leverage to 10x:")
            leverage_result = await client.change_leverage("BTCUSDT", 10)
            print(f"   New leverage: {leverage_result.leverage}x")
            print(f"   Max notional: {leverage_result.max_notional_value}")

            # 4. Get open orders
            print("\n4. Open orders:")
            open_orders = await client.get_open_orders("BTCUSDT")
            print(f"   Number of open orders: {len(open_orders)}")

            # 5. Place a limit order (commented out for safety)
            # Uncomment to actually place an order
            """
            print("\n5. Place limit order:")
            order = await client.new_order(
                symbol="BTCUSDT",
                side="BUY",
                order_type="LIMIT",
                quantity=Decimal("0.001"),
                price=Decimal("30000"),  # Set a price far from market
                time_in_force="GTC",
            )
            print(f"   Order ID: {order.order_id}")
            print(f"   Status: {order.status}")
            print(f"   Price: {order.price}")
            print(f"   Quantity: {order.orig_qty}")
            """

            # 6. Get all orders
            print("\n5. Recent orders:")
            all_orders = await client.get_all_orders("BTCUSDT", limit=5)
            for order in all_orders:
                print(f"   Order {order.order_id}: {order.side} {order.orig_qty} @ {order.price} ({order.status})")

            # 7. Get account trades
            print("\n6. Recent trades:")
            trades = await client.get_account_trades("BTCUSDT", limit=5)
            for trade in trades:
                print(f"   Trade {trade.id}: {trade.side} {trade.qty} @ {trade.price}")
                print(f"   PnL: {trade.realized_pnl}, Commission: {trade.commission}")

            # 8. Get commission rate
            print("\n7. Commission rate for BTCUSDT:")
            commission = await client.get_commission_rate("BTCUSDT")
            print(f"   Maker: {commission.maker_commission_rate}")
            print(f"   Taker: {commission.taker_commission_rate}")

        except BinanceAPIError as e:
            print(f"\n   API Error: {e}")
            print("   Note: Make sure your API keys are valid and have proper permissions.")


async def order_management_examples():
    """Examples of order management operations."""
    print("\n" + "=" * 60)
    print("Order Management Examples")
    print("=" * 60)

    async with BinanceFuturesClient(
        api_key=API_KEY,
        secret_key=SECRET_KEY,
        testnet=True,
    ) as client:
        try:
            # 1. Place a limit order
            print("\n1. Placing a limit order...")
            order = await client.new_order(
                symbol="BTCUSDT",
                side="BUY",
                order_type="LIMIT",
                quantity=Decimal("0.001"),
                price=Decimal("30000"),
                time_in_force="GTC",
            )
            order_id = order.order_id
            print(f"   Order placed: {order_id}")

            # 2. Query the order
            print("\n2. Querying order status...")
            queried_order = await client.get_order("BTCUSDT", order_id=order_id)
            print(f"   Status: {queried_order.status}")

            # 3. Modify the order
            print("\n3. Modifying order price...")
            modified_order = await client.modify_order(
                symbol="BTCUSDT",
                side="BUY",
                order_id=order_id,
                quantity=Decimal("0.001"),
                price=Decimal("29000"),
            )
            print(f"   New price: {modified_order.price}")

            # 4. Cancel the order
            print("\n4. Cancelling order...")
            cancelled = await client.cancel_order("BTCUSDT", order_id=order_id)
            print(f"   Cancelled: {cancelled.status}")

        except BinanceAPIError as e:
            print(f"\n   API Error: {e}")


async def statistics_examples():
    """Examples of market statistics endpoints."""
    print("\n" + "=" * 60)
    print("Market Statistics Examples")
    print("=" * 60)

    async with BinanceFuturesClient() as client:
        # 1. Long/short ratio
        print("\n1. Global long/short ratio for BTCUSDT:")
        ratios = await client.get_global_long_short_ratio("BTCUSDT", "1h", limit=3)
        for ratio in ratios:
            print(f"   Ratio: {ratio.long_short_ratio} (Long: {ratio.long_account}, Short: {ratio.short_account})")

        # 2. Top trader long/short ratio
        print("\n2. Top trader long/short ratio:")
        top_ratios = await client.get_top_long_short_position_ratio("BTCUSDT", "1h", limit=3)
        for ratio in top_ratios:
            print(f"   Ratio: {ratio.long_short_ratio}")

        # 3. Taker buy/sell volume
        print("\n3. Taker buy/sell volume:")
        volumes = await client.get_taker_buy_sell_volume("BTCUSDT", "1h", limit=3)
        for vol in volumes:
            print(f"   Buy/Sell Ratio: {vol.buy_sell_ratio} (Buy: {vol.buy_vol}, Sell: {vol.sell_vol})")

        # 4. Open interest history
        print("\n4. Open interest history:")
        oi_hist = await client.get_open_interest_hist("BTCUSDT", "1h", limit=3)
        for oi in oi_hist:
            print(f"   OI: {oi.sum_open_interest} (Value: {oi.sum_open_interest_value})")


async def main():
    """Run all examples."""
    print("Binance Futures API Client Examples")
    print("=" * 60)

    # Run market data examples (no API key needed)
    await market_data_examples()

    # Run statistics examples (no API key needed)
    await statistics_examples()

    # Uncomment to run trade examples (requires valid API keys)
    # await trade_examples()

    # Uncomment to run order management examples (requires valid API keys)
    # await order_management_examples()


if __name__ == "__main__":
    asyncio.run(main())
