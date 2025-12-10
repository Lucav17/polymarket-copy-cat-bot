"""Copy trading logic with position sizing strategies."""

import asyncio
from datetime import datetime
from typing import Any, Optional

from src.config import PositionSizingMode, Settings
from src.logger import LoggerMixin
from src.models import (
    CopyTradeRequest,
    Trade,
    TradeSignal,
    TradeStatus,
    TradeSide,
)
from src.polymarket_client import PolymarketClient


class PositionSizer(LoggerMixin):
    """Calculate appropriate position sizes based on configured strategy."""

    def __init__(self, settings: Settings):
        """Initialize the position sizer.

        Args:
            settings: Application settings.
        """
        self.settings = settings
        self._our_balance: float = 0.0
        self._target_balance: float = 0.0

    def update_balances(self, our_balance: float, target_balance: float) -> None:
        """Update cached balance information.

        Args:
            our_balance: Our current USDC balance.
            target_balance: Target wallet's estimated value.
        """
        self._our_balance = our_balance
        self._target_balance = target_balance

        self.logger.debug(
            "Balances updated",
            our_balance=f"${our_balance:.2f}",
            target_balance=f"${target_balance:.2f}",
        )

    def calculate_trade_size(self, original_trade: Trade) -> tuple[float, float]:
        """Calculate the size and amount for our copy trade.

        Args:
            original_trade: The trade we're copying.

        Returns:
            Tuple of (size in shares, amount in USDC).
        """
        original_amount = original_trade.total_value
        mode = self.settings.position_sizing_mode

        if mode == PositionSizingMode.PROPORTIONAL:
            amount = self._calculate_proportional(original_amount)
        elif mode == PositionSizingMode.FIXED:
            amount = self.settings.fixed_trade_amount
        elif mode == PositionSizingMode.PERCENTAGE:
            amount = self._our_balance * (self.settings.trade_percentage / 100.0)
        else:
            # Default to fixed
            amount = self.settings.fixed_trade_amount

        # Apply safety limits
        amount = self._apply_limits(amount)

        # Calculate size based on original trade's price
        if original_trade.price > 0:
            size = amount / original_trade.price
        else:
            size = 0.0

        self.logger.info(
            "Position size calculated",
            mode=mode.value,
            original_amount=f"${original_amount:.2f}",
            our_amount=f"${amount:.2f}",
            size=f"{size:.4f}",
        )

        return size, amount

    def _calculate_proportional(self, original_amount: float) -> float:
        """Calculate proportional trade amount based on balance ratio.

        Args:
            original_amount: The original trade's USDC value.

        Returns:
            Our proportional trade amount.
        """
        if self._target_balance <= 0:
            # Can't calculate ratio, fall back to fixed
            self.logger.warning(
                "Target balance unknown, using fixed amount",
                fallback_amount=self.settings.fixed_trade_amount,
            )
            return self.settings.fixed_trade_amount

        # Calculate ratio of our balance to target's
        ratio = self._our_balance / self._target_balance

        # Apply ratio to original trade amount
        proportional_amount = original_amount * ratio

        self.logger.debug(
            "Proportional calculation",
            ratio=f"{ratio:.4f}",
            original=f"${original_amount:.2f}",
            proportional=f"${proportional_amount:.2f}",
        )

        return proportional_amount

    def _apply_limits(self, amount: float) -> float:
        """Apply safety limits to trade amount.

        Args:
            amount: Calculated trade amount.

        Returns:
            Amount after applying limits.
        """
        original_amount = amount

        # Apply minimum
        if amount < self.settings.min_trade_amount:
            self.logger.info(
                "Amount below minimum, skipping",
                amount=f"${amount:.2f}",
                minimum=f"${self.settings.min_trade_amount:.2f}",
            )
            return 0.0

        # Apply maximum trade amount
        if amount > self.settings.max_trade_amount:
            amount = self.settings.max_trade_amount
            self.logger.info(
                "Amount capped at maximum",
                original=f"${original_amount:.2f}",
                capped=f"${amount:.2f}",
            )

        # Apply maximum balance percentage
        max_from_balance = self._our_balance * (self.settings.max_balance_percentage / 100.0)
        if amount > max_from_balance:
            amount = max_from_balance
            self.logger.info(
                "Amount capped by balance percentage",
                original=f"${original_amount:.2f}",
                capped=f"${amount:.2f}",
                max_pct=f"{self.settings.max_balance_percentage}%",
            )

        # Ensure we have enough balance
        if amount > self._our_balance:
            amount = self._our_balance * 0.95  # Leave 5% buffer
            self.logger.warning(
                "Amount exceeds balance, reducing",
                requested=f"${original_amount:.2f}",
                available=f"${self._our_balance:.2f}",
                adjusted=f"${amount:.2f}",
            )

        return amount


