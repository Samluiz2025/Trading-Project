from __future__ import annotations

SYMBOL_ALIASES = {
    "JP225": "JPN225",
    "US100": "NAS100",
    "SPX500": "SP500",
    "GER30": "GER40",
    "DE40": "GER40",
}


def normalize_instrument_symbol(symbol: str) -> str:
    normalized = str(symbol or "").strip().upper()
    return SYMBOL_ALIASES.get(normalized, normalized)


CORE_WATCHLIST_FOREX = [
    "EURUSD", "GBPUSD", "AUDUSD", "AUDCAD", "NZDUSD", "EURGBP", "GBPAUD", "GBPNZD",
    "USDCHF", "USDJPY", "AUDJPY", "CHFJPY", "CADJPY", "GBPJPY", "GBPCHF",
]

ALL_FOREX_PAIRS = [
    "EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "USDCAD", "USDCHF", "USDJPY",
    "EURGBP", "EURCHF", "EURAUD", "EURCAD", "EURJPY", "GBPJPY", "GBPCHF", "GBPAUD",
    "GBPNZD", "GBPCAD", "AUDJPY", "AUDNZD", "AUDCAD", "AUDCHF", "CADJPY", "CADCHF", "CHFJPY",
]

WATCHLIST_METALS = ["XAUUSD", "USOIL"]
WATCHLIST_INDICES = ["NAS100", "SP500", "US30", "GER40", "UK100", "JPN225"]
WATCHLIST_CRYPTO = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]

APPROVED_SYMBOLS = ALL_FOREX_PAIRS + WATCHLIST_METALS + WATCHLIST_INDICES + WATCHLIST_CRYPTO

CRYPTO_SYMBOLS = set(WATCHLIST_CRYPTO) | {"BNBUSDT", "XRPUSDT"}
INDEX_SYMBOLS = set(WATCHLIST_INDICES)
COMMODITY_SYMBOLS = {"XAUUSD", "XAGUSD", "USOIL"}

# Pairs that all express one USD view – capped per direction by the risk manager
USD_MAJORS = {"EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "USDCAD", "USDCHF", "USDJPY", "XAUUSD"}

# Currency exposure used by the news filter
_INDEX_CCY = {"NAS100": "USD", "SP500": "USD", "US30": "USD", "GER40": "EUR",
              "UK100": "GBP", "JPN225": "JPY", "USOIL": "USD"}


def get_instrument_universe(group: str = "all") -> list[str]:
    normalized = (group or "all").strip().lower()
    if normalized == "watchlist":
        return CORE_WATCHLIST_FOREX + WATCHLIST_METALS + WATCHLIST_INDICES + WATCHLIST_CRYPTO
    if normalized == "forex":
        return list(ALL_FOREX_PAIRS)
    if normalized == "metals":
        return list(WATCHLIST_METALS)
    if normalized == "indices":
        return list(WATCHLIST_INDICES)
    if normalized == "crypto":
        return list(WATCHLIST_CRYPTO)
    return list(APPROVED_SYMBOLS)


def is_supported_symbol(symbol: str) -> bool:
    return normalize_instrument_symbol(symbol) in APPROVED_SYMBOLS


def asset_class(symbol: str) -> str:
    s = normalize_instrument_symbol(symbol)
    if s in CRYPTO_SYMBOLS:
        return "crypto"
    if s in INDEX_SYMBOLS:
        return "index"
    if s in COMMODITY_SYMBOLS:
        return "commodity"
    return "forex"


def symbol_currencies(symbol: str) -> tuple[str, ...]:
    s = normalize_instrument_symbol(symbol)
    if s in _INDEX_CCY:
        return (_INDEX_CCY[s],)
    if s in CRYPTO_SYMBOLS:
        return ("USD",)
    if len(s) == 6:
        return (s[:3], s[3:])
    return ("USD",)


def trades_around_the_clock(symbol: str) -> bool:
    return asset_class(symbol) == "crypto"
