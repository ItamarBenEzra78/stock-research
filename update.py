"""
Stock Research — Incremental update.
Only fetches new price data since the last stored date per ticker.
Always refreshes fundamentals (they change daily).
"""

import sys
import duckdb
import yfinance as yf
import pandas as pd
from datetime import datetime, timedelta, timezone

from config import DB_PATH, TICKERS
from fetch import create_tables


def update_ticker(con, ticker):
    row = con.execute(
        "SELECT MAX(date) FROM prices WHERE ticker = ?", [ticker]
    ).fetchone()
    last_date = row[0] if row and row[0] else None

    stock = yf.Ticker(ticker)
    info = stock.info

    name = info.get("shortName") or info.get("longName", ticker)
    exchange = info.get("exchange", "")
    con.execute(
        "INSERT OR REPLACE INTO tickers VALUES (?, ?, ?)",
        [ticker, name, exchange],
    )

    if last_date:
        start = (last_date + timedelta(days=1)).strftime("%Y-%m-%d")
        hist = stock.history(start=start, auto_adjust=False)
        label = f"since {start}"
    else:
        hist = stock.history(period="max", auto_adjust=False)
        label = "full history"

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
        con.execute("INSERT OR REPLACE INTO prices SELECT * FROM df")
        print(f"  prices: +{len(df)} rows ({label})")
    else:
        print(f"  prices: up to date")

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
    print("  fundamentals: refreshed")

    divs = stock.dividends
    if not divs.empty:
        df_div = divs.reset_index()
        df_div.columns = ["date", "amount"]
        df_div["ticker"] = ticker
        df_div["date"] = pd.to_datetime(df_div["date"]).dt.date
        df_div = df_div[["ticker", "date", "amount"]]
        con.execute("DELETE FROM dividends WHERE ticker = ?", [ticker])
        con.execute("INSERT INTO dividends SELECT * FROM df_div")

    spl = stock.splits
    if not spl.empty:
        df_spl = spl.reset_index()
        df_spl.columns = ["date", "ratio"]
        df_spl["ticker"] = ticker
        df_spl["date"] = pd.to_datetime(df_spl["date"]).dt.date
        df_spl = df_spl[["ticker", "date", "ratio"]]
        con.execute("DELETE FROM splits WHERE ticker = ?", [ticker])
        con.execute("INSERT INTO splits SELECT * FROM df_spl")


def main():
    tickers = sys.argv[1:] if len(sys.argv) > 1 else TICKERS
    con = duckdb.connect(DB_PATH)
    create_tables(con)

    total = len(tickers)
    failed = []

    for i, ticker in enumerate(tickers, 1):
        print(f"[{i}/{total}] Updating {ticker}...")
        try:
            update_ticker(con, ticker)
        except Exception as e:
            print(f"  ERROR: {e}")
            failed.append(ticker)

    con.close()
    print(f"\nDone. {total - len(failed)}/{total} tickers updated.")
    if failed:
        print(f"Failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
