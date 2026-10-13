"""
Stock Research — full load.
Downloads the complete OHLCV history, fundamentals, dividends and splits for
each ticker and (re)loads them into the DuckDB file. Safe to rerun.

    python fetch.py                 # every ticker in config.TICKERS
    python fetch.py AAPL MSFT       # a subset
    python fetch.py --db other.db   # another database file
"""

import sys

from pipeline import build_parser, configure_logging, run


def main(argv=None) -> int:
    args = build_parser(__doc__.strip().splitlines()[0]).parse_args(argv)
    configure_logging(args.verbose)
    return run(args.tickers, args.db, incremental=False)


if __name__ == "__main__":
    sys.exit(main())
