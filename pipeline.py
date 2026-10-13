"""
Stock Research — shared Yahoo Finance → DuckDB loader.

`fetch.py` and `update.py` are thin CLIs over `load_ticker()`. One ticker is
one transaction: either every table is updated or none is.

Adjustment semantics (important for anything derived from `prices`):

* Yahoo's `Close` is already split-adjusted; `Adj Close` is additionally
  adjusted for dividends. We store both as `close` / `adj_close`.
* When a new split happens, Yahoo back-adjusts the whole history, so the
  stored rows are stale. `load_ticker(since=...)` detects a split that is not
  yet in `splits` and falls back to a full reload for that ticker.
* A new dividend shifts the basis of `adj_close` for all earlier rows as well,
  but that is not detected row by row; run `fetch.py` periodically (or after
  an ex-dividend date) if you need `adj_close` to be exact across the history.
"""

import argparse
import logging
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import duckdb
import pandas as pd
import yfinance as yf

from config import DB_PATH, TICKERS

log = logging.getLogger("stock_research")

PRICE_COLS = ["ticker", "date", "open", "high", "low", "close", "adj_close", "volume"]
FUNDAMENTAL_KEYS = {
    "market_cap": "marketCap",
    "pe_ratio": "trailingPE",
    "eps": "trailingEps",
    "revenue": "totalRevenue",
    "sector": "sector",
    "industry": "industry",
    "country": "country",
    "currency": "currency",
}
# Incremental runs re-fetch this many days before MAX(date) so that partial
# bars (today's row written mid-session) and late revisions are overwritten.
REFETCH_OVERLAP_DAYS = 7


# --------------------------------------------------------------------------- schema
def create_tables(con: duckdb.DuckDBPyConnection) -> None:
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


# --------------------------------------------------------------------------- helpers
def utcnow_naive() -> datetime:
    """Current UTC time without tzinfo — the convention for `updated_at`."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _normalise_prices(hist: pd.DataFrame, ticker: str) -> pd.DataFrame:
    """yfinance history frame → rows matching the `prices` table.

    Numeric columns use pandas nullable dtypes so a missing value (NaN) is
    stored as SQL NULL, never as a NaN double."""
    df = hist.reset_index()
    df.columns = [str(c).lower().replace(" ", "_") for c in df.columns]
    df["ticker"] = ticker
    df["date"] = pd.to_datetime(df["date"]).dt.date
    for col in PRICE_COLS[2:]:
        values = pd.to_numeric(df[col], errors="coerce") if col in df.columns else pd.Series(
            [None] * len(df), dtype="float64", index=df.index)
        df[col] = values.round().astype("Int64") if col == "volume" else values.astype("Float64")
    df = df[PRICE_COLS]
    return df.drop_duplicates(subset=["ticker", "date"], keep="last")


def _event_frame(series: pd.Series, ticker: str, value_col: str) -> pd.DataFrame:
    """A dated series of dividends or splits → rows for its table (zeros dropped)."""
    s = series[series > 0] if len(series) else series
    df = s.reset_index()
    df.columns = ["date", value_col]
    df["ticker"] = ticker
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df = df[["ticker", "date", value_col]].drop_duplicates(subset=["ticker", "date"], keep="last")
    return df


def _fetch_history(stock, since: Optional[date]) -> pd.DataFrame:
    kwargs = {"auto_adjust": False, "actions": True}
    if since is None:
        return stock.history(period="max", **kwargs)
    return stock.history(start=since.strftime("%Y-%m-%d"), **kwargs)


def _events(stock, hist: pd.DataFrame, ticker: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Dividends and splits, taken from the history frame when it carries them
    (one network call) and from the per-ticker endpoints otherwise."""
    if {"Dividends", "Stock Splits"} <= set(hist.columns):
        return (
            _event_frame(hist["Dividends"], ticker, "amount"),
            _event_frame(hist["Stock Splits"], ticker, "ratio"),
        )
    log.debug("%s: history has no action columns, fetching dividends/splits separately", ticker)
    return (
        _event_frame(stock.dividends, ticker, "amount"),
        _event_frame(stock.splits, ticker, "ratio"),
    )


def _has_info(info: Optional[dict]) -> bool:
    keys = ("shortName", "longName", "exchange", "marketCap", "sector")
    return bool(info) and any(info.get(k) is not None for k in keys)


# --------------------------------------------------------------------------- writes
def _upsert_ticker(con, ticker: str, info: dict) -> None:
    name = info.get("shortName") or info.get("longName") or ticker
    con.execute(
        "INSERT OR REPLACE INTO tickers VALUES (?, ?, ?)",
        [ticker, name, info.get("exchange", "")],
    )


def _upsert_fundamentals(con, ticker: str, info: dict) -> None:
    values = [ticker] + [info.get(k) for k in FUNDAMENTAL_KEYS.values()] + [utcnow_naive()]
    con.execute("INSERT OR REPLACE INTO fundamentals VALUES (?,?,?,?,?,?,?,?,?,?)", values)


