# Stock Research — a local equity warehouse you query in SQL

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![DuckDB](https://img.shields.io/badge/storage-DuckDB-yellow.svg)
![Data: Yahoo Finance](https://img.shields.io/badge/data-Yahoo%20Finance-informational.svg)

*Pull full price history, fundamentals, dividends, and splits for any set of
tickers into a single-file DuckDB database, then ask questions in plain SQL —
no server, no API key, no notebook required.*

## Executive summary

- **Data:** Yahoo Finance via `yfinance` — daily OHLCV back to listing,
  trailing fundamentals, dividend and split events. Free, keyless.
- **Question it answers:** "Give me a research-grade equity dataset on my
  laptop that I can join, window, and aggregate in SQL without standing up
  infrastructure."
- **What it is:** three small scripts (`fetch`, `update`, `query`) around a
  five-table DuckDB schema with composite primary keys, plus a library of
  **12 documented analytical queries** covering returns, volatility,
  drawdown, yield, correlation, and data-quality checks.
- **Design choice:** incremental updates only fetch rows after each ticker's
  `MAX(date)`; every write path is idempotent, so reruns are safe.

## What it looks like

```
$ python query.py

Stock Research SQL Shell
Database: stocks.db
Type SQL queries, or use these shortcuts:
  .tables    — list all tables
  .schema    — show full schema
  .count     — row counts per table
  .quit      — exit

sql> SELECT ticker, ROUND(MIN(drawdown)*100,1) AS max_dd_pct
  ..   FROM ( SELECT ticker, close / MAX(close) OVER (PARTITION BY ticker ORDER BY date) - 1 AS drawdown FROM prices )
  ..   GROUP BY ticker ORDER BY max_dd_pct;
ticker | max_dd_pct
-------+-----------
...
(10 rows)
```

![query.py running the max-drawdown query on a real Yahoo Finance load](docs/screenshots/query-shell.png)

*Genuine output of `python query.py` after `python fetch.py AAPL MSFT JPM NVDA`
(40,385 daily price rows); the SQL is query #8 in [`EXAMPLES.md`](EXAMPLES.md).
Interactive prompts trimmed for readability.*

## Architecture

```mermaid
flowchart LR
    YF["Yahoo Finance<br/>(yfinance, no key)"]
    F["fetch.py<br/>full load per ticker"]
    U["update.py<br/>incremental: rows > MAX(date)"]
    DB[("stocks.db<br/>DuckDB · 5 tables<br/>composite PKs")]
    Q["query.py<br/>interactive SQL REPL"]
    EX["EXAMPLES.md<br/>12 analytical queries"]

    YF --> F --> DB
    YF --> U --> DB
    DB --> Q
    EX -.run in.-> Q
```

Schema and column dictionary: [`docs/SCHEMA.md`](docs/SCHEMA.md).

## What this project demonstrates

- **SQL modelling** — a normalised five-table schema with composite primary
  keys on `(ticker, date)`; raw vs. adjusted close kept side by side so
  split effects are visible, not hidden.
- **Analytical SQL** — window functions (`LAG`, running `MAX`, rolling
  `STDDEV`), `QUALIFY`, `arg_max` / `arg_min`, `corr()`, `MEDIAN`, date
  arithmetic — see [`EXAMPLES.md`](EXAMPLES.md).
- **ETL discipline** — separate full-load and incremental paths; idempotent
  `INSERT OR REPLACE` / `DELETE + reload` semantics documented per table.
- **API ingestion** — third-party data with per-ticker error isolation
  (one bad symbol never aborts the run).
- **Developer ergonomics** — a REPL with schema introspection and formatted
  output so the database is explorable without leaving the terminal.
- **Data quality** — an explicit gap-detection query to catch missing
  trading days before they bias a rolling statistic.

## Run it

```bash
git clone https://github.com/ItamarBenEzra78/stock-research.git
cd stock-research
pip install -r requirements.txt

python fetch.py            # first run: full history for every ticker in config.py (a few minutes)
python fetch.py AAPL MSFT  # …or just a few
python update.py           # daily: only new rows + refreshed fundamentals
python query.py            # interactive SQL
```

Edit the universe in `config.py`:

```python
TICKERS = ["AAPL", "MSFT", "NVDA", "TSLA", "GOOGL", "AMZN", "META", "JPM", "V", "JNJ"]
```

The database is a single file, `stocks.db`, git-ignored. Delete it to start
over.

## SQL analysis examples

Twelve documented queries live in [`EXAMPLES.md`](EXAMPLES.md). If you only
read five, read these — together they cover joins, CTEs, aggregation, window
functions, ranking, rolling statistics, date logic, and a data-quality check:

| Start here | Query | What it proves |
|---|---|---|
| [#2](EXAMPLES.md#2-year-to-date-return) | Year-to-date return | CTEs, `date_trunc`, `arg_min` / `arg_max` |
| [#4](EXAMPLES.md#4-trailing-12-month-dividend-yield) | Trailing-12-month dividend yield | multi-table join, interval filter, derived metric |
| [#6](EXAMPLES.md#6-30-day-rolling-volatility-annualised) | 30-day rolling volatility | `LAG`, rolling `STDDEV … ROWS 29 PRECEDING`, `QUALIFY` ranking |
| [#8](EXAMPLES.md#8-maximum-drawdown-peak-to-trough) | Maximum drawdown | running-`MAX` window, nested CTEs |
| [#11](EXAMPLES.md#11-data-quality-check--missing-trading-days) | Missing trading days | date arithmetic with `LAG`, data-quality gate |

Full list:

| # | Question | Technique |
|---|---|---|
| 1 | Latest close per ticker | `QUALIFY ROW_NUMBER()` |
| 2 | Year-to-date return | `arg_min` / `arg_max` by date |
| 3 | 52-week high/low and distance from high | interval filter + aggregates |
| 4 | Trailing-12-month dividend yield | join dividends → latest price |
| 5 | Sector breakdown of market cap | group + `AVG` |
| 6 | 30-day rolling annualised volatility | `STDDEV … OVER (ROWS 29 PRECEDING)` |
| 7 | Best / worst single day | `arg_max(date, ret)` |
| 8 | Maximum drawdown | running `MAX` window |
| 9 | Daily-return correlation between two tickers | self-join + `corr()` |
| 10 | How splits move raw vs. adjusted close | correlated subquery |
| 11 | Missing trading days (data quality) | `date - LAG(date)` |
| 12 | P/E vs. sector median | `MEDIAN` + join |

Full SQL for each: [`EXAMPLES.md`](EXAMPLES.md).

## Project structure

```
stock-research/
├── config.py        # DB path + ticker universe
├── fetch.py         # full load: creates tables, loads every ticker
├── update.py        # incremental load since MAX(date) per ticker
├── query.py         # interactive SQL shell with .tables/.schema/.count
├── EXAMPLES.md      # 12 documented analytical queries
├── docs/
│   └── SCHEMA.md    # ERD + column dictionary + write semantics
└── requirements.txt # duckdb, yfinance, pandas
```

## Limitations

- Yahoo Finance is unofficial and rate-limited; a large universe should be
  fetched in batches.
- `fundamentals` is a single snapshot per ticker (overwritten on refresh),
  not a history — trend analysis on P/E needs a separate time-stamped table.
- `dividends` / `splits` are fully reloaded on each update rather than
  merged; fine for their size, not for very long histories.
- No adjustment is applied by this project; `adj_close` comes from Yahoo.

## Roadmap

- [ ] Time-stamped `fundamentals_history` table
- [ ] Batch fetching with backoff for larger universes
- [ ] Optional Parquet export for use from pandas / Polars
