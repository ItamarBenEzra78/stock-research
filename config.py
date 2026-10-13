"""Stock Research — Configuration"""

from pathlib import Path

# The database lives next to the scripts, regardless of the current working
# directory. Every CLI accepts --db to override it.
DB_PATH = Path(__file__).resolve().parent / "stocks.db"

TICKERS = [
    "AAPL",
    "MSFT",
    "NVDA",
    "TSLA",
    "GOOGL",
    "AMZN",
    "META",
    "JPM",
    "V",
    "JNJ",
]
