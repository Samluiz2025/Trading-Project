# Starts the live scanner. Scans right after every 15-minute candle closes.
# Optional environment variables:
#   SCANNER_SOURCE   auto | yfinance | mt5        (default auto)
#   SCANNER_UNIVERSE all | watchlist | forex | metals | indices | crypto
#   SCANNER_SYMBOLS  comma list, e.g. "EURUSD,GBPUSD,XAUUSD"
#   SCANNER_TRADE_SYMBOLS  symbols with a validated edge (A/B setups), default "XAUUSD"; others are watch-only
#   SCANNER_WATCH_ALERTS   true/false – Telegram alerts for watch-only setups (default true)
#   RISK_MAX_TRADE_SIGNALS_PER_DAY  A/B setups per day (default 2)
#   TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID
#   RISK_ACCOUNT_SIZE, RISK_RISK_PER_TRADE_PCT, RISK_MAX_DAILY_LOSS_R, RISK_MAX_OPEN_TRADES
$ErrorActionPreference = "Stop"
$workspace = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $workspace
$python = Join-Path $workspace ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }
& $python run_bot.py
