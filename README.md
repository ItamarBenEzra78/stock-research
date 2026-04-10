# Stock Research

Local stock market research system. Fetches data from Yahoo Finance, stores in DuckDB, query with SQL.

## Setup

```bash
pip install -r requirements.txt
```

## Usage

### 1. Fetch all data (first run)

```bash
python fetch.py
```

Downloads full price history, fundamentals, dividends, and splits for all tickers in `config.py`. Takes a few minutes on first run.

Fetch specific tickers only:

```bash
python fetch.py AAPL MSFT
```

### 2. Update (daily)

```bash
python update.py
```

Only fetches new prices since the last stored date. Refreshes fundamentals.

### 3. Query

```bash
python query.py
```

Interactive SQL shell. Type any SQL query, or use shortcuts:

| Command   | Description        |
|-----------|--------------------|
| `.tables` | List all tables    |
| `.schema` | Show full schema   |
| `.count`  | Row counts         |
| `.quit`   | Exit               |

## Example queries

```sql
-- Top stocks by market cap
SELECT ticker, market_cap, sector FROM fundamentals ORDER BY market_cap DESC LIMIT 10;

-- Best performing stocks last 30 days
SELECT ticker,
  ROUND(((LAST(close) - FIRST(close)) / FIRST(close)) * 100, 2) AS return_pct
FROM prices
WHERE date >= CURRENT_DATE - INTERVAL 30 DAY
GROUP BY ticker
ORDER BY return_pct DESC;

-- Tech stocks with P/E under 20
SELECT ticker, pe_ratio, market_cap FROM fundamentals
WHERE sector = 'Technology' AND pe_ratio < 20
ORDER BY market_cap DESC;

-- 5-day vs 30-day average volume
SELECT ticker,
  AVG(volume) FILTER (WHERE date >= CURRENT_DATE - 5) AS avg_vol_5d,
  AVG(volume) FILTER (WHERE date >= CURRENT_DATE - 30) AS avg_vol_30d
FROM prices GROUP BY ticker;

-- Dividend yield leaders
SELECT d.ticker, SUM(d.amount) AS annual_div, f.market_cap
FROM dividends d
JOIN fundamentals f ON d.ticker = f.ticker
WHERE d.date >= CURRENT_DATE - INTERVAL 1 YEAR
GROUP BY d.ticker, f.market_cap
ORDER BY annual_div DESC;
```

## Schema

| Table          | Description                                    |
|----------------|------------------------------------------------|
| `tickers`      | Ticker symbol, company name, exchange          |
| `prices`       | Daily OHLCV (full history)                     |
| `fundamentals` | P/E, market cap, EPS, revenue, sector          |
| `dividends`    | Dividend payment history                       |
| `splits`       | Stock split history                            |

## Configuration

Edit `config.py` to change the ticker list:

```python
TICKERS = ["AAPL", "MSFT", "NVDA", ...]
```

## Stack

- **Python 3.11+**
- **yfinance** — free Yahoo Finance data, no API key
- **DuckDB** — embedded SQL database, no server
- **pandas** — data wrangling
