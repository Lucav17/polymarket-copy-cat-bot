"""Polymarket API client wrapper for the Copy Cat Bot."""

import asyncio
from datetime import datetime
from typing import Any, Optional

import aiohttp
import requests
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import (
    ApiCreds,
    MarketOrderArgs,
    OrderArgs,
    OrderType,
)
from py_clob_client.order_builder.constants import BUY, SELL
from tenacity import retry, stop_after_attempt, wait_exponential

from src.config import Settings
from src.logger import LoggerMixin
from src.models import Market, Position, Trade, TradeSide, WalletBalance


class PolymarketClient(LoggerMixin):
    """Client for interacting with Polymarket APIs.

    This client wraps the official py-clob-client and adds functionality
    for the Data API and Gamma API.
    """

    def __init__(self, settings: Settings):
        """Initialize the Polymarket client.

        Args:
            settings: Application settings containing credentials and configuration.
        """
        self.settings = settings
        self._clob_client: Optional[ClobClient] = None
        self._api_creds: Optional[ApiCreds] = None
        self._session: Optional[aiohttp.ClientSession] = None

    async def initialize(self) -> None:
        """Initialize the client and set up API credentials."""
        self.logger.info("Initializing Polymarket client")

        # Initialize CLOB client
        self._clob_client = ClobClient(
            host=self.settings.clob_host,
            key=self.settings.private_key,
            chain_id=self.settings.chain_id,
            signature_type=self.settings.signature_type,
            funder=self.settings.wallet_address,
        )

        # Set up API credentials
        if self.settings.poly_api_key and self.settings.poly_api_secret:
            self._api_creds = ApiCreds(
                api_key=self.settings.poly_api_key,
                api_secret=self.settings.poly_api_secret,
                api_passphrase=self.settings.poly_passphrase or "",
            )
        else:
            # Derive credentials from private key
            self.logger.info("Deriving API credentials from private key")
            self._api_creds = self._clob_client.create_or_derive_api_creds()

        self._clob_client.set_api_creds(self._api_creds)

        # Initialize async HTTP session
        self._session = aiohttp.ClientSession()

        self.logger.info(
            "Polymarket client initialized",
            wallet=self.settings.wallet_address[:10] + "...",
        )

    async def close(self) -> None:
        """Clean up resources."""
        if self._session:
            await self._session.close()
            self._session = None

    @property
    def clob(self) -> ClobClient:
        """Get the CLOB client instance."""
        if self._clob_client is None:
            raise RuntimeError("Client not initialized. Call initialize() first.")
        return self._clob_client

    @property
    def api_creds(self) -> ApiCreds:
        """Get API credentials."""
        if self._api_creds is None:
            raise RuntimeError("Client not initialized. Call initialize() first.")
        return self._api_creds

    # =========================================================================
    # Data API Methods
    # =========================================================================

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def get_trades(
        self,
        wallet_address: str,
        limit: int = 100,
        taker_only: bool = True,
    ) -> list[Trade]:
        """Fetch recent trades for a wallet address.

        Args:
            wallet_address: The wallet address to fetch trades for.
            limit: Maximum number of trades to fetch (max 500).
            taker_only: Only return trades where address was taker.

        Returns:
            List of Trade objects.
        """
        if self._session is None:
            raise RuntimeError("Client not initialized")

        url = f"{self.settings.data_api_host}/trades"
        params = {
            "user": wallet_address.lower(),
            "limit": min(limit, 500),
            "takerOnly": str(taker_only).lower(),
        }

        async with self._session.get(url, params=params) as response:
            response.raise_for_status()
            data = await response.json()

        trades = []
        for item in data:
            try:
                trade = Trade(
                    id=item.get("id", item.get("transactionHash", "")),
                    market_slug=item.get("market_slug") or item.get("marketSlug"),
                    asset=item.get("asset") or item.get("tokenId", ""),
                    side=TradeSide(item.get("side", "BUY").upper()),
                    size=float(item.get("size", 0)),
                    price=float(item.get("price", 0)),
                    timestamp=datetime.fromisoformat(
                        item.get("timestamp", "").replace("Z", "+00:00")
                    ) if item.get("timestamp") else datetime.utcnow(),
                    transaction_hash=item.get("transactionHash"),
                    outcome=item.get("outcome"),
                )
                trades.append(trade)
            except Exception as e:
                self.logger.warning(
                    "Failed to parse trade",
                    error=str(e),
                    trade_data=item,
                )

        return trades

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def get_positions(self, wallet_address: str) -> list[Position]:
        """Fetch current positions for a wallet.

        Args:
            wallet_address: The wallet address to fetch positions for.

        Returns:
            List of Position objects.
        """
        if self._session is None:
            raise RuntimeError("Client not initialized")

        url = f"{self.settings.data_api_host}/positions"
        params = {
            "user": wallet_address.lower(),
            "sizeThreshold": 0.01,
        }

        async with self._session.get(url, params=params) as response:
            response.raise_for_status()
            data = await response.json()

        positions = []
        for item in data:
            try:
                position = Position(
                    market_slug=item.get("market_slug") or item.get("marketSlug"),
                    condition_id=item.get("conditionId", ""),
                    token_id=item.get("asset") or item.get("tokenId", ""),
                    outcome=item.get("outcome", "Unknown"),
                    size=float(item.get("size", 0)),
                    average_price=float(item.get("avgPrice", 0)),
                    current_price=float(item.get("curPrice", 0)) if item.get("curPrice") else None,
                    unrealized_pnl=float(item.get("unrealizedPnl", 0)) if item.get("unrealizedPnl") else None,
                )
                positions.append(position)
            except Exception as e:
                self.logger.warning(
                    "Failed to parse position",
                    error=str(e),
                    position_data=item,
                )

        return positions

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def get_wallet_value(self, wallet_address: str) -> float:
        """Get total USD value of wallet positions.

        Args:
            wallet_address: The wallet address.

        Returns:
            Total position value in USD.
        """
        if self._session is None:
            raise RuntimeError("Client not initialized")

        url = f"{self.settings.data_api_host}/value"
        params = {"user": wallet_address.lower()}

        async with self._session.get(url, params=params) as response:
            response.raise_for_status()
            data = await response.json()

        return float(data.get("value", 0))

    # =========================================================================
    # CLOB Trading Methods
    # =========================================================================

    def get_balance(self) -> float:
        """Get USDC balance available for trading.

        Returns:
            USDC balance.
        """
        try:
            balance_info = self.clob.get_balance_allowance()
            return float(balance_info.get("balance", 0))
        except Exception as e:
            self.logger.error("Failed to get balance", error=str(e))
            return 0.0

    def get_midpoint(self, token_id: str) -> float:
        """Get midpoint price for a token.

        Args:
            token_id: The token ID.

        Returns:
            Midpoint price.
        """
        try:
            midpoint = self.clob.get_midpoint(token_id)
            return float(midpoint) if midpoint else 0.0
        except Exception as e:
            self.logger.warning("Failed to get midpoint", token_id=token_id, error=str(e))
            return 0.0

    def get_price(self, token_id: str, side: TradeSide) -> float:
        """Get executable price for a token.

        Args:
            token_id: The token ID.
            side: BUY or SELL.

        Returns:
            Price for the given side.
        """
        try:
            price = self.clob.get_price(
                token_id,
                BUY if side == TradeSide.BUY else SELL,
            )
            return float(price) if price else 0.0
        except Exception as e:
            self.logger.warning(
                "Failed to get price",
                token_id=token_id,
                side=side.value,
                error=str(e),
            )
            return 0.0

    def place_market_order(
        self,
        token_id: str,
        side: TradeSide,
        amount: float,
    ) -> dict[str, Any]:
        """Place a market order (Fill or Kill).

        Args:
            token_id: The token ID to trade.
            side: BUY or SELL.
            amount: Amount in USDC to spend (for BUY) or shares to sell (for SELL).

        Returns:
            Order response from the API.
        """
        self.logger.info(
            "Placing market order",
            token_id=token_id[:16] + "...",
            side=side.value,
            amount=amount,
        )

        order_side = BUY if side == TradeSide.BUY else SELL

        market_order = MarketOrderArgs(
            token_id=token_id,
            amount=amount,
            side=order_side,
        )

        signed_order = self.clob.create_market_order(market_order)
        response = self.clob.post_order(signed_order, OrderType.FOK)

        self.logger.info(
            "Market order placed",
            response=response,
        )

        return response

    def place_limit_order(
        self,
        token_id: str,
        side: TradeSide,
        price: float,
        size: float,
    ) -> dict[str, Any]:
        """Place a limit order (Good Till Cancelled).

        Args:
            token_id: The token ID to trade.
            side: BUY or SELL.
            price: Limit price.
            size: Number of shares.

        Returns:
            Order response from the API.
        """
        self.logger.info(
            "Placing limit order",
            token_id=token_id[:16] + "...",
            side=side.value,
            price=price,
            size=size,
        )

        order_side = BUY if side == TradeSide.BUY else SELL

        order = OrderArgs(
            token_id=token_id,
            price=price,
            size=size,
            side=order_side,
        )

        signed_order = self.clob.create_order(order)
        response = self.clob.post_order(signed_order, OrderType.GTC)

        self.logger.info(
            "Limit order placed",
            response=response,
        )

        return response

    def cancel_order(self, order_id: str) -> dict[str, Any]:
        """Cancel an open order.

        Args:
            order_id: The order ID to cancel.

        Returns:
            Cancellation response.
        """
        return self.clob.cancel(order_id)

    def cancel_all_orders(self) -> dict[str, Any]:
        """Cancel all open orders.

        Returns:
            Cancellation response.
        """
        return self.clob.cancel_all()

    def get_open_orders(self) -> list[dict[str, Any]]:
        """Get all open orders.

        Returns:
            List of open orders.
        """
        return self.clob.get_orders()

    # =========================================================================
    # Gamma API Methods
    # =========================================================================

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def get_market(self, condition_id: str) -> Optional[Market]:
        """Get market information by condition ID.

        Args:
            condition_id: The market condition ID.

        Returns:
            Market object if found.
        """
        if self._session is None:
            raise RuntimeError("Client not initialized")

        url = f"{self.settings.gamma_host}/markets/{condition_id}"

        async with self._session.get(url) as response:
            if response.status == 404:
                return None
            response.raise_for_status()
            data = await response.json()

        return Market(
            condition_id=data.get("conditionId", condition_id),
            slug=data.get("slug"),
            question=data.get("question", "Unknown"),
            description=data.get("description"),
            outcomes=data.get("outcomes", []),
            tokens=data.get("tokens", []),
            active=data.get("active", True),
            closed=data.get("closed", False),
        )

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def get_markets(self, limit: int = 100, active: bool = True) -> list[Market]:
        """Get list of markets.

        Args:
            limit: Maximum number of markets to fetch.
            active: Only return active markets.

        Returns:
            List of Market objects.
        """
        if self._session is None:
            raise RuntimeError("Client not initialized")

        url = f"{self.settings.gamma_host}/markets"
        params = {
            "limit": limit,
            "active": str(active).lower(),
        }

        async with self._session.get(url, params=params) as response:
            response.raise_for_status()
            data = await response.json()

        markets = []
        for item in data:
            try:
                market = Market(
                    condition_id=item.get("conditionId", ""),
                    slug=item.get("slug"),
                    question=item.get("question", "Unknown"),
                    description=item.get("description"),
                    outcomes=item.get("outcomes", []),
                    tokens=item.get("tokens", []),
                    active=item.get("active", True),
                    closed=item.get("closed", False),
                )
                markets.append(market)
            except Exception as e:
                self.logger.warning(
                    "Failed to parse market",
                    error=str(e),
                )

        return markets

    # =========================================================================
    # Utility Methods
    # =========================================================================

    async def get_wallet_balance(self, wallet_address: str) -> WalletBalance:
        """Get comprehensive wallet balance information.

        Args:
            wallet_address: The wallet address.

        Returns:
            WalletBalance object with balance details.
        """
        # Get position value
        position_value = await self.get_wallet_value(wallet_address)

        # Get USDC balance (only works for our own wallet)
        usdc_balance = 0.0
        if wallet_address.lower() == self.settings.wallet_address.lower():
            usdc_balance = self.get_balance()

        return WalletBalance(
            address=wallet_address,
            usdc_balance=usdc_balance,
            total_position_value=position_value,
            available_balance=usdc_balance,
        )
