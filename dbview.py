"""
Atlas GPS — Database Viewer
============================
Prints all tables, schemas, row counts, and data from mileage.db.

Usage:
    python dbview.py              # Show all tables with data
    python dbview.py --table devices   # Show specific table only
    python dbview.py --limit 5    # Limit rows per table
"""

import sqlite3
import sys
import os

DB_NAME = "mileage.db"

# Force UTF-8 output on Windows
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# ── Terminal colors ──
class C:
    HEADER  = "\033[95m"
    BLUE    = "\033[94m"
    CYAN    = "\033[96m"
    GREEN   = "\033[92m"
    YELLOW  = "\033[93m"
    RED     = "\033[91m"
    BOLD    = "\033[1m"
    DIM     = "\033[2m"
    RESET   = "\033[0m"


def get_tables(cursor):
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    return [row[0] for row in cursor.fetchall()]


def get_schema(cursor, table):
    cursor.execute(f"PRAGMA table_info({table})")
    return cursor.fetchall()  # (cid, name, type, notnull, default, pk)


def get_row_count(cursor, table):
    cursor.execute(f"SELECT COUNT(*) FROM {table}")
    return cursor.fetchone()[0]


def print_separator(width=80):
    print(f"{C.DIM}{'-' * width}{C.RESET}")


def print_table_data(cursor, table, limit=None):
    """Print table data in a formatted grid."""
    # Get column names
    schema = get_schema(cursor, table)
    col_names = [col[1] for col in schema]

    # Fetch data
    query = f"SELECT * FROM {table} ORDER BY rowid DESC"
    if limit:
        query += f" LIMIT {limit}"
    cursor.execute(query)
    rows = cursor.fetchall()

    if not rows:
        print(f"  {C.DIM}(empty table){C.RESET}")
        return

    # Calculate column widths
    col_widths = []
    for i, name in enumerate(col_names):
        max_data = max((len(str(row[i]) if row[i] is not None else "NULL") for row in rows), default=0)
        col_widths.append(min(max(len(name), max_data), 30))  # Cap at 30 chars

    # Print header row
    header = " | ".join(f"{C.BOLD}{name:<{w}}{C.RESET}" for name, w in zip(col_names, col_widths))
    print(f"  {header}")

    # Print header separator
    sep = "-+-".join("-" * w for w in col_widths)
    print(f"  {C.DIM}{sep}{C.RESET}")

    # Print data rows
    for row in rows:
        cells = []
        for i, (val, w) in enumerate(zip(row, col_widths)):
            s = str(val) if val is not None else f"{C.DIM}NULL{C.RESET}"
            if len(s) > w:
                s = s[:w - 1] + "…"
            cells.append(f"{s:<{w}}")
        print(f"  {' | '.join(cells)}")


def main():
    # Parse args
    table_filter = None
    limit = None

    args = sys.argv[1:]
    i = 0
    while i < len(args):
        if args[i] == "--table" and i + 1 < len(args):
            table_filter = args[i + 1]
            i += 2
        elif args[i] == "--limit" and i + 1 < len(args):
            limit = int(args[i + 1])
            i += 2
        else:
            i += 1

    # Check DB exists
    if not os.path.exists(DB_NAME):
        print(f"{C.RED}✗ Database '{DB_NAME}' not found.{C.RESET}")
        sys.exit(1)

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    tables = get_tables(cursor)

    # Header
    db_size = os.path.getsize(DB_NAME)
    size_str = f"{db_size / 1024:.1f} KB" if db_size < 1024 * 1024 else f"{db_size / (1024*1024):.1f} MB"

    print()
    print(f"  {C.BOLD}{C.CYAN}+==========================================+{C.RESET}")
    print(f"  {C.BOLD}{C.CYAN}|   Atlas GPS -- Database Viewer           |{C.RESET}")
    print(f"  {C.BOLD}{C.CYAN}+==========================================+{C.RESET}")
    print()
    print(f"  {C.BOLD}Database:{C.RESET}  {DB_NAME}")
    print(f"  {C.BOLD}Size:{C.RESET}      {size_str}")
    print(f"  {C.BOLD}Tables:{C.RESET}    {len(tables)}")
    print()

    # Summary
    print_separator()
    print(f"  {C.BOLD}{C.YELLOW}TABLE SUMMARY{C.RESET}")
    print_separator()
    for t in tables:
        count = get_row_count(cursor, t)
        schema = get_schema(cursor, t)
        cols = ", ".join(f"{col[1]} ({col[2]})" for col in schema)
        count_color = C.GREEN if count > 0 else C.DIM
        print(f"  {C.BOLD}{t:<20}{C.RESET} {count_color}{count:>6} rows{C.RESET}  |  {C.DIM}{cols}{C.RESET}")
    print()

    # Detailed table output
    target_tables = [table_filter] if table_filter else tables

    for table in target_tables:
        if table not in tables:
            print(f"{C.RED}✗ Table '{table}' not found.{C.RESET}")
            continue

        count = get_row_count(cursor, table)
        schema = get_schema(cursor, table)

        print_separator()
        print(f"  {C.BOLD}{C.GREEN}TABLE: {table}{C.RESET}  ({count} rows)")
        print_separator()

        # Schema
        print(f"  {C.BOLD}Schema:{C.RESET}")
        for col in schema:
            cid, name, dtype, notnull, default, pk = col
            flags = []
            if pk:
                flags.append(f"{C.YELLOW}PK{C.RESET}")
            if notnull:
                flags.append(f"{C.RED}NOT NULL{C.RESET}")
            if default is not None:
                flags.append(f"default={default}")
            flag_str = f"  [{', '.join(flags)}]" if flags else ""
            print(f"    {C.CYAN}{name:<20}{C.RESET} {dtype:<10}{flag_str}")
        print()

        # Data
        display_limit = limit or (50 if count > 50 else None)
        print(f"  {C.BOLD}Data:{C.RESET}" + (f" (showing latest {display_limit} of {count})" if display_limit and count > display_limit else ""))
        print()
        print_table_data(cursor, table, display_limit)
        print()

    conn.close()
    print(f"  {C.DIM}Done.{C.RESET}")
    print()


if __name__ == "__main__":
    main()
