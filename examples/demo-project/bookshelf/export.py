"""Выгрузка каталога в CSV потоком (демо-данные примера sdd-power)."""
import csv

HEADERS = ("title", "author", "year", "tags")


def export_csv(conn, path, iter_books):
    """Пишет построчно из курсора: память не зависит от размера каталога."""
    written = 0
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        writer = csv.writer(fh)
        writer.writerow(HEADERS)
        for row in iter_books(conn):
            writer.writerow([row["title"], row["author"], row["year"] or "", row["tags"]])
            written += 1
    return written
