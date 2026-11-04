"""Export and search checks (demo data for the sdd-power example)."""
import csv
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from bookshelf import db, export  # noqa: E402


def make_conn(tmp_path, n=3):
    conn = db.connect(tmp_path / "t.db")
    for i in range(n):
        db.add_book(conn, f"Book {i}", f"Author {i}", 2000 + i, "demo")
    return conn


def test_export_writes_header_and_rows(tmp_path):
    conn = make_conn(tmp_path)
    out = tmp_path / "out.csv"
    assert export.export_csv(conn, out, db.iter_books) == 3
    rows = list(csv.reader(out.open(encoding="utf-8")))
    assert rows[0] == list(export.HEADERS)
    assert len(rows) == 4


def test_find_is_case_insensitive(tmp_path):
    conn = make_conn(tmp_path)
    assert len(db.find_books(conn, "book")) == 3
    assert len(db.find_books(conn, "AUTHOR 1")) == 1
