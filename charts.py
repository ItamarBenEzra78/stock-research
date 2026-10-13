"""
Stock Research — render docs/charts/drawdown.png from the warehouse.

Drawdown from running peak (query #8 in EXAMPLES.md) for three tickers.

    python charts.py                     # NVDA AAPL MSFT from stocks.db
    python charts.py --db x.db JPM V JNJ
"""

import argparse
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import PercentFormatter  # noqa: E402

from config import DB_PATH  # noqa: E402

OUT = Path(__file__).resolve().parent / "docs" / "charts" / "drawdown.png"
COLORS = ["#2a78d6", "#eb6834", "#1baf7a"]  # fixed categorical order, 3 series max
SURFACE, INK, INK_2 = "#fcfcfb", "#0b0b0b", "#52514e"
SQL = """
    SELECT ticker, date,
           (close / MAX(close) OVER (PARTITION BY ticker ORDER BY date) - 1) * 100 AS dd_pct
    FROM prices WHERE ticker = ? ORDER BY date
"""


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Render the drawdown chart")
    p.add_argument("tickers", nargs="*", default=["NVDA", "AAPL", "MSFT"])
    p.add_argument("--db", type=Path, default=DB_PATH)
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args(argv)
    if len(args.tickers) > len(COLORS):
        p.error(f"at most {len(COLORS)} tickers")

    con = duckdb.connect(str(args.db), read_only=True)
    n = len(args.tickers)
    fig, axes = plt.subplots(n, 1, sharex=True, figsize=(10, 2.2 * n), dpi=150,
                             facecolor=SURFACE)
    for ax, ticker, color in zip(axes, args.tickers, COLORS):
        df = con.execute(SQL, [ticker]).df()
        ax.fill_between(df["date"], df["dd_pct"], 0, color=color, alpha=0.15, lw=0)
        ax.plot(df["date"], df["dd_pct"], color=color, lw=0.9)
        trough = df.loc[df["dd_pct"].idxmin()]
        ax.plot(trough.date, trough.dd_pct, "o", ms=4, color=color)
        ax.annotate(f"{trough.dd_pct:.1f}% on {trough.date:%Y-%m-%d}",
                    (trough.date, trough.dd_pct), xytext=(8, 2), textcoords="offset points",
                    fontsize=8, color=INK_2, va="bottom")
        ax.set_title(ticker, loc="left", fontsize=10, color=INK, pad=4)
        ax.set_facecolor(SURFACE)
        ax.set_ylim(-100, 5)
        ax.yaxis.set_major_formatter(PercentFormatter(decimals=0))
        ax.grid(axis="y", color="#e4e3df", lw=0.6)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors=INK_2, labelsize=8)
    fig.suptitle("Drawdown from running peak — close, dividends excluded",
                 x=0.01, ha="left", fontsize=11, color=INK)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(args.out, facecolor=SURFACE)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
