"""Offline tests for the loader, the REPL buffer and every query in EXAMPLES.md.

`yfinance.Ticker` is replaced by `FakeTicker`, which serves hand-built frames
in the exact shape yfinance returns (tz-aware DatetimeIndex, `Adj Close`,
`Dividends` and `Stock Splits` columns). No network access is needed.
"""

import re
from datetime import date, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

import pipeline
from query import StatementBuffer

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "EXAMPLES.md"


# --------------------------------------------------------------------------- fakes
def make_hist(closes, start="2024-01-02", dividends=None, splits=None):
    """Build a yfinance-shaped history frame.

    `dividends` / `splits` map a row position to the amount / ratio."""
    closes = np.asarray(closes, dtype=float)
    idx = pd.bdate_range(start, periods=len(closes), tz="America/New_York", name="Date")
    df = pd.DataFrame(
        {
            "Open": closes,
            "High": closes * 1.01,
            "Low": closes * 0.99,
            "Close": closes,
            "Adj Close": closes,
            "Volume": np.full(len(closes), 1_000, dtype="int64"),
            "Dividends": 0.0,
            "Stock Splits": 0.0,
        },
        index=idx,
    )
    for pos, amount in (dividends or {}).items():
        df.iloc[pos, df.columns.get_loc("Dividends")] = amount
    for pos, ratio in (splits or {}).items():
        df.iloc[pos, df.columns.get_loc("Stock Splits")] = ratio
    return df


def make_info(name="Acme Corp", sector="Technology", pe=25.0, market_cap=1_000_000_000):
    return {
        "shortName": name,
        "exchange": "NMS",
        "marketCap": market_cap,
        "trailingPE": pe,
        "trailingEps": 4.0,
        "totalRevenue": 500_000_000,
        "sector": sector,
        "industry": "Software",
        "country": "United States",
        "currency": "USD",
    }


class FakeTicker:
    """Offline stand-in for `yfinance.Ticker`.

    `universe` maps a symbol to {"info": dict, "hist": DataFrame}. `history()`
    honours `start=` like the real client, and `supports_actions=False`
    simulates a response without Dividends / Stock Splits columns."""

    universe = {}
    supports_actions = True
    calls = []

    def __init__(self, symbol):
        self.symbol = symbol

    def _entry(self):
        return self.universe[self.symbol]

    @property
    def info(self):
        return self._entry()["info"]

    def history(self, period=None, start=None, auto_adjust=False, actions=True):
        FakeTicker.calls.append((self.symbol, period, start))
        hist = self._entry()["hist"]
        if hist.empty:
            return hist.copy()
        if start is not None:
            hist = hist[hist.index >= pd.Timestamp(start, tz=hist.index.tz)]
        if not (actions and self.supports_actions):
            hist = hist.drop(columns=["Dividends", "Stock Splits"])
        return hist.copy()

    @property
    def dividends(self):
        s = self._entry()["hist"]["Dividends"]
        return s[s > 0]

    @property
    def splits(self):
        s = self._entry()["hist"]["Stock Splits"]
        return s[s > 0]


# --------------------------------------------------------------------------- fixtures
@pytest.fixture
def fake(monkeypatch):
    FakeTicker.universe = {}
    FakeTicker.supports_actions = True
    FakeTicker.calls = []
    monkeypatch.setattr(pipeline.yf, "Ticker", FakeTicker)
    return FakeTicker


@pytest.fixture
def con():
    c = duckdb.connect(":memory:")
    pipeline.create_tables(c)
    yield c
    c.close()


def count(con, table, ticker=None):
    sql = f"SELECT COUNT(*) FROM {table}"
    if ticker:
        return con.execute(sql + " WHERE ticker = ?", [ticker]).fetchone()[0]
    return con.execute(sql).fetchone()[0]


def closes(con, ticker):
    return [r[0] for r in con.execute(
        "SELECT close FROM prices WHERE ticker = ? ORDER BY date", [ticker]).fetchall()]


