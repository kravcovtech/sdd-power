# Bookshelf — requirements (demo data)

Version 1.2 · a teaching document for the sdd-power example

## 1. Purpose

A local catalog of a home library: it stores books, searches them and exports selections.
One user, one machine, no network and no accounts.

## 2. Storage

- A SQLite file `bookshelf.db` in the working directory.
- Table `books`: `id`, `title`, `author`, `year`, `tags` (comma-separated), `added_at`.
- No migrations needed: the schema is created on first run if the file is absent.

## 3. Commands

| Command | Behaviour |
|---|---|
| `add` | adds a book; `title` and `author` are required, `year` is optional |
| `list` | prints all books, sorted by `added_at` descending |
| `find <query>` | substring search in title and author, case-insensitive |
| `export <file>` | exports the catalog to CSV: `title,author,year,tags` |

## 4. Export

- Comma separator, UTF-8 encoding, `\n` line endings.
- The first line holds the column headers.
- A catalog of 50,000 books must export without memory growing with the size of the export.

## 5. Search

- The search covers the `title` and `author` fields.
- An empty query is an error with exit code 2 and a hint.
- Results are printed in the same format as `list`.

## 6. Limitations

- Command-line interface only.
- Concurrent access is not supported.
