# Opens the app's database, which can be one of two kinds:
#   - SQLite: a file on your computer. Nothing to install or start. Used on the laptop and in Docker.
#   - Postgres: a database server on the internet (Neon). Used on Vercel, which throws away
#     files between visits, so a SQLite file there would lose everyone's meals.
# The queries in db/database.py are written once and run on both. PostgresConnection hides the
# few differences, so the rest of the app never needs to know which database it is talking to.

import sqlite3
from pathlib import Path
from typing import Any, Iterable, Sequence, Union

import psycopg
from psycopg.rows import dict_row

# Seconds to wait for Postgres. Neon's free plan sleeps when unused and takes a moment to wake up.
CONNECT_TIMEOUT_SECONDS = 10


class DatabaseUnavailableError(Exception):
    """Raised when Postgres can't be reached. Never contains the address, which has a password in it."""


class PostgresConnection:
    """A Postgres connection that is used exactly like a sqlite3 one.

    It covers the parts of sqlite3 we use: `execute`, `executemany`, `close`, and
    `with conn:` meaning "save all of this together, or none of it".

    Example:
        conn = PostgresConnection("postgresql://user:password@host/macros")
        conn.execute("SELECT name FROM items WHERE recipe_id = ?", ("111*1",)).fetchone()["name"]
    """

    def __init__(self, url: str) -> None:
        """Connect to the server.

        Args:
            url: Address starting with postgres:// or postgresql://.

        Raises:
            DatabaseUnavailableError: if the server can't be reached.
        """
        try:
            self._conn = psycopg.connect(
                url,
                row_factory=dict_row,  # row["calories"], like sqlite3.Row
                # Save each statement right away unless we're inside `with conn:`. Otherwise a plain
                # SELECT would open a transaction, and a later `with conn:` would never be saved.
                autocommit=True,
                # Neon shares its connections between visitors, so a query "prepared" on one
                # connection may be missing on the next. None turns preparing off.
                prepare_threshold=None,
                connect_timeout=CONNECT_TIMEOUT_SECONDS,
            )
        except psycopg.OperationalError as error:
            # `from None` and only the error's type: its text can include the server's address.
            raise DatabaseUnavailableError(f"Can't reach the database ({type(error).__name__}).") from None
        self._transactions: list[Any] = []

    def execute(self, sql: str, params: Sequence[Any] = ()) -> psycopg.Cursor:
        """Run one statement written with SQLite's `?` placeholders."""
        if not params:
            return self._conn.execute(sql)  # nothing to fill in, and this form allows several statements
        return self._conn.execute(to_postgres_placeholders(sql), params)

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        """Run one statement once per row. psycopg sends them in batches, so 500 dishes stay fast."""
        with self._conn.cursor() as cursor:
            cursor.executemany(to_postgres_placeholders(sql), rows)

    def __enter__(self) -> "PostgresConnection":
        """Start a transaction (psycopg's own `with conn:` would also close the connection)."""
        transaction = self._conn.transaction()
        transaction.__enter__()
        self._transactions.append(transaction)
        return self

    def __exit__(self, *error_info: Any) -> None:
        """Save the transaction, or undo all of it if the block raised an error."""
        self._transactions.pop().__exit__(*error_info)

    def close(self) -> None:
        """Hang up. Calling it twice is fine."""
        self._conn.close()


# What database functions accept: either kind.
Connection = Union[sqlite3.Connection, PostgresConnection]


def to_postgres_placeholders(sql: str) -> str:
    """Rewrite SQLite's `?` placeholders as the `%s` that psycopg expects.

    Our SQL never has a literal `?`, so replacing every one is safe. Values never go through
    here: they're sent separately, which is what prevents SQL injection.

    Example:
        to_postgres_placeholders("SELECT 1 WHERE x LIKE ? || '%'")  # -> "SELECT 1 WHERE x LIKE %s || '%%'"
    """
    # A plain % (as in LIKE '%') has to be doubled, since psycopg gives % a special meaning.
    return sql.replace("%", "%%").replace("?", "%s")


def is_postgres_url(database: str) -> bool:
    """Tell a Postgres address from a SQLite file path.

    Example:
        is_postgres_url("postgresql://host/macros")  # -> True
        is_postgres_url("data/macros.db")            # -> False
    """
    return database.startswith(("postgres://", "postgresql://"))


def open_connection(database: str, check_same_thread: bool = True) -> Connection:
    """Open either kind of database, without creating tables (db.database.connect does that).

    Args:
        database: A Postgres address, a SQLite file path, or ":memory:" (tests).
        check_same_thread: SQLite only, see db.database.connect.

    Returns:
        An open connection whose rows can be read by column name.

    Example:
        open_connection("data/macros.db")
    """
    if is_postgres_url(database):
        return PostgresConnection(database)
    if database != ":memory:":
        Path(database).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(database, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row  # lets us write row["calories"] instead of row[2]
    return conn
