# Stock Research — a local equity warehouse you query in SQL

Pull full price history, fundamentals, dividends and splits for any set of
tickers from Yahoo Finance into a single-file DuckDB database, then answer
research questions in plain SQL. No server, no API key, no notebook.

[![CI](https://github.com/ItamarBenEzra78/stock-research/actions/workflows/ci.yml/badge.svg)](https://github.com/ItamarBenEzra78/stock-research/actions/workflows/ci.yml)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)
![DuckDB](https://img.shields.io/badge/storage-DuckDB-yellow.svg)
![Data: Yahoo Finance](https://img.shields.io/badge/data-Yahoo%20Finance-informational.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)

## What it answers

How far did a stock fall from its peak, and how long did it take to recover?
What did dividends add on top of the price move? Which trading days are missing?

## Findings

![Drawdown from running peak for NVDA, AAPL and MSFT](docs/charts/drawdown.png)

From the committed sample run (`fetch.py AAPL MSFT JPM NVDA`, 40,385 daily
bars — [`docs/screenshots/query-shell.png`](docs/screenshots/query-shell.png)),
reproduced exactly by a live load on 2026-10-13:

| Ticker | Max drawdown | Trough | Prior peak → full recovery |
|---|---|---|---|
| NVDA | −89.7% | 2002-10-09 | 2002-01 → 2006-11 (4.9 years) |
| AAPL | −82.2% | 1997-12-23 | 1991-04 → 1999-09 (8.4 years) |
| JPM | −81.7% | 1990-10-31 | 1986-03 → 1995-08 (9.4 years) |
| MSFT | −74.6% | 2009-03-09 | 1999-12 → 2016-10 (16.8 years) |

- Every "winner" above spent 5–17 years below a previous high (query #8;
  recovery dates from the same live load).
- Dividends matter: over the 10 years to 2026-10-12, JNJ returned +123% on
  price but +193% with dividends reinvested (query #13, live load).
- All figures are price returns on `close` unless stated; see data notes.

## What this demonstrates

- **SQL modelling** — five tables with composite primary keys on
  `(ticker, date)`; split-adjusted and total-return closes kept side by side.
- **Analytical SQL** — window functions (`LAG`, running `MAX`, rolling
  `STDDEV`), `QUALIFY`, `arg_max` / `arg_min`, `corr()`, `MEDIAN`, interval
  arithmetic — 13 documented queries in [`EXAMPLES.md`](EXAMPLES.md).
- **ETL discipline** — one loader for full and incremental runs, one
  transaction per ticker, idempotent `INSERT OR REPLACE`, a 7-day re-fetch
  window for revised bars, and a full reload when a new split back-adjusts
  the history ([`docs/SCHEMA.md`](docs/SCHEMA.md#write-semantics)).
- **Testing** — 32 offline pytest cases with a fake Yahoo client and an
  in-memory DuckDB, including a smoke test that runs every query in
  `EXAMPLES.md`; ruff + pytest in CI on Python 3.11 and 3.12.

## Run it

```bash
git clone https://github.com/ItamarBenEzra78/stock-research.git
cd stock-research
pip install -r requirements.txt

python fetch.py                 # full history for every ticker in config.py
python fetch.py AAPL MSFT       # or a subset
python update.py                # daily: last 7 days re-fetched, fundamentals refreshed
python query.py                 # interactive SQL shell (.tables .schema .count .quit)
python charts.py                # docs/charts/drawdown.png for NVDA AAPL MSFT

pip install -r requirements-dev.txt && pytest -q && ruff check .
```

Every script accepts `--db path.db`. The database is git-ignored; delete it
to start over. Edit the universe in `config.py`.

## Queries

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
| 10 | Data quality: no discontinuity across split dates | correlated subquery |
| 11 | Data quality: missing trading days | `date - LAG(date)` |
| 12 | P/E vs. sector median | `MEDIAN` + join |
| 13 | Price return vs. total return | `close` vs `adj_close` over 10 years |

Full SQL and expected output: [`EXAMPLES.md`](EXAMPLES.md).

## Project structure

```
stock-research/
├── config.py             # DB path (script-relative) + ticker universe
├── pipeline.py           # shared loader: schema, load_ticker(), run()
├── fetch.py              # CLI: full load
├── update.py             # CLI: incremental load with split detection
├── query.py              # CLI: interactive SQL shell
├── charts.py             # renders docs/charts/drawdown.png
├── EXAMPLES.md           # 13 documented analytical queries
├── docs/
│   ├── SCHEMA.md         # ERD, column dictionary, write semantics
│   ├── charts/           # drawdown.png (generated)
│   └── screenshots/      # sample run of query.py
├── tests/test_pipeline.py
├── .github/workflows/ci.yml
├── pyproject.toml · requirements.txt · requirements-dev.txt
└── LICENSE
```

## Data notes

- `close` is Yahoo's **split-adjusted** close; `adj_close` is additionally
  **dividend-adjusted**. Queries #2, #3 and #6–#9 therefore measure price
  returns (dividends excluded); use `adj_close` for total returns (#13).
- A new split rescales the whole history on Yahoo's side; `update.py`
  detects it and reloads the ticker. Dividends shift `adj_close` the same
  way but are not detected row by row — run `fetch.py` periodically.
- Missing values (`NaN`) are stored as `NULL`; `updated_at` is naive UTC.
- `fundamentals` is a single snapshot per ticker, not a history.
- Yahoo Finance is unofficial and rate-limited; fetch large universes in
  batches.

## Roadmap

- Parquet export for pandas / Polars consumers
- `fundamentals_history` as a slowly changing dimension (type 2)
- Batch fetching with backoff for larger universes

## License

[MIT](LICENSE) © 2026 Itamar Ben Ezra
