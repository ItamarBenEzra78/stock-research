# SQL examples

Every query below runs as-is inside `python query.py` (or any DuckDB client
pointed at `stocks.db`). They are grouped by the analytical question they
answer. Output columns are listed so you know what to expect; actual values
depend on when you last ran `fetch.py` / `update.py`.

> DuckDB specifics used here: window functions, `QUALIFY`, `corr()`,
> `date_trunc`, `LAG`, `arg_max`, and `INTERVAL` arithmetic — all standard in
> DuckDB ≥ 0.9.

> **Which price column?** `close` is Yahoo's split-adjusted close;
> `adj_close` is additionally adjusted for dividends. Queries #2, #3 and
> #6–#9 use `close`, so they measure **price returns (dividends excluded)**.
> Use `adj_close` for total returns — see #13 for the difference.

---

## 1. Latest close per ticker

```sql
SELECT p.ticker, t.name, p.date, p.close
FROM prices p
JOIN tickers t USING (ticker)
QUALIFY ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY date DESC) = 1
ORDER BY ticker;
```

Returns: `ticker · name · date · close` — one row per ticker.

## 2. Year-to-date return

```sql
WITH first_of_year AS (
    SELECT ticker, arg_min(close, date) AS open_close
    FROM prices
    WHERE date >= date_trunc('year', current_date)
    GROUP BY ticker
),
latest AS (
    SELECT ticker, arg_max(close, date) AS last_close
    FROM prices GROUP BY ticker
)
SELECT l.ticker,
       ROUND((l.last_close / f.open_close - 1) * 100, 2) AS ytd_return_pct
FROM latest l JOIN first_of_year f USING (ticker)
ORDER BY ytd_return_pct DESC;
```

Returns: `ticker · ytd_return_pct`, ranked.

## 3. 52-week high / low and distance from high

```sql
WITH last_52w AS (
    SELECT * FROM prices WHERE date >= current_date - INTERVAL 52 WEEK
)
SELECT ticker,
       MAX(high)                          AS high_52w,
       MIN(low)                           AS low_52w,
       arg_max(close, date)               AS last_close,
       ROUND((arg_max(close, date) / MAX(high) - 1) * 100, 1)
                                          AS pct_below_52w_high
FROM last_52w
GROUP BY ticker
ORDER BY pct_below_52w_high;
```

Returns: `ticker · high_52w · low_52w · last_close · pct_below_52w_high`.

## 4. Trailing-12-month dividend yield

```sql
WITH ttm_div AS (
    SELECT ticker, SUM(amount) AS div_ttm
    FROM dividends
    WHERE date >= current_date - INTERVAL 12 MONTH
    GROUP BY ticker
),
px AS (
    SELECT ticker, arg_max(close, date) AS last_close FROM prices GROUP BY ticker
)
SELECT p.ticker,
       d.div_ttm,
       p.last_close,
       ROUND(d.div_ttm / p.last_close * 100, 2) AS yield_pct
FROM px p JOIN ttm_div d USING (ticker)
ORDER BY yield_pct DESC;
```

Returns: `ticker · div_ttm · last_close · yield_pct`. Tickers with no
dividends in the window are excluded by the join.

## 5. Sector breakdown of market cap

```sql
SELECT sector,
       COUNT(*)                                 AS n_tickers,
       ROUND(SUM(market_cap) / 1e9, 1)          AS total_mcap_bn,
       ROUND(AVG(pe_ratio), 1)                  AS avg_pe
FROM fundamentals
WHERE sector IS NOT NULL
GROUP BY sector
ORDER BY total_mcap_bn DESC;
```

Returns: `sector · n_tickers · total_mcap_bn · avg_pe`.

## 6. 30-day rolling volatility (annualised)

```sql
WITH rets AS (
    SELECT ticker, date,
           LN(close / LAG(close) OVER (PARTITION BY ticker ORDER BY date)) AS logret
    FROM prices
)
SELECT ticker, date,
       ROUND(STDDEV(logret) OVER (
           PARTITION BY ticker ORDER BY date
           ROWS BETWEEN 29 PRECEDING AND CURRENT ROW
       ) * SQRT(252) * 100, 2) AS vol_30d_pct
FROM rets
QUALIFY ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY date DESC) = 1
ORDER BY vol_30d_pct DESC;
```

Returns: the *latest* 30-day annualised vol per ticker.

## 7. Best and worst single day per ticker

```sql
WITH rets AS (
    SELECT ticker, date,
           close / LAG(close) OVER (PARTITION BY ticker ORDER BY date) - 1 AS ret
    FROM prices
)
SELECT ticker,
       arg_max(date, ret) AS best_day,   ROUND(MAX(ret) * 100, 2) AS best_pct,
       arg_min(date, ret) AS worst_day,  ROUND(MIN(ret) * 100, 2) AS worst_pct
FROM rets
WHERE ret IS NOT NULL
GROUP BY ticker
ORDER BY ticker;
```

Returns: `ticker · best_day · best_pct · worst_day · worst_pct`.