def _write_prices(con, df: pd.DataFrame, ticker: str, full: bool) -> None:
    if full:
        con.execute("DELETE FROM prices WHERE ticker = ?", [ticker])
    if df.empty:
        return
    con.register("_prices_in", df)
    try:
        cols = ", ".join(PRICE_COLS)
        con.execute(f"INSERT OR REPLACE INTO prices ({cols}) SELECT {cols} FROM _prices_in")
    finally:
        con.unregister("_prices_in")


def _reload_events(con, ticker: str, dividends: pd.DataFrame, splits: pd.DataFrame,
                   full: bool) -> None:
    """Full load: DELETE + reload. Incremental: upsert the events of the window."""
    for table, df in (("dividends", dividends), ("splits", splits)):
        if full:
            con.execute(f"DELETE FROM {table} WHERE ticker = ?", [ticker])
        if df.empty:
            continue
        con.register("_events_in", df)
        try:
            con.execute(f"INSERT OR REPLACE INTO {table} SELECT * FROM _events_in")
        finally:
            con.unregister("_events_in")


def _stored_split_dates(con, ticker: str) -> set:
    rows = con.execute("SELECT date FROM splits WHERE ticker = ?", [ticker]).fetchall()
    return {r[0] for r in rows}


def last_price_date(con, ticker: str) -> Optional[date]:
    row = con.execute("SELECT MAX(date) FROM prices WHERE ticker = ?", [ticker]).fetchone()
    return row[0] if row else None


def incremental_since(con, ticker: str) -> Optional[date]:
    """Start date for an incremental run: MAX(date) - overlap, or None for a full load."""
    last = last_price_date(con, ticker)
    if last is None:
        return None
    return last - timedelta(days=REFETCH_OVERLAP_DAYS)


# --------------------------------------------------------------------------- loader
def load_ticker(con, ticker: str, since: Optional[date] = None) -> dict[str, object]:
    """Load one ticker. `since=None` is a full reload; otherwise rows from
    `since` onwards are upserted (INSERT OR REPLACE), events of the window are
    upserted, and a split not yet in `splits` escalates to a full reload.

    Returns a small summary dict (used for logging and tests)."""
    stock = yf.Ticker(ticker)
    info = stock.info or {}
    hist = _fetch_history(stock, since)

    if hist.empty and not _has_info(info):
        log.warning("%s: no price history and no company info — skipped", ticker)
        return {"ticker": ticker, "skipped": True}

    dividends, splits = _events(stock, hist, ticker)
    full = since is None
    if not full:
        new_splits = set(splits["date"]) - _stored_split_dates(con, ticker)
        if new_splits:
            log.info("%s: new split on %s — history is back-adjusted, reloading fully",
                     ticker, ", ".join(str(d) for d in sorted(new_splits)))
            hist = _fetch_history(stock, None)
            dividends, splits = _events(stock, hist, ticker)
            full = True

    prices = _normalise_prices(hist, ticker) if not hist.empty else pd.DataFrame(columns=PRICE_COLS)

    con.execute("BEGIN TRANSACTION")
    try:
        _upsert_ticker(con, ticker, info)
        _write_prices(con, prices, ticker, full)
        _upsert_fundamentals(con, ticker, info)
        _reload_events(con, ticker, dividends, splits, full)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise

    summary = {
        "ticker": ticker,
        "skipped": False,
        "full": full,
        "prices": len(prices),
        "dividends": len(dividends),
        "splits": len(splits),
    }
    log.info("%s: %s prices (%s), %s dividends, %s splits, fundamentals refreshed",
             ticker, summary["prices"], "full reload" if full else f"since {since}",
             summary["dividends"], summary["splits"])
    return summary


def run(tickers: Iterable[str], db_path: Path, incremental: bool) -> int:
    """Load every ticker; return 1 if any failed, else 0."""
    tickers = list(tickers)
    con = duckdb.connect(str(db_path))
    failed: list[str] = []
    skipped: list[str] = []
    try:
        create_tables(con)
        for i, ticker in enumerate(tickers, 1):
            log.info("[%d/%d] %s", i, len(tickers), ticker)
            try:
                since = incremental_since(con, ticker) if incremental else None
                if load_ticker(con, ticker, since)["skipped"]:
                    skipped.append(ticker)
            except Exception:
                log.exception("%s: failed", ticker)
                failed.append(ticker)
    finally:
        con.close()

    log.info("Done. %d/%d tickers loaded into %s (%d skipped)",
             len(tickers) - len(failed) - len(skipped), len(tickers), db_path, len(skipped))
    if failed:
        log.error("Failed: %s", ", ".join(failed))
        return 1
    return 0


def build_parser(description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("tickers", nargs="*", default=TICKERS,
                        help="symbols to load (default: TICKERS in config.py)")
    parser.add_argument("--db", type=Path, default=DB_PATH,
                        help="DuckDB file (default: %(default)s)")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    return parser


def configure_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
