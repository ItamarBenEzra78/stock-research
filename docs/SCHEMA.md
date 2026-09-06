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
| `open` / `high` / `low` / `close` | DOUBLE | Raw, **not** split-adjusted. |
| `adj_close` | DOUBLE | Split- and dividend-adjusted close (`auto_adjust=False` keeps both). |
| `volume` | BIGINT | Shares traded. |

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
| `updated_at` | TIMESTAMP | UTC time of last refresh. |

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

| Script | `prices` | `fundamentals` | `dividends` / `splits` |
|---|---|---|---|
| `fetch.py` | `DELETE` then full reload for the ticker | `INSERT OR REPLACE` | `DELETE` then full reload |
| `update.py` | `INSERT OR REPLACE` of rows **after** `MAX(date)` | `INSERT OR REPLACE` | `DELETE` then full reload |

Composite primary keys on `(ticker, date)` make both scripts idempotent —
rerunning is safe.
