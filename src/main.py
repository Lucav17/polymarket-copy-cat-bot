"""Main entry point for the Polymarket Copy Cat Bot."""

import asyncio
import signal
import sys
from datetime import datetime
from typing import Any, Optional

from src.config import Settings, load_settings
from src.copy_trader import CopyTrader
from src.health import HealthServer
from src.logger import LoggerMixin, setup_logging
from src.polymarket_client import PolymarketClient
from src.trade_monitor import TradeMonitor


class CopyCatBot(LoggerMixin):
    """Main application orchestrator for the copy trading bot."""

    def __init__(self, settings: Settings):
        """Initialize the bot.

        Args:
            settings: Application settings.
        """
        self.settings = settings
        self.client: Optional[PolymarketClient] = None
        self.monitor: Optional[TradeMonitor] = None
        self.trader: Optional[CopyTrader] = None
        self.health_server: Optional[HealthServer] = None

        self._running = False
        self._start_time: Optional[datetime] = None
        self._shutdown_event = asyncio.Event()

    async def initialize(self) -> None:
        """Initialize all components."""
        self.logger.info("=" * 60)
        self.logger.info("Polymarket Copy Cat Bot Starting")
        self.logger.info("=" * 60)

        # Log configuration
        self.logger.info(
            "Configuration",
            target_wallet=self.settings.target_wallet_address[:10] + "...",
            our_wallet=self.settings.wallet_address[:10] + "...",
            sizing_mode=self.settings.position_sizing_mode.value,
            dry_run=self.settings.dry_run,
            poll_interval=self.settings.poll_interval,
        )

        # Initialize Polymarket client
        self.logger.info("Initializing Polymarket client...")
        self.client = PolymarketClient(self.settings)
        await self.client.initialize()

        # Check our balance
        balance = self.client.get_balance()
        self.logger.info(f"Our wallet balance: ${balance:.2f} USDC")

        if balance < self.settings.min_trade_amount and not self.settings.dry_run:
            self.logger.warning(
                "Low balance warning",
                balance=f"${balance:.2f}",
                minimum=f"${self.settings.min_trade_amount:.2f}",
            )

        # Get target wallet info
        try:
            target_value = await self.client.get_wallet_value(
                self.settings.target_wallet_address
            )
            self.logger.info(f"Target wallet position value: ${target_value:.2f}")
        except Exception as e:
            self.logger.warning(f"Could not fetch target wallet value: {e}")

        # Initialize copy trader
        self.logger.info("Initializing copy trader...")
        self.trader = CopyTrader(self.client, self.settings)

        # Initialize trade monitor
        self.logger.info("Initializing trade monitor...")
        self.monitor = TradeMonitor(
            self.client,
            self.settings,
            on_trade=self.trader.on_trade_detected,
        )

        # Initialize health server
        self.logger.info("Initializing health server...")
        self.health_server = HealthServer(port=self.settings.port)

        self._start_time = datetime.utcnow()
        self.logger.info("Initialization complete")

    async def start(self) -> None:
        """Start all bot components."""
        self._running = True

        # Start health server
        self.health_server.start(stats_callback=self.get_stats)

        self.logger.info("=" * 60)
        self.logger.info("Bot is now running")
        self.logger.info(f"Monitoring wallet: {self.settings.target_wallet_address}")
        self.logger.info(f"Mode: {'DRY RUN' if self.settings.dry_run else 'LIVE TRADING'}")
        self.logger.info("=" * 60)

        # Start components concurrently
        try:
            await asyncio.gather(
                self.monitor.start(),
                self.trader.start(),
                self._wait_for_shutdown(),
            )
        except asyncio.CancelledError:
            self.logger.info("Bot tasks cancelled")

    async def stop(self) -> None:
        """Stop all bot components gracefully."""
        self.logger.info("Initiating graceful shutdown...")
        self._running = False

        # Stop components
        if self.monitor:
            await self.monitor.stop()

        if self.trader:
            await self.trader.stop()

        if self.client:
            await self.client.close()

        if self.health_server:
            self.health_server.stop()

        # Signal shutdown complete
        self._shutdown_event.set()

        self.logger.info("Shutdown complete")

    async def _wait_for_shutdown(self) -> None:
        """Wait for shutdown signal."""
        await self._shutdown_event.wait()

    def get_stats(self) -> dict[str, Any]:
        """Get comprehensive bot statistics.

        Returns:
            Dictionary with all bot stats.
        """
        stats: dict[str, Any] = {
            "running": self._running,
            "start_time": self._start_time.isoformat() if self._start_time else None,
            "configuration": {
                "target_wallet": self.settings.target_wallet_address[:10] + "...",
                "sizing_mode": self.settings.position_sizing_mode.value,
                "dry_run": self.settings.dry_run,
            },
        }

        if self.monitor:
            stats["monitor"] = self.monitor.get_stats()

        if self.trader:
            stats["trader"] = self.trader.get_stats()

        if self._start_time:
            uptime = (datetime.utcnow() - self._start_time).total_seconds()
            stats["uptime_seconds"] = int(uptime)
            stats["uptime_human"] = self._format_uptime(uptime)

        return stats

    def _format_uptime(self, seconds: float) -> str:
        """Format uptime in human-readable format.

        Args:
            seconds: Uptime in seconds.

        Returns:
            Formatted string.
        """
        days = int(seconds // 86400)
        hours = int((seconds % 86400) // 3600)
        minutes = int((seconds % 3600) // 60)

        parts = []
        if days > 0:
            parts.append(f"{days}d")
        if hours > 0:
            parts.append(f"{hours}h")
        if minutes > 0 or not parts:
            parts.append(f"{minutes}m")

        return " ".join(parts)


async def main() -> None:
    """Main entry point."""
    # Load settings
    try:
        settings = load_settings()
    except Exception as e:
        print(f"Error loading settings: {e}")
        print("Please check your .env file or environment variables.")
        sys.exit(1)

    # Set up logging
    setup_logging(settings.log_level)

    # Create and initialize bot
    bot = CopyCatBot(settings)

    # Set up signal handlers for graceful shutdown
    loop = asyncio.get_event_loop()

    def handle_shutdown(sig: signal.Signals) -> None:
        """Handle shutdown signals."""
        bot.logger.info(f"Received signal {sig.name}, shutting down...")
        asyncio.create_task(bot.stop())

    # Register signal handlers
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda s=sig: handle_shutdown(s))

    try:
        await bot.initialize()
        await bot.start()
    except KeyboardInterrupt:
        bot.logger.info("Keyboard interrupt received")
    except Exception as e:
        bot.logger.error("Fatal error", error=str(e), error_type=type(e).__name__)
        raise
    finally:
        await bot.stop()


def run() -> None:
    """Entry point for the application."""
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    run()
