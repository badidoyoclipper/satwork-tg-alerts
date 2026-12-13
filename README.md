# Solana Telegram Token Alert Bot

Lightweight Telegram bot that monitors Solana tokens and public wallets and
delivers customizable alerts. Built for SATWORK bounty SW-1003.

Pure Python 3.10+ standard library. No dependencies to install, no API keys
needed for market data.

## Features

- Custom token watchlists by contract address, per chat
- Price movement alerts (percent move since last check)
- Market cap milestone alerts (USD level crossing)
- Trading volume alerts (24h volume USD level crossing)
- Public wallet transaction notifications with Solscan links
- Simple Telegram commands for all configuration
- State persisted in SQLite, survives restarts
- Reliable error handling: network failures are logged and retried, one bad
  token or wallet never stops the loop

## Data sources (no keys required)

- Market data: DexScreener public API (`api.dexscreener.com`), with
  GeckoTerminal public API as automatic fallback
- Wallet activity: Solana public JSON-RPC `getSignaturesForAddress`
  (override with `SOLANA_RPC_URL` for a private RPC)

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy the token.
2. Configure the environment:

   ```bash
   cp .env.example .env   # then edit TELEGRAM_BOT_TOKEN
   export $(grep -v '^#' .env | xargs)
   ```

3. Run:

   ```bash
   python3 bot.py
   ```

## Commands

```
/start, /help
/add <CA>                          add token to watchlist
/remove <CA>                       remove token
/list                              watchlist with price / mcap / volume
/alert price <CA> <percent>        alert on percent price move
/alert mcap <CA> <usd>             alert when market cap crosses level
/alert volume <CA> <usd>           alert when 24h volume crosses level
/wallet add <address>              watch a public wallet
/wallet remove <address>
/wallet list
```

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | required | Bot token from BotFather |
| `SOLANA_RPC_URL` | public mainnet RPC | Wallet watcher endpoint |
| `POLL_SECONDS` | `30` | Alert check interval |
| `DB_PATH` | `alerts.db` | SQLite state file |

## Deployment

Any host that runs Python works: a small VPS, a container, or a systemd unit.

```ini
# /etc/systemd/system/tg-alerts.service
[Unit]
Description=Solana Telegram Token Alert Bot
After=network-online.target

[Service]
WorkingDirectory=/opt/satwork-tg-alerts
EnvironmentFile=/opt/satwork-tg-alerts/.env
ExecStart=/usr/bin/python3 bot.py
Restart=always

[Install]
WantedBy=multi-user.target
```

Or Docker:

```bash
docker run -d --env-file .env -v "$PWD/data:/data" -e DB_PATH=/data/alerts.db \
  -v "$PWD:/app" -w /app python:3.12-slim python3 bot.py
```

## Tests

```bash
python3 tests/test_bot.py
```

Covers command parsing, contract address validation, alert trigger logic
(price percent, mcap/volume crossing), and the store/command layer with a
dummy token. No network or real bot token needed.
