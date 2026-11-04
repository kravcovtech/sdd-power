"""Streaming CSV export of the catalog (demo data for the sdd-power example)."""
import csv

HEADERS = ("title", "author", "year", "tags")


def export_csv(conn, path, iter_books):
    """Writes row by row from the cursor: memory does not depend on catalog size."""
    written = 0
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        writer = csv.writer(fh)
        writer.writerow(HEADERS)
        for row in iter_books(conn):
            writer.writerow([row["title"], row["author"], row["year"] or "", row["tags"]])
            written += 1
    return written
