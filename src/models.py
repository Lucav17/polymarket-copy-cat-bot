"""Data models for the Polymarket Copy Cat Bot."""

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class TradeSide(str, Enum):
    """Trade side (buy or sell)."""
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    """Order types supported by Polymarket."""
    GTC = "GTC"  # Good Till Cancelled
    GTD = "GTD"  # Good Till Date
    FOK = "FOK"  # Fill or Kill (market orders)


class TradeStatus(str, Enum):
    """Status of a copy trade."""
    PENDING = "pending"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class Trade(BaseModel):
    """Represents a trade from the Polymarket API."""
    id: str = Field(description="Unique trade identifier")
    market_slug: Optional[str] = Field(default=None, description="Market slug/identifier")
    asset_id: str = Field(alias="asset", description="Token ID of the asset traded")
    side: TradeSide = Field(description="BUY or SELL")
    size: float = Field(description="Number of shares traded")
    price: float = Field(description="Price per share")
    timestamp: datetime = Field(description="When the trade occurred")
    transaction_hash: Optional[str] = Field(default=None, description="On-chain tx hash")
    maker_address: Optional[str] = Field(default=None, description="Maker wallet address")
    taker_address: Optional[str] = Field(default=None, description="Taker wallet address")
    outcome: Optional[str] = Field(default=None, description="Outcome name (Yes/No)")
    fee_rate_bps: Optional[float] = Field(default=None, description="Fee rate in basis points")

    class Config:
        """Pydantic configuration."""
        populate_by_name = True

    @property
    def total_value(self) -> float:
        """Calculate total trade value in USDC."""
        return self.size * self.price

    def __hash__(self) -> int:
        """Make trade hashable by ID."""
        return hash(self.id)

    def __eq__(self, other: Any) -> bool:
        """Compare trades by ID."""
        if isinstance(other, Trade):
            return self.id == other.id
        return False


class Position(BaseModel):
    """Represents a position in a market."""
    market_slug: Optional[str] = Field(default=None, description="Market identifier")
    condition_id: str = Field(description="Condition ID of the market")
    token_id: str = Field(description="Token ID of the position")
    outcome: str = Field(description="Outcome name (Yes/No)")
    size: float = Field(description="Number of shares held")
    average_price: float = Field(description="Average entry price")
    current_price: Optional[float] = Field(default=None, description="Current market price")
    unrealized_pnl: Optional[float] = Field(default=None, description="Unrealized P&L")

    @property
    def current_value(self) -> float:
        """Calculate current position value."""
        price = self.current_price if self.current_price else self.average_price
        return self.size * price

    @property
    def cost_basis(self) -> float:
        """Calculate total cost basis."""
        return self.size * self.average_price


class Market(BaseModel):
    """Represents a Polymarket market."""
    condition_id: str = Field(description="Unique market condition ID")
    slug: Optional[str] = Field(default=None, description="URL-friendly market identifier")
    question: str = Field(description="Market question")
    description: Optional[str] = Field(default=None, description="Market description")
    outcomes: list[str] = Field(default_factory=list, description="Possible outcomes")
    tokens: list[dict] = Field(default_factory=list, description="Token information")
    active: bool = Field(default=True, description="Whether market is active")
    closed: bool = Field(default=False, description="Whether market is closed")
    end_date: Optional[datetime] = Field(default=None, description="Market end date")

    def get_token_id(self, outcome: str) -> Optional[str]:
        """Get token ID for a specific outcome.

        Args:
            outcome: The outcome name (e.g., "Yes", "No").

        Returns:
            Token ID if found, None otherwise.
        """
        for token in self.tokens:
            if token.get("outcome", "").lower() == outcome.lower():
                return token.get("token_id")
        return None


class CopyTradeRequest(BaseModel):
    """Request to copy a trade."""
    original_trade: Trade = Field(description="The original trade to copy")
    target_wallet: str = Field(description="Wallet that made the original trade")
    calculated_size: float = Field(description="Size adjusted for our balance")
    calculated_amount: float = Field(description="USDC amount to spend")
    status: TradeStatus = Field(default=TradeStatus.PENDING)
    error_message: Optional[str] = Field(default=None)
    executed_trade_id: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    executed_at: Optional[datetime] = Field(default=None)


class WalletBalance(BaseModel):
    """Wallet balance information."""
    address: str = Field(description="Wallet address")
    usdc_balance: float = Field(description="USDC balance")
    total_position_value: float = Field(default=0.0, description="Total value of positions")
    available_balance: float = Field(description="Balance available for trading")

    @property
    def total_value(self) -> float:
        """Calculate total wallet value."""
        return self.usdc_balance + self.total_position_value


class TradeSignal(BaseModel):
    """A signal to execute a trade based on target wallet activity."""
    trade: Trade = Field(description="The detected trade")
    source_wallet: str = Field(description="Wallet that made the trade")
    signal_time: datetime = Field(default_factory=datetime.utcnow)
    processed: bool = Field(default=False)
