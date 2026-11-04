"""Command-line interface of the catalog (demo data for the sdd-power example)."""
import sys

from . import db, export


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: bookshelf add|list|find|export ...", file=sys.stderr)
        return 2
    cmd, args = argv[0], argv[1:]
    conn = db.connect()

    if cmd == "add":
        if len(args) < 2:
            print("add: title and author are required", file=sys.stderr)
            return 2
        db.add_book(conn, args[0], args[1], args[2] if len(args) > 2 else None)
        return 0
    if cmd == "list":
        for row in db.list_books(conn):
            print(f"{row['title']} — {row['author']} ({row['year'] or '—'})")
        return 0
    if cmd == "find":
        query = args[0].strip() if args else ""
        if not query:
            print("find: empty query - give a substring of the title or the author", file=sys.stderr)
            return 2
        for row in db.find_books(conn, query):
            print(f"{row['title']} — {row['author']} ({row['year'] or '—'})")
        return 0
    if cmd == "export":
        if not args:
            print("export: a file path is required", file=sys.stderr)
            return 2
        print(export.export_csv(conn, args[0], db.iter_books))
        return 0

    print(f"unknown command: {cmd}", file=sys.stderr)
    return 2