# --------------------------------------------------------------------------- schema
def test_schema_has_five_tables_with_primary_keys(con):
    tables = {r[0] for r in con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
    ).fetchall()}
    assert tables == {"tickers", "prices", "fundamentals", "dividends", "splits"}

    pks = {r[0]: r[1] for r in con.execute(
        "SELECT table_name, constraint_column_names FROM duckdb_constraints() "
        "WHERE constraint_type = 'PRIMARY KEY'"
    ).fetchall()}
    assert pks["prices"] == ["ticker", "date"]
    assert pks["dividends"] == ["ticker", "date"]
    assert pks["splits"] == ["ticker", "date"]
    assert pks["tickers"] == ["ticker"]
    assert pks["fundamentals"] == ["ticker"]


# --------------------------------------------------------------------------- full load
def test_fetch_twice_is_idempotent(con, fake):
    fake.universe["AAA"] = {
        "info": make_info(),
        "hist": make_hist(range(100, 110), dividends={3: 0.5}, splits={6: 2.0}),
    }
    first = pipeline.load_ticker(con, "AAA")
    second = pipeline.load_ticker(con, "AAA")

    assert first["full"] and second["full"]
    assert count(con, "prices") == 10
    assert count(con, "dividends") == 1
    assert count(con, "splits") == 1
    assert count(con, "tickers") == 1
    assert count(con, "fundamentals") == 1
    assert con.execute("SELECT name, exchange FROM tickers").fetchone() == ("Acme Corp", "NMS")


def test_full_load_uses_a_single_history_call(con, fake):
    fake.universe["AAA"] = {"info": make_info(), "hist": make_hist(range(100, 105))}
    pipeline.load_ticker(con, "AAA")
    assert fake.calls == [("AAA", "max", None)]


def test_nan_values_are_stored_as_null_not_nan(con, fake):
    hist = make_hist([10, 11, 12])
    hist.iloc[1, hist.columns.get_loc("Close")] = np.nan
    hist["Volume"] = hist["Volume"].astype(float)
    hist.iloc[1, hist.columns.get_loc("Volume")] = np.nan
    fake.universe["AAA"] = {"info": make_info(), "hist": hist}
    pipeline.load_ticker(con, "AAA")

    row = con.execute(
        "SELECT close IS NULL, volume IS NULL FROM prices ORDER BY date LIMIT 1 OFFSET 1"
    ).fetchone()
    assert row == (True, True)
    assert con.execute("SELECT COUNT(*) FROM prices WHERE isnan(close)").fetchone()[0] == 0


def test_updated_at_is_naive_utc(con, fake):
    fake.universe["AAA"] = {"info": make_info(), "hist": make_hist([1, 2, 3])}
    pipeline.load_ticker(con, "AAA")
    stored = con.execute("SELECT updated_at FROM fundamentals").fetchone()[0]
    assert stored.tzinfo is None
    assert abs((pipeline.utcnow_naive() - stored).total_seconds()) < 60


def test_falls_back_to_dividend_and_split_endpoints(con, fake):
    fake.supports_actions = False
    fake.universe["AAA"] = {
        "info": make_info(),
        "hist": make_hist(range(100, 110), dividends={2: 0.25, 7: 0.25}, splits={5: 4.0}),
    }
    pipeline.load_ticker(con, "AAA")
    assert count(con, "dividends") == 2
    assert con.execute("SELECT ratio FROM splits").fetchone() == (4.0,)


def test_skips_ticker_with_no_history_and_no_info(con, fake):
    fake.universe["ZZZ"] = {"info": {}, "hist": pd.DataFrame()}
    summary = pipeline.load_ticker(con, "ZZZ")
    assert summary["skipped"] is True
    for table in ("tickers", "prices", "fundamentals", "dividends", "splits"):
        assert count(con, table) == 0


# --------------------------------------------------------------------------- incremental
def test_update_with_no_new_rows_is_a_noop(con, fake):
    fake.universe["AAA"] = {"info": make_info(), "hist": make_hist(range(100, 120))}
    pipeline.load_ticker(con, "AAA")
    before = con.execute("SELECT * FROM prices ORDER BY date").fetchall()

    since = pipeline.incremental_since(con, "AAA")
    summary = pipeline.load_ticker(con, "AAA", since=since)

    assert since == date(2024, 1, 29) - timedelta(days=pipeline.REFETCH_OVERLAP_DAYS)
    assert summary["full"] is False
    assert con.execute("SELECT * FROM prices ORDER BY date").fetchall() == before


