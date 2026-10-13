"""
Stock Research — incremental update.
Re-fetches each ticker from MAX(date) - 7 days (so partial or revised bars are
overwritten), refreshes fundamentals, and falls back to a full reload when a
new split has back-adjusted the history. Tickers with no stored prices are
loaded in full.

    python update.py                # every ticker in config.TICKERS
    python update.py AAPL           # a subset
"""

import sys

from pipeline import build_parser, configure_logging, run


def main(argv=None) -> int:
    args = build_parser(__doc__.strip().splitlines()[0]).parse_args(argv)
    configure_logging(args.verbose)
    return run(args.tickers, args.db, incremental=True)


if __name__ == "__main__":
    sys.exit(main())
