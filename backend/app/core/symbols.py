# NSE listing circular NSE/CML/67420, effective 9 April 2025.
PROVIDER_SYMBOLS = {"ZOMATO.NS": "ETERNAL.NS"}


def provider_symbol(symbol: str) -> str:
    """Resolve renamed instruments while preserving stored watchlist keys."""
    return PROVIDER_SYMBOLS.get(symbol, symbol)
