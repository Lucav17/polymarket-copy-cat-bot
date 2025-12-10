"""Configuration management for the Polymarket Copy Cat Bot."""

import os
from enum import Enum
from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings


class PositionSizingMode(str, Enum):
    """Position sizing strategies for copy trading."""
    PROPORTIONAL = "proportional"  # Size based on balance ratio
    FIXED = "fixed"  # Fixed USDC amount per trade
    PERCENTAGE = "percentage"  # Fixed percentage of balance


class LogLevel(str, Enum):
    """Logging levels."""
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # Wallet Configuration
    private_key: str = Field(
        ...,
        description="Your private key for signing transactions"
    )
    wallet_address: str = Field(
        ...,
        description="Your wallet address (funder)"
    )

    # Target Configuration
    target_wallet_address: str = Field(
        ...,
        description="Wallet address to copy trades from"
    )

    # API Credentials (optional - can be derived)
    poly_api_key: Optional[str] = Field(
        default=None,
        description="Polymarket API key"
    )
    poly_api_secret: Optional[str] = Field(
        default=None,
        description="Polymarket API secret"
    )
    poly_passphrase: Optional[str] = Field(
        default=None,
        description="Polymarket API passphrase"
    )

    # Trading Configuration
    position_sizing_mode: PositionSizingMode = Field(
        default=PositionSizingMode.PROPORTIONAL,
        description="How to size positions relative to target"
    )
    fixed_trade_amount: float = Field(
        default=10.0,
        ge=0.1,
        description="Fixed amount per trade (for fixed mode)"
    )
    trade_percentage: float = Field(
        default=5.0,
        ge=0.1,
        le=100.0,
        description="Percentage of balance per trade (for percentage mode)"
    )
    max_trade_amount: float = Field(
        default=100.0,
        ge=1.0,
        description="Maximum amount per trade"
    )
    min_trade_amount: float = Field(
        default=1.0,
        ge=0.1,
        description="Minimum amount per trade"
    )
    max_balance_percentage: float = Field(
        default=25.0,
        ge=1.0,
        le=100.0,
        description="Maximum percentage of balance per trade"
    )
    slippage_tolerance: float = Field(
        default=0.02,
        ge=0.0,
        le=0.5,
        description="Slippage tolerance (e.g., 0.02 = 2%)"
    )

    # Monitoring Configuration
    poll_interval: int = Field(
        default=30,
        ge=5,
        description="Polling interval in seconds"
    )
    trades_to_check: int = Field(
        default=50,
        ge=10,
        le=500,
        description="Number of recent trades to check"
    )
    use_websocket: bool = Field(
        default=True,
        description="Use WebSocket for real-time monitoring"
    )

    # Network Configuration
    clob_host: str = Field(
        default="https://clob.polymarket.com",
        description="Polymarket CLOB API host"
    )
    data_api_host: str = Field(
        default="https://data-api.polymarket.com",
        description="Polymarket Data API host"
    )
    gamma_host: str = Field(
        default="https://gamma-api.polymarket.com",
        description="Gamma Markets API host"
    )
    chain_id: int = Field(
        default=137,
        description="Polygon chain ID"
    )
    signature_type: int = Field(
        default=0,
        ge=0,
        le=2,
        description="Signature type (0=EOA, 1=Magic, 2=Browser)"
    )

    # Operational Settings
    log_level: LogLevel = Field(
        default=LogLevel.INFO,
        description="Logging level"
    )
    dry_run: bool = Field(
        default=False,
        description="Simulate trades without executing"
    )
    max_retries: int = Field(
        default=3,
        ge=1,
        description="Number of retries for failed operations"
    )
    retry_delay: int = Field(
        default=5,
        ge=1,
        description="Delay between retries in seconds"
    )
    port: int = Field(
        default=8080,
        description="Health check port"
    )

    @field_validator("private_key")
    @classmethod
    def validate_private_key(cls, v: str) -> str:
        """Ensure private key is valid format."""
        # Remove 0x prefix if present
        if v.startswith("0x"):
            v = v[2:]
        # Basic validation - should be 64 hex characters
        if len(v) != 64:
            raise ValueError("Private key must be 64 hex characters")
        try:
            int(v, 16)
        except ValueError:
            raise ValueError("Private key must be valid hexadecimal")
        return v

    @field_validator("wallet_address", "target_wallet_address")
    @classmethod
    def validate_address(cls, v: str) -> str:
        """Ensure wallet address is valid Ethereum address format."""
        if not v.startswith("0x"):
            raise ValueError("Address must start with 0x")
        if len(v) != 42:
            raise ValueError("Address must be 42 characters (including 0x)")
        try:
            int(v[2:], 16)
        except ValueError:
            raise ValueError("Address must be valid hexadecimal")
        return v.lower()  # Normalize to lowercase

    class Config:
        """Pydantic configuration."""
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False


def get_settings() -> Settings:
    """Get application settings singleton."""
    return Settings()


# Convenience function for accessing settings
settings: Optional[Settings] = None


def load_settings() -> Settings:
    """Load and cache settings."""
    global settings
    if settings is None:
        settings = get_settings()
    return settings
