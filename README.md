# Polymarket Copy Cat Bot

Automatically copy trades from a target Polymarket wallet to your own account. The bot monitors a specified wallet for trading activity and mirrors those trades in your account with configurable position sizing.

## Features

- **Real-time Trade Monitoring**: Polls the target wallet for new trades at configurable intervals
- **Flexible Position Sizing**: Three modes available:
  - **Proportional**: Size trades based on your balance relative to the target's balance
  - **Fixed**: Use a fixed USDC amount per trade
  - **Percentage**: Use a fixed percentage of your balance per trade
- **Safety Limits**: Configurable maximum trade amounts and balance percentage limits
- **Slippage Protection**: Skips trades if price has moved too much since detection
- **Dry Run Mode**: Test the bot without executing real trades
- **Health Monitoring**: HTTP endpoint for health checks and statistics
- **Cloud Ready**: Designed for deployment on Heroku or similar platforms
- **Graceful Shutdown**: Properly handles SIGTERM/SIGINT signals

## Prerequisites

- Python 3.9 or higher
- A Polymarket account with USDC balance
- Your wallet's private key
- The target wallet address you want to copy

## Installation

### Local Development

1. Clone the repository:
```bash
git clone https://github.com/yourusername/polymarket-copy-cat-bot.git
cd polymarket-copy-cat-bot
```

2. Create a virtual environment:
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

3. Install dependencies:
```bash
pip install -r requirements.txt
```

4. Create your configuration:
```bash
cp .env.example .env
# Edit .env with your settings
```

5. Run the bot:
```bash
python -m src.main
```

### Heroku Deployment

1. Create a new Heroku app:
```bash
heroku create your-app-name
```

2. Set your configuration variables:
```bash
heroku config:set PRIVATE_KEY=your_private_key
heroku config:set WALLET_ADDRESS=0xYourWalletAddress
heroku config:set TARGET_WALLET_ADDRESS=0xTargetWalletAddress
heroku config:set POSITION_SIZING_MODE=proportional
heroku config:set DRY_RUN=true  # Start with dry run!
```

3. Deploy:
```bash
git push heroku main
```

4. Scale the worker:
```bash
heroku ps:scale worker=1
```

5. View logs:
```bash
heroku logs --tail
```

## Configuration

All configuration is done via environment variables. See `.env.example` for all options.

### Required Variables

| Variable | Description |
|----------|-------------|
| `PRIVATE_KEY` | Your wallet's private key (without 0x prefix) |
| `WALLET_ADDRESS` | Your wallet address (holds your USDC) |
| `TARGET_WALLET_ADDRESS` | The wallet address to copy trades from |

### Position Sizing Options

| Variable | Default | Description |
|----------|---------|-------------|
| `POSITION_SIZING_MODE` | `proportional` | `proportional`, `fixed`, or `percentage` |
| `FIXED_TRADE_AMOUNT` | `10.0` | USDC amount for fixed mode |
| `TRADE_PERCENTAGE` | `5.0` | Balance percentage for percentage mode |

### Safety Limits

| Variable | Default | Description |
|----------|---------|-------------|
| `MAX_TRADE_AMOUNT` | `100.0` | Maximum USDC per trade |
| `MIN_TRADE_AMOUNT` | `1.0` | Minimum trade amount (skip smaller) |
| `MAX_BALANCE_PERCENTAGE` | `25.0` | Max % of balance per trade |
| `SLIPPAGE_TOLERANCE` | `0.02` | Max acceptable slippage (2%) |

### Monitoring Options

| Variable | Default | Description |
|----------|---------|-------------|
| `POLL_INTERVAL` | `30` | Seconds between trade checks |
| `TRADES_TO_CHECK` | `50` | Number of recent trades to check |

### Operational Settings

| Variable | Default | Description |
|----------|---------|-------------|
| `DRY_RUN` | `false` | Simulate trades without executing |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `PORT` | `8080` | Health check server port |

## Position Sizing Explained

### Proportional Mode (Recommended)

Calculates trade size based on the ratio of your balance to the target's portfolio value.

**Example**: If the target has $10,000 in positions and you have $1,000, you have a 10% ratio. If they buy $500 of a market, you'll buy $50 (10% of their trade).

### Fixed Mode

Every trade uses the same USDC amount regardless of the original trade size.

**Example**: With `FIXED_TRADE_AMOUNT=10`, you'll always trade $10 USDC.

### Percentage Mode

Each trade uses a fixed percentage of your current balance.

**Example**: With `TRADE_PERCENTAGE=5` and a $1,000 balance, each trade will be $50.

## Health Endpoints

The bot exposes HTTP endpoints for monitoring:

- `GET /health` - Basic health check
- `GET /stats` - Detailed statistics including trades copied, volume, etc.

## Security Considerations

1. **Never share your private key** - Keep it in environment variables only
2. **Use dry run first** - Always test with `DRY_RUN=true` before going live
3. **Set conservative limits** - Start with low `MAX_TRADE_AMOUNT` values
4. **Monitor regularly** - Check the `/stats` endpoint and logs
5. **Use a dedicated wallet** - Don't use your main wallet for copy trading

## Architecture

```
src/
├── __init__.py         # Package initialization
├── config.py           # Configuration management
├── logger.py           # Structured logging
├── models.py           # Data models (Trade, Position, etc.)
├── polymarket_client.py # API client wrapper
├── trade_monitor.py    # Target wallet monitoring
├── copy_trader.py      # Trade execution logic
├── health.py           # Health check server
└── main.py             # Application entry point
```

## API Usage

The bot uses these Polymarket APIs:

- **Data API** (`data-api.polymarket.com`): Fetching trades and positions
- **CLOB API** (`clob.polymarket.com`): Placing orders
- **Gamma API** (`gamma-api.polymarket.com`): Market metadata

## Limitations

- Trades are detected via polling (30-second default interval)
- The bot copies taker trades only (not maker orders)
- Position sizing assumes the target's total portfolio value is knowable
- Slippage can occur between detection and execution

## Troubleshooting

### "Private key must be 64 hex characters"
Remove the `0x` prefix from your private key.

### "Failed to get balance"
Ensure your wallet has approved USDC spending on Polymarket contracts.

### Trades not being detected
- Check `POLL_INTERVAL` isn't too high
- Verify `TARGET_WALLET_ADDRESS` is correct
- Ensure the target is making taker trades (not just placing limit orders)

### Trades being skipped
- Check `MIN_TRADE_AMOUNT` isn't too high
- Review `SLIPPAGE_TOLERANCE` setting
- Ensure sufficient balance

## License

MIT License - see LICENSE file for details.

## Disclaimer

This bot is for educational and research purposes. Trading on Polymarket involves financial risk. By using this software, you acknowledge that:

1. You are solely responsible for your trading decisions
2. You understand and accept the risks involved
3. You comply with all applicable laws and Polymarket's Terms of Service
4. The authors are not liable for any financial losses

**Always start with DRY_RUN=true and thoroughly test before using real funds.**