def test_update_appends_exactly_n_new_rows(con, fake):
    fake.universe["AAA"] = {"info": make_info(), "hist": make_hist(range(100, 120))}
    pipeline.load_ticker(con, "AAA")
    assert count(con, "prices") == 20

    n = 5
    fake.universe["AAA"]["hist"] = make_hist(range(100, 120 + n))
    summary = pipeline.load_ticker(con, "AAA", since=pipeline.incremental_since(con, "AAA"))

    assert summary["full"] is False
    assert count(con, "prices") == 20 + n
    assert closes(con, "AAA")[-n:] == [120, 121, 122, 123, 124]


def test_update_overwrites_revised_bars_inside_the_overlap_window(con, fake):
    fake.universe["AAA"] = {"info": make_info(), "hist": make_hist(range(100, 120))}
    pipeline.load_ticker(con, "AAA")

    revised = make_hist(range(100, 120))
    revised.iloc[-1, revised.columns.get_loc("Close")] = 999.0  # yesterday's partial bar
    fake.universe["AAA"]["hist"] = revised
    pipeline.load_ticker(con, "AAA", since=pipeline.incremental_since(con, "AAA"))

    assert closes(con, "AAA")[-1] == 999.0
    assert count(con, "prices") == 20


def test_update_after_new_split_reloads_the_full_history(con, fake):
    fake.universe["AAA"] = {"info": make_info(), "hist": make_hist(range(100, 120))}
    pipeline.load_ticker(con, "AAA")
    assert closes(con, "AAA")[0] == 100.0
    assert count(con, "splits") == 0

    # Yahoo back-adjusts the whole series once a 2:1 split happens on day 21.
    adjusted = [c / 2 for c in range(100, 120)] + [60.0, 61.0]
    fake.universe["AAA"]["hist"] = make_hist(adjusted, splits={20: 2.0})
    fake.calls.clear()
    summary = pipeline.load_ticker(con, "AAA", since=pipeline.incremental_since(con, "AAA"))

    assert summary["full"] is True
    assert ("AAA", "max", None) in fake.calls
    assert closes(con, "AAA")[0] == 50.0
    assert count(con, "prices") == 22
    assert con.execute("SELECT date, ratio FROM splits").fetchone() == (date(2024, 1, 30), 2.0)


def test_update_keeps_existing_events_when_window_has_none(con, fake):
    fake.universe["AAA"] = {
        "info": make_info(),
        "hist": make_hist(range(100, 120), dividends={1: 0.5}, splits={2: 3.0}),
    }
    pipeline.load_ticker(con, "AAA")
    pipeline.load_ticker(con, "AAA", since=pipeline.incremental_since(con, "AAA"))
    assert count(con, "dividends") == 1
    assert count(con, "splits") == 1


def test_update_with_no_stored_prices_is_a_full_load(con, fake):
    fake.universe["AAA"] = {"info": make_info(), "hist": make_hist(range(100, 105))}
    assert pipeline.incremental_since(con, "AAA") is None
    assert pipeline.load_ticker(con, "AAA", since=None)["full"] is True


# --------------------------------------------------------------------------- run()
class ExplodingTicker(FakeTicker):
    def history(self, *a, **kw):
        if self.symbol == "BOOM":
            raise RuntimeError("simulated network failure")
        return super().history(*a, **kw)


def test_run_isolates_failures_and_returns_nonzero(tmp_path, fake, monkeypatch):
    monkeypatch.setattr(pipeline.yf, "Ticker", ExplodingTicker)
    fake.universe["AAA"] = {"info": make_info(), "hist": make_hist(range(100, 105))}
    fake.universe["BOOM"] = {"info": make_info(), "hist": make_hist([1, 2])}
    db = tmp_path / "t.db"

    assert pipeline.run(["AAA", "BOOM"], db, incremental=False) == 1
    with duckdb.connect(str(db), read_only=True) as c:
        assert count(c, "prices", "AAA") == 5
        assert count(c, "prices", "BOOM") == 0


