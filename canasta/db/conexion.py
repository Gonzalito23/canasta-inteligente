"""Conexión a SQLite en modo WAL."""
import sqlite3
from pathlib import Path

from canasta.config import DB_PATH

SCHEMA = Path(__file__).with_name("schema.sql")


def conectar(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")  # seguro en WAL y mucho más rápido por commit
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init_db(path: Path = DB_PATH) -> None:
    con = conectar(path)
    try:
        con.executescript(SCHEMA.read_text(encoding="utf-8"))
    finally:
        con.close()
