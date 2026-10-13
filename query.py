"""
Stock Research — Interactive SQL REPL.
Query your stock database with plain SQL, results printed as tables.
"""

import argparse
import sys
from pathlib import Path
from typing import List, Optional

import duckdb

from config import DB_PATH

WELCOME = """
Stock Research SQL Shell
Database: {db}
Type SQL queries, or use these shortcuts:
  .tables    — list all tables
  .schema    — show full schema
  .count     — row counts per table
  .quit      — exit
"""


class StatementBuffer:
    """Collects REPL lines until a statement is complete.

    A statement ends with ``;`` or with a blank line. Lines are joined with
    newlines rather than spaces so a trailing ``-- comment`` only hides its own
    line and not the rest of the statement.
    """

    def __init__(self) -> None:
        self.lines: List[str] = []

    @property
    def pending(self) -> bool:
        return bool(self.lines)

    def feed(self, line: str) -> Optional[str]:
        """Add a line; return the finished SQL text when the statement is complete."""
        stripped = line.strip()
        if stripped:
            self.lines.append(line)
        complete = stripped.endswith(";") or (not stripped and self.pending)
        if not complete:
            return None
        sql = "\n".join(self.lines).strip()
        self.lines = []
        return sql or None


def print_result(result, description):
    if not description:
        return
    cols = [d[0] for d in description]
    rows = result.fetchall()
    if not rows:
        print("(0 rows)")
        return

    widths = [len(c) for c in cols]
    str_rows = []
    for row in rows:
        str_row = []
        for i, val in enumerate(row):
            if val is None:
                s = "NULL"
            elif isinstance(val, float):
                s = f"{val:,.2f}"
            elif isinstance(val, int) and abs(val) > 9999:
                s = f"{val:,}"
            else:
                s = str(val)
            str_row.append(s)
            widths[i] = max(widths[i], len(s))
        str_rows.append(str_row)

    header = " | ".join(c.ljust(widths[i]) for i, c in enumerate(cols))
    sep = "-+-".join("-" * widths[i] for i in range(len(cols)))
    print(header)
    print(sep)
    for sr in str_rows:
        print(" | ".join(sr[i].ljust(widths[i]) for i in range(len(cols))))
    print(f"({len(rows)} rows)")


def handle_shortcut(con, cmd):
    if cmd == ".tables":
        con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='main' ORDER BY 1"
        )
        print_result(con, con.description)
    elif cmd == ".schema":
        con.execute("""
            SELECT table_name, column_name, data_type
            FROM information_schema.columns
            WHERE table_schema='main'
            ORDER BY table_name, ordinal_position
        """)
        print_result(con, con.description)
    elif cmd == ".count":
        tables = con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='main' ORDER BY 1"
        ).fetchall()
        for (t,) in tables:
            count = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            print(f"  {t}: {count:,} rows")
    elif cmd == ".quit":
        raise EOFError
    else:
        print(f"Unknown command: {cmd}")


def repl(con, db_path):
    print(WELCOME.format(db=db_path))
    buf = StatementBuffer()
    while True:
        try:
            line = input("...> " if buf.pending else "sql> ")
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            break

        stripped = line.strip()
        if not buf.pending and stripped.startswith("."):
            try:
                handle_shortcut(con, stripped)
            except EOFError:  # .quit
                print("Bye.")
                break
            continue

        sql = buf.feed(line)
        if sql is None:
            continue

        try:
            result = con.execute(sql)
            if result.description:
                print_result(result, result.description)
            else:
                print("OK")
        except Exception as e:  # noqa: BLE001 — keep the shell alive on bad SQL
            print(f"ERROR: {e}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Interactive SQL shell over stocks.db")
    parser.add_argument("--db", type=Path, default=DB_PATH, help="DuckDB file to open")
    args = parser.parse_args(argv)

    if not args.db.exists():
        sys.exit(
            f"Database not found: {args.db}\n"
            "Run `python fetch.py` first to build it."
        )

    con = duckdb.connect(str(args.db), read_only=True)
    try:
        repl(con, args.db)
    finally:
        con.close()


if __name__ == "__main__":
    main()