## 8. Maximum drawdown (peak-to-trough)

```sql
WITH cummax AS (
    SELECT ticker, date, close,
           MAX(close) OVER (PARTITION BY ticker ORDER BY date) AS running_peak
    FROM prices
),
dd AS (
    SELECT ticker, date, close / running_peak - 1 AS drawdown
    FROM cummax
)
SELECT ticker,
       ROUND(MIN(drawdown) * 100, 1) AS max_drawdown_pct,
       arg_min(date, drawdown)       AS trough_date
FROM dd
GROUP BY ticker
ORDER BY max_drawdown_pct;
```

Returns: `ticker · max_drawdown_pct · trough_date`.

## 9. Daily-return correlation between two tickers

```sql
WITH rets AS (
    SELECT ticker, date,
           LN(close / LAG(close) OVER (PARTITION BY ticker ORDER BY date)) AS r
    FROM prices
    WHERE ticker IN ('AAPL', 'MSFT') AND date >= current_date - INTERVAL 1 YEAR
)
SELECT ROUND(corr(a.r, b.r), 3) AS corr_1y
FROM rets a
JOIN rets b ON a.date = b.date AND a.ticker = 'AAPL' AND b.ticker = 'MSFT';
```

Returns: a single correlation coefficient. Swap the ticker pair as needed.

## 10. Data-quality check — no discontinuity across split dates

```sql
SELECT s.ticker, s.date AS split_date, s.ratio,
       ROUND(p_before.close, 2)                 AS close_before,
       ROUND(p_after.close, 2)                  AS close_after,
       ROUND(p_before.close / p_after.close, 2) AS day_ratio,
       CASE WHEN ABS(p_before.close / p_after.close - 1) > 0.25
            THEN 'CHECK' ELSE 'ok' END          AS status
FROM splits s
JOIN prices p_before ON p_before.ticker = s.ticker
                    AND p_before.date = (SELECT MAX(date) FROM prices
                                         WHERE ticker = s.ticker AND date < s.date)
JOIN prices p_after  ON p_after.ticker = s.ticker AND p_after.date = s.date
ORDER BY s.ticker, s.date DESC;
```

Returns one row per split. Because `close` is already split-adjusted, the
close just before a split and the close on the split date should differ by a
normal day's move (`day_ratio` ≈ 1), **not** by the split ratio. A row marked
`CHECK` means a stale, unadjusted series slipped in — rerun `fetch.py` for
that ticker.

## 11. Data-quality check — missing trading days

```sql
WITH gaps AS (
    SELECT ticker, date,
           date - LAG(date) OVER (PARTITION BY ticker ORDER BY date) AS gap_days
    FROM prices
)
SELECT ticker, date AS after_gap, gap_days
FROM gaps
WHERE gap_days > 5           -- longer than a normal weekend + holiday
ORDER BY gap_days DESC
LIMIT 20;
```

Returns: suspicious gaps to investigate. Zero rows is the goal.

## 12. Price-to-earnings vs. sector median

```sql
WITH sector_median AS (
    SELECT sector, MEDIAN(pe_ratio) AS sector_pe
    FROM fundamentals WHERE pe_ratio IS NOT NULL
    GROUP BY sector
)
SELECT f.ticker, f.sector, f.pe_ratio, m.sector_pe,
       ROUND(f.pe_ratio / m.sector_pe, 2) AS pe_vs_sector
FROM fundamentals f JOIN sector_median m USING (sector)
WHERE f.pe_ratio IS NOT NULL
ORDER BY pe_vs_sector;
```

Returns: `ticker · sector · pe_ratio · sector_pe · pe_vs_sector` — < 1 means
cheaper than sector peers on this single metric.

## 13. Price return vs. total return (10 years)

```sql
WITH span AS (
    SELECT ticker,
           MIN(date)                AS from_date,
           MAX(date)                AS to_date,
           arg_min(close, date)     AS first_close,
           arg_max(close, date)     AS last_close,
           arg_min(adj_close, date) AS first_adj,
           arg_max(adj_close, date) AS last_adj
    FROM prices
    WHERE date >= current_date - INTERVAL 10 YEAR
    GROUP BY ticker
)
SELECT ticker, from_date, to_date,
       ROUND((last_close / first_close - 1) * 100, 1) AS price_return_pct,
       ROUND((last_adj / first_adj - 1) * 100, 1)     AS total_return_pct,
       ROUND((last_adj / first_adj - last_close / first_close) * 100, 1)
                                                      AS dividend_contribution_pct
FROM span
ORDER BY dividend_contribution_pct DESC;
```

Returns: `ticker · from_date · to_date · price_return_pct · total_return_pct ·
dividend_contribution_pct`. The gap between the two returns is what reinvested
dividends added — for a steady payer such as JNJ it is large (10 years to
2026-10-12: +123% price return vs. +193% total return), for a non-payer it is
zero.

---

## Shortcuts inside `query.py`

| Command | Effect |
|---|---|
| `.tables` | list tables |
| `.schema` | full column listing |
| `.count`  | row counts per table |
| `.quit`   | exit |
