from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event
from sqlalchemy.engine import Engine

db = SQLAlchemy()
login_manager = LoginManager()
limiter = Limiter(key_func=get_remote_address)


def _configure_sqlite_connection(dbapi_connection, _connection_record):
    """Enable WAL mode, NORMAL sync, and busy_timeout on file-backed SQLite DBs."""
    if type(dbapi_connection).__module__ != 'sqlite3':
        return
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute('PRAGMA database_list')
        # Row format: (seq, name, file); file is '' for in-memory SQLite DBs.
        is_file_backed = any(row[1] == 'main' and bool(row[2]) for row in cursor.fetchall())
        if is_file_backed:
            cursor.execute('PRAGMA journal_mode=WAL')
            cursor.execute('PRAGMA synchronous=NORMAL')
            cursor.execute('PRAGMA busy_timeout=5000')
    finally:
        cursor.close()


if not event.contains(Engine, 'connect', _configure_sqlite_connection):
    event.listen(Engine, 'connect', _configure_sqlite_connection)
