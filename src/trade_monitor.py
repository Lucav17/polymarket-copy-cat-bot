"""Trade monitoring for target wallet activity."""

import asyncio
from datetime import datetime, timedelta
from typing import AsyncIterator, Callable, Optional, Set

from src.config import Settings
from src.logger import LoggerMixin
from src.models import Trade, TradeSignal
from src.polymarket_client import PolymarketClient


class TradeMonitor(LoggerMixin):
    """Monitor a target wallet for new trades using polling.

    This monitor periodically checks the target wallet for new trades
    and emits signals when new trades are detected.
    """

    def __init__(
        self,
        client: PolymarketClient,
        settings: Settings,
        on_trade: Optional[Callable[[TradeSignal], None]] = None,
    ):
        """Initialize the trade monitor.

        Args:
            client: Polymarket API client.
            settings: Application settings.
            on_trade: Optional callback for new trades.
        """
        self.client = client
        self.settings = settings
        self.on_trade = on_trade

        # Track seen trades to avoid duplicates
        self._seen_trades: Set[str] = set()
        self._last_check: Optional[datetime] = None
        self._running = False

        # Statistics
        self.trades_detected = 0
        self.polls_completed = 0

    async def start(self) -> None:
        """Start the trade monitor."""
        self.logger.info(
            "Starting trade monitor",
            target_wallet=self.settings.target_wallet_address[:10] + "...",
            poll_interval=self.settings.poll_interval,
        )

        self._running = True

        # Initial trade fetch to populate seen trades
        await self._initialize_seen_trades()

        # Start polling loop
        while self._running:
            try:
                await self._poll_for_trades()
                self.polls_completed += 1
            except Exception as e:
                self.log_error("Error polling for trades", e)

            # Wait for next poll
            await asyncio.sleep(self.settings.poll_interval)

    async def stop(self) -> None:
        """Stop the trade monitor."""
        self.logger.info("Stopping trade monitor")
        self._running = False

    async def _initialize_seen_trades(self) -> None:
        """Fetch recent trades to initialize the seen set.

        This prevents copying old trades when the bot starts.
        """
        self.logger.info("Initializing seen trades")

        try:
            trades = await self.client.get_trades(
                wallet_address=self.settings.target_wallet_address,
                limit=self.settings.trades_to_check,
            )

            for trade in trades:
                self._seen_trades.add(trade.id)

            self._last_check = datetime.utcnow()

            self.logger.info(
                "Initialized seen trades",
                count=len(self._seen_trades),
            )

        except Exception as e:
            self.log_error("Failed to initialize seen trades", e)
            # Continue anyway - we'll detect trades as they come in

    async def _poll_for_trades(self) -> None:
        """Poll for new trades from the target wallet."""
        try:
            trades = await self.client.get_trades(
                wallet_address=self.settings.target_wallet_address,
                limit=self.settings.trades_to_check,
            )

            new_trades = []
            for trade in trades:
                if trade.id not in self._seen_trades:
                    self._seen_trades.add(trade.id)
                    new_trades.append(trade)

            # Process new trades (oldest first)
            new_trades.sort(key=lambda t: t.timestamp)

            for trade in new_trades:
                self.trades_detected += 1
                self.log_trade(
                    "detected",
                    token_id=trade.asset_id,
                    side=trade.side.value,
                    size=trade.size,
                    price=trade.price,
                    trade_id=trade.id,
                )

                signal = TradeSignal(
                    trade=trade,
                    source_wallet=self.settings.target_wallet_address,
                )

                # Call the callback if provided
                if self.on_trade:
                    try:
                        self.on_trade(signal)
                    except Exception as e:
                        self.log_error("Error in trade callback", e, trade_id=trade.id)

            self._last_check = datetime.utcnow()

            if new_trades:
                self.logger.info(
                    "Poll completed",
                    new_trades=len(new_trades),
                    total_seen=len(self._seen_trades),
                )

        except Exception as e:
            self.log_error("Failed to poll for trades", e)
            raise

    async def get_new_trades(self) -> AsyncIterator[TradeSignal]:
        """Async generator that yields new trade signals.

        Yields:
            TradeSignal for each new trade detected.
        """
        while self._running:
            try:
                trades = await self.client.get_trades(
                    wallet_address=self.settings.target_wallet_address,
                    limit=self.settings.trades_to_check,
                )

                for trade in trades:
                    if trade.id not in self._seen_trades:
                        self._seen_trades.add(trade.id)
                        self.trades_detected += 1

                        yield TradeSignal(
                            trade=trade,
                            source_wallet=self.settings.target_wallet_address,
                        )

            except Exception as e:
                self.log_error("Error fetching trades", e)

            await asyncio.sleep(self.settings.poll_interval)

    def get_stats(self) -> dict:
        """Get monitor statistics.

        Returns:
            Dictionary with monitoring stats.
        """
        return {
            "trades_detected": self.trades_detected,
            "polls_completed": self.polls_completed,
            "seen_trades": len(self._seen_trades),
            "last_check": self._last_check.isoformat() if self._last_check else None,
            "running": self._running,
        }

    def clear_seen_trades(self, older_than: Optional[timedelta] = None) -> int:
        """Clear old entries from the seen trades set.

        This prevents memory growth over long running periods.

        Args:
            older_than: Optional timedelta - if provided, only clear
                        trades older than this. Currently clears all.

        Returns:
            Number of entries cleared.
        """
        count = len(self._seen_trades)
        # Note: We don't have timestamps in the set, so we can't filter by age
        # For now, we keep a reasonable limit
        if len(self._seen_trades) > 10000:
            # Keep only the most recent entries
            self._seen_trades = set(list(self._seen_trades)[-5000:])
            cleared = count - len(self._seen_trades)
            self.logger.info("Cleared old seen trades", cleared=cleared)
            return cleared
        return 0


class TradeQueue:
    """Thread-safe queue for trade signals."""

    def __init__(self, maxsize: int = 1000):
        """Initialize the trade queue.

        Args:
            maxsize: Maximum queue size.
        """
        self._queue: asyncio.Queue[TradeSignal] = asyncio.Queue(maxsize=maxsize)

    async def put(self, signal: TradeSignal) -> None:
        """Add a trade signal to the queue.

        Args:
            signal: The trade signal to queue.
        """
        await self._queue.put(signal)

    async def get(self) -> TradeSignal:
        """Get the next trade signal from the queue.

        Returns:
            The next TradeSignal.
        """
        return await self._queue.get()

    def qsize(self) -> int:
        """Get current queue size.

        Returns:
            Number of items in queue.
        """
        return self._queue.qsize()

    def empty(self) -> bool:
        """Check if queue is empty.

        Returns:
            True if empty.
        """
        return self._queue.empty()