def test_run_returns_zero_when_everything_loads(tmp_path, fake):
    fake.universe["AAA"] = {"info": make_info(), "hist": make_hist(range(100, 105))}
    db = tmp_path / "t.db"
    assert pipeline.run(["AAA"], db, incremental=False) == 0
    assert pipeline.run(["AAA"], db, incremental=True) == 0


# --------------------------------------------------------------------------- REPL
def test_repl_buffer_preserves_a_trailing_comment_line():
    """Regression: joining with spaces let `-- c` swallow ORDER BY / LIMIT."""
    buf = StatementBuffer()
    assert buf.feed("SELECT 1 AS a UNION ALL SELECT 2 -- pick the larger") is None
    assert buf.pending
    sql = buf.feed("ORDER BY a DESC LIMIT 1;")
    assert "\n" in sql
    assert duckdb.connect().execute(sql).fetchall() == [(2,)]
    assert not buf.pending


def test_repl_buffer_blank_line_runs_pending_statement():
    buf = StatementBuffer()
    assert buf.feed("SELECT 7") is None
    assert buf.feed("") == "SELECT 7"
    assert buf.feed("") is None


# --------------------------------------------------------------------------- EXAMPLES.md
def example_queries():
    text = EXAMPLES.read_text(encoding="utf-8")
    pattern = re.compile(r"^## (\d+)\. (.+?)\n.*?```sql\n(.*?)```", re.S | re.M)
    return [(int(n), title.strip(), sql.strip()) for n, title, sql in pattern.findall(text)]


def example_sql(number):
    return next(sql for n, _, sql in example_queries() if n == number)


def test_examples_file_has_thirteen_numbered_queries():
    assert [n for n, _, _ in example_queries()] == list(range(1, 14))


def test_max_drawdown_example_on_known_series(con):
    rows = [("X", date(2024, 1, 1) + timedelta(days=i), c) for i, c in
            enumerate([100, 120, 60, 90])]
    con.executemany("INSERT INTO prices (ticker, date, close) VALUES (?, ?, ?)", rows)
    result = con.execute(example_sql(8)).fetchall()
    assert result == [("X", -50.0, date(2024, 1, 3))]


@pytest.fixture(scope="module")
def example_db():
    """A small warehouse built through the real loader: two years of daily
    bars ending today, a dividend payer and a split, three sectors."""
    universe = {
        "AAPL": {"info": make_info("Apple", "Technology", 30.0, 3_000e9),
                 "hist": None},
        "MSFT": {"info": make_info("Microsoft", "Technology", 35.0, 2_800e9),
                 "hist": None},
        "JNJ": {"info": make_info("Johnson & Johnson", "Healthcare", 15.0, 400e9),
                "hist": None},
    }
    n = 520
    start = (date.today() - timedelta(days=int(n * 7 / 5) + 10)).isoformat()
    rng = np.random.default_rng(0)
    for sym in universe:
        path = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.015, n)))
        dividends = {k: 1.0 for k in range(10, n, 63)} if sym == "JNJ" else None
        splits = {400: 4.0} if sym == "AAPL" else None
        universe[sym]["hist"] = make_hist(path, start=start, dividends=dividends, splits=splits)

    FakeTicker.universe = universe
    original = pipeline.yf.Ticker
    pipeline.yf.Ticker = FakeTicker
    try:
        c = duckdb.connect(":memory:")
        pipeline.create_tables(c)
        for sym in universe:
            pipeline.load_ticker(c, sym)
    finally:
        pipeline.yf.Ticker = original
    yield c
    c.close()


@pytest.mark.parametrize("number,title,sql", example_queries(),
                         ids=[f"{n:02d}-{t[:40]}" for n, t, _ in example_queries()])
def test_every_example_query_runs(example_db, number, title, sql):
    result = example_db.execute(sql)
    rows = result.fetchall()
    assert result.description, f"query #{number} returned no columns"
    assert isinstance(rows, list)
