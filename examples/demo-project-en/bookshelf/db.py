"""Schema and access to the SQLite catalog (demo data for the sdd-power example)."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    title    TEXT NOT NULL,
    author   TEXT NOT NULL,
    year     INTEGER,
    tags     TEXT DEFAULT '',
    added_at TEXT NOT NULL
)
"""


def connect(path="bookshelf.db"):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    return conn


def add_book(conn, title, author, year=None, tags=""):
    conn.execute(
        "INSERT INTO books (title, author, year, tags, added_at)"
        " VALUES (?, ?, ?, ?, datetime('now'))",
        (title, author, year, tags),
    )
    conn.commit()


def list_books(conn):
    return conn.execute("SELECT * FROM books ORDER BY added_at DESC").fetchall()


def find_books(conn, query):
    like = f"%{query}%"
    return conn.execute(
        "SELECT * FROM books WHERE title LIKE ? COLLATE NOCASE"
        " OR author LIKE ? COLLATE NOCASE ORDER BY added_at DESC",
        (like, like),
    ).fetchall()


def iter_books(conn):
    """A cursor rather than fetchall: the export never holds the whole catalog in memory."""
    cur = conn.execute("SELECT title, author, year, tags FROM books ORDER BY added_at DESC")
    while True:
        rows = cur.fetchmany(500)
        if not rows:
            return
        yield from rows
