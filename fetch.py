"""
Stock Research — Full data fetch pipeline.
Downloads OHLCV, fundamentals, dividends, and splits for all tickers
and loads them into a local DuckDB database.
"""

import sys
import duckdb
import yfinance as yf
import pandas as pd
from datetime import datetime, timezone

from config import DB_PATH, TICKERS


def create_tables(con):
    con.execute("""
        CREATE TABLE IF NOT EXISTS tickers (
            ticker VARCHAR PRIMARY KEY,
            name VARCHAR,
            exchange VARCHAR
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS prices (
            ticker VARCHAR,
            date DATE,
            open DOUBLE,
            high DOUBLE,
            low DOUBLE,
            close DOUBLE,
            adj_close DOUBLE,
            volume BIGINT,
            PRIMARY KEY (ticker, date)
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS fundamentals (
            ticker VARCHAR PRIMARY KEY,
            market_cap BIGINT,
            pe_ratio DOUBLE,
            eps DOUBLE,
            revenue BIGINT,
            sector VARCHAR,
            industry VARCHAR,
            country VARCHAR,
            currency VARCHAR,
            updated_at TIMESTAMP
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS dividends (
            ticker VARCHAR,
            date DATE,
            amount DOUBLE,
            PRIMARY KEY (ticker, date)
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS splits (
            ticker VARCHAR,
            date DATE,
            ratio DOUBLE,
            PRIMARY KEY (ticker, date)
        )
    """)


def fetch_ticker(con, ticker):
    stock = yf.Ticker(ticker)
    info = stock.info

    name = info.get("shortName") or info.get("longName", ticker)
    exchange = info.get("exchange", "")
    con.execute(
        "INSERT OR REPLACE INTO tickers VALUES (?, ?, ?)",
        [ticker, name, exchange],
    )

    hist = stock.history(period="max", auto_adjust=False)
    if not hist.empty:
        df = hist.reset_index()
        df.columns = [c.lower().replace(" ", "_") for c in df.columns]
        df["ticker"] = ticker
        df["date"] = pd.to_datetime(df["date"]).dt.date

        cols = ["ticker", "date", "open", "high", "low", "close", "adj_close", "volume"]
        for col in cols:
            if col not in df.columns:
                df[col] = None
        df = df[cols]

        con.execute("DELETE FROM prices WHERE ticker = ?", [ticker])
        con.execute("INSERT INTO prices SELECT * FROM df")
        print(f"  prices: {len(df)} rows")
    else:
        print("  prices: no data")

    con.execute("INSERT OR REPLACE INTO fundamentals VALUES (?,?,?,?,?,?,?,?,?,?)", [
        ticker,
        info.get("marketCap"),
        info.get("trailingPE"),
        info.get("trailingEps"),
        info.get("totalRevenue"),
        info.get("sector"),
        info.get("industry"),
        info.get("country"),
        info.get("currency"),
        datetime.now(timezone.utc),
    ])
    print("  fundamentals: updated")

    divs = stock.dividends
    if not divs.empty:
        df_div = divs.reset_index()
        df_div.columns = ["date", "amount"]
        df_div["ticker"] = ticker
        df_div["date"] = pd.to_datetime(df_div["date"]).dt.date
        df_div = df_div[["ticker", "date", "amount"]]
        con.execute("DELETE FROM dividends WHERE ticker = ?", [ticker])
        con.execute("INSERT INTO dividends SELECT * FROM df_div")
        print(f"  dividends: {len(df_div)} rows")
    else:
        print("  dividends: none")

    spl = stock.splits
    if not spl.empty:
        df_spl = spl.reset_index()
        df_spl.columns = ["date", "ratio"]
        df_spl["ticker"] = ticker
        df_spl["date"] = pd.to_datetime(df_spl["date"]).dt.date
        df_spl = df_spl[["ticker", "date", "ratio"]]
        con.execute("DELETE FROM splits WHERE ticker = ?", [ticker])
        con.execute("INSERT INTO splits SELECT * FROM df_spl")
        print(f"  splits: {len(df_spl)} rows")
    else:
        print("  splits: none")


def main():
    tickers = sys.argv[1:] if len(sys.argv) > 1 else TICKERS
    con = duckdb.connect(DB_PATH)
    create_tables(con)

    total = len(tickers)
    failed = []

    for i, ticker in enumerate(tickers, 1):
        print(f"\n[{i}/{total}] Fetching {ticker}...")
        try:
            fetch_ticker(con, ticker)
        except Exception as e:
            print(f"  ERROR: {e}")
            failed.append(ticker)

    con.close()

    print(f"\nDone. {total - len(failed)}/{total} tickers loaded into {DB_PATH}")
    if failed:
        print(f"Failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
