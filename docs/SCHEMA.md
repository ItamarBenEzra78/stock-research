# Schema

Five tables in a single DuckDB file (`stocks.db`). `tickers` is the parent;
everything else keys on `ticker`.

```mermaid
erDiagram
    tickers ||--o{ prices     : has
    tickers ||--|| fundamentals : has
    tickers ||--o{ dividends  : pays
    tickers ||--o{ splits     : undergoes

    tickers {
        VARCHAR ticker PK
        VARCHAR name
        VARCHAR exchange
    }
    prices {
        VARCHAR ticker PK
        DATE    date   PK
        DOUBLE  open
        DOUBLE  high
        DOUBLE  low
        DOUBLE  close
        DOUBLE  adj_close
        BIGINT  volume
    }
    fundamentals {
        VARCHAR   ticker PK
        BIGINT    market_cap
        DOUBLE    pe_ratio
        DOUBLE    eps
        BIGINT    revenue
        VARCHAR   sector
        VARCHAR   industry
        VARCHAR   country
        VARCHAR   currency
        TIMESTAMP updated_at
    }
    dividends {
        VARCHAR ticker PK
        DATE    date   PK
        DOUBLE  amount
    }
    splits {
        VARCHAR ticker PK
        DATE    date   PK
        DOUBLE  ratio
    }
```

## Column dictionary

### `tickers`
| Column | Type | Notes |
|---|---|---|
| `ticker` | VARCHAR, PK | Yahoo Finance symbol, e.g. `AAPL`. |
| `name` | VARCHAR | `shortName` falling back to `longName`. |
| `exchange` | VARCHAR | Exchange code as reported by Yahoo (`NMS`, `NYQ`, …). |

### `prices`
| Column | Type | Notes |
|---|---|---|
| `ticker` | VARCHAR, PK | |
| `date` | DATE, PK | Trading day. Composite PK prevents duplicate bars. |
| `open` / `high` / `low` / `close` | DOUBLE | **Split-adjusted** by Yahoo (historical prices are scaled so the series is continuous across splits). Not dividend-adjusted. |
| `adj_close` | DOUBLE | Split- **and dividend-adjusted** close — use it for total returns. Fetched with `auto_adjust=False` so both columns are kept. |
| `volume` | BIGINT | Shares traded (split-adjusted like the prices). |

Missing values from Yahoo (`NaN`) are stored as `NULL`, never as a NaN double.

### `fundamentals`
| Column | Type | Notes |
|---|---|---|
| `ticker` | VARCHAR, PK | One row per ticker; overwritten on each refresh. |
| `market_cap` | BIGINT | USD unless `currency` says otherwise. |
| `pe_ratio` | DOUBLE | Trailing P/E. NULL for loss-making companies. |
| `eps` | DOUBLE | Trailing EPS. |
| `revenue` | BIGINT | Trailing-12-month total revenue. |
| `sector` / `industry` | VARCHAR | Yahoo classification. |
| `country` / `currency` | VARCHAR | |
| `updated_at` | TIMESTAMP | Time of last refresh, stored as **naive UTC** (no timezone, always UTC). |

### `dividends`
| Column | Type | Notes |
|---|---|---|
| `ticker` / `date` | PK | Ex-dividend date. |
| `amount` | DOUBLE | Per-share cash amount. |

### `splits`
| Column | Type | Notes |
|---|---|---|
| `ticker` / `date` | PK | Split effective date. |
| `ratio` | DOUBLE | e.g. `4.0` for a 4-for-1 split. |

## Write semantics

Both scripts call the same `pipeline.load_ticker()`; one ticker is one
transaction (`BEGIN` … `COMMIT`, `ROLLBACK` on error), so a failure never
leaves a ticker half-written.

| Script | `prices` | `fundamentals` | `dividends` / `splits` |
|---|---|---|---|
| `fetch.py` | `DELETE` then full reload for the ticker | `INSERT OR REPLACE` | `DELETE` then full reload |
| `update.py` | `INSERT OR REPLACE` of rows from **`MAX(date) − 7 days`** onwards | `INSERT OR REPLACE` | `INSERT OR REPLACE` of events in the same window |

Composite primary keys on `(ticker, date)` make both scripts idempotent —
rerunning is safe.

### Why the 7-day overlap

Yahoo's most recent bar is often partial (written during the session) and
occasionally revised afterwards. Re-fetching a week and letting the primary
key resolve the conflict replaces those rows instead of freezing them.

### Why a new split forces a full reload

`close` is split-adjusted, so when a split happens Yahoo rescales the
**entire** history. `update.py` compares the splits in the fetched window with
the stored `splits` rows; a split that is not stored yet switches that ticker
to the `fetch.py` path (delete + full reload) in the same run.

Dividends move the basis of `adj_close` in the same way (every earlier row is
scaled down a little on each ex-dividend date), but that shift is not detected
row by row. If exact `adj_close` matters, run `fetch.py` periodically or after
an ex-dividend date; `close` is unaffected.

### Skipped tickers

A symbol that returns no price history **and** no company info (typically a
typo or a delisted ticker) is logged and skipped; no rows are written.