class CopyTrader(LoggerMixin):
    """Execute copy trades based on target wallet activity."""

    def __init__(
        self,
        client: PolymarketClient,
        settings: Settings,
    ):
        """Initialize the copy trader.

        Args:
            client: Polymarket API client.
            settings: Application settings.
        """
        self.client = client
        self.settings = settings
        self.position_sizer = PositionSizer(settings)

        # Track executed trades
        self._executed_trades: list[CopyTradeRequest] = []
        self._pending_queue: asyncio.Queue[TradeSignal] = asyncio.Queue()

        # Statistics
        self.trades_copied = 0
        self.trades_failed = 0
        self.trades_skipped = 0
        self.total_volume = 0.0

        self._running = False

    async def start(self) -> None:
        """Start the copy trader processing loop."""
        self.logger.info("Starting copy trader")
        self._running = True

        # Initial balance update
        await self._update_balances()

        # Process queue
        while self._running:
            try:
                # Wait for trade signal with timeout
                signal = await asyncio.wait_for(
                    self._pending_queue.get(),
                    timeout=60.0,  # Refresh balances every minute if no trades
                )

                await self._process_trade_signal(signal)

            except asyncio.TimeoutError:
                # Refresh balances periodically
                await self._update_balances()

            except Exception as e:
                self.log_error("Error in copy trader loop", e)
                await asyncio.sleep(5)  # Back off on error

    async def stop(self) -> None:
        """Stop the copy trader."""
        self.logger.info("Stopping copy trader")
        self._running = False

    async def queue_trade(self, signal: TradeSignal) -> None:
        """Add a trade signal to the processing queue.

        Args:
            signal: The trade signal to process.
        """
        await self._pending_queue.put(signal)
        self.logger.debug(
            "Trade queued",
            queue_size=self._pending_queue.qsize(),
        )

    def on_trade_detected(self, signal: TradeSignal) -> None:
        """Callback for when a new trade is detected (sync wrapper).

        Args:
            signal: The detected trade signal.
        """
        # Schedule the async queue operation
        asyncio.create_task(self.queue_trade(signal))

    async def _update_balances(self) -> None:
        """Update balance information for position sizing."""
        try:
            # Get our balance
            our_balance = self.client.get_balance()

            # Get target's estimated value
            target_value = await self.client.get_wallet_value(
                self.settings.target_wallet_address
            )

            self.position_sizer.update_balances(our_balance, target_value)

        except Exception as e:
            self.log_error("Failed to update balances", e)

    async def _process_trade_signal(self, signal: TradeSignal) -> None:
        """Process a trade signal and execute copy trade.

        Args:
            signal: The trade signal to process.
        """
        trade = signal.trade

        self.log_trade(
            "processing",
            token_id=trade.asset_id,
            side=trade.side.value,
            size=trade.size,
            price=trade.price,
        )

        # Calculate our position size
        size, amount = self.position_sizer.calculate_trade_size(trade)

        if amount <= 0:
            self.trades_skipped += 1
            self.logger.info(
                "Trade skipped (below minimum or zero)",
                trade_id=trade.id,
            )
            return

        # Create copy trade request
        copy_request = CopyTradeRequest(
            original_trade=trade,
            target_wallet=signal.source_wallet,
            calculated_size=size,
            calculated_amount=amount,
        )

        # Execute the trade
        if self.settings.dry_run:
            await self._simulate_trade(copy_request)
        else:
            await self._execute_trade(copy_request)

        self._executed_trades.append(copy_request)

    async def _execute_trade(self, request: CopyTradeRequest) -> None:
        """Execute a copy trade on Polymarket.

        Args:
            request: The copy trade request.
        """
        trade = request.original_trade
        request.status = TradeStatus.EXECUTING

        try:
            # Refresh balances before trade
            await self._update_balances()

            # Get current price for the token
            current_price = self.client.get_price(trade.asset_id, trade.side)

            if current_price <= 0:
                # Use original price if we can't get current
                current_price = trade.price
                self.logger.warning(
                    "Could not get current price, using original",
                    original_price=trade.price,
                )

            # Check slippage
            price_diff = abs(current_price - trade.price) / trade.price
            if price_diff > self.settings.slippage_tolerance:
                self.logger.warning(
                    "Price slippage too high, skipping trade",
                    original_price=trade.price,
                    current_price=current_price,
                    slippage=f"{price_diff:.2%}",
                    tolerance=f"{self.settings.slippage_tolerance:.2%}",
                )
                request.status = TradeStatus.SKIPPED
                request.error_message = f"Slippage too high: {price_diff:.2%}"
                self.trades_skipped += 1
                return

            # Place market order
            response = self.client.place_market_order(
                token_id=trade.asset_id,
                side=trade.side,
                amount=request.calculated_amount,
            )

            # Update request
            request.status = TradeStatus.COMPLETED
            request.executed_at = datetime.utcnow()
            request.executed_trade_id = response.get("id")

            # Update statistics
            self.trades_copied += 1
            self.total_volume += request.calculated_amount

            self.log_trade(
                "executed",
                token_id=trade.asset_id,
                side=trade.side.value,
                size=request.calculated_size,
                price=current_price,
                amount=f"${request.calculated_amount:.2f}",
            )

        except Exception as e:
            request.status = TradeStatus.FAILED
            request.error_message = str(e)
            self.trades_failed += 1

            self.log_error(
                "Failed to execute copy trade",
                e,
                trade_id=trade.id,
                token_id=trade.asset_id,
            )

    async def _simulate_trade(self, request: CopyTradeRequest) -> None:
        """Simulate a copy trade (dry run mode).

        Args:
            request: The copy trade request.
        """
        trade = request.original_trade

        self.logger.info(
            "[DRY RUN] Would execute trade",
            token_id=trade.asset_id[:16] + "...",
            side=trade.side.value,
            size=f"{request.calculated_size:.4f}",
            amount=f"${request.calculated_amount:.2f}",
            original_size=trade.size,
            original_price=trade.price,
        )

        request.status = TradeStatus.COMPLETED
        request.executed_at = datetime.utcnow()

        self.trades_copied += 1
        self.total_volume += request.calculated_amount

    def get_stats(self) -> dict[str, Any]:
        """Get copy trader statistics.

        Returns:
            Dictionary with trading stats.
        """
        return {
            "trades_copied": self.trades_copied,
            "trades_failed": self.trades_failed,
            "trades_skipped": self.trades_skipped,
            "total_volume": f"${self.total_volume:.2f}",
            "queue_size": self._pending_queue.qsize(),
            "running": self._running,
        }

    def get_recent_trades(self, limit: int = 10) -> list[CopyTradeRequest]:
        """Get recent copy trade requests.

        Args:
            limit: Maximum number of trades to return.

        Returns:
            List of recent CopyTradeRequest objects.
        """
        return self._executed_trades[-limit:]
