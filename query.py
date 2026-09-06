"""
Stock Research — Interactive SQL REPL.
Query your stock database with plain SQL, results printed as tables.
"""

import sys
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
        con.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='main' ORDER BY 1")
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
            "SELECT table_name FROM information_schema.tables WHERE table_schema='main' ORDER BY 1"
        ).fetchall()
        for (t,) in tables:
            count = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            print(f"  {t}: {count:,} rows")
    elif cmd == ".quit":
        raise EOFError
    else:
        print(f"Unknown command: {cmd}")


def main():
    con = duckdb.connect(DB_PATH, read_only=True)
    print(WELCOME.format(db=DB_PATH))

    buf = ""
    while True:
        try:
            prompt = "sql> " if not buf else "...> "
            line = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            break

        stripped = line.strip()

        if not buf and stripped.startswith("."):
            try:
                handle_shortcut(con, stripped)
            except EOFError:          # .quit
                print("Bye.")
                break
            continue

        buf += " " + line if buf else line

        if not stripped.endswith(";") and stripped:
            continue

        sql = buf.strip()
        buf = ""
        if not sql:
            continue

        try:
            result = con.execute(sql)
            if result.description:
                print_result(result, result.description)
            else:
                print("OK")
        except Exception as e:
            print(f"ERROR: {e}")

    con.close()


if __name__ == "__main__":
    main()
