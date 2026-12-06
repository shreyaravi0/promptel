"""PostgreSQL connectivity (Psycopg 3).

``psycopg`` is imported lazily so that modules which only need the *types* in this
file can be imported (and unit-tested) on machines where the driver is not installed.

Key design points
-----------------
* Every optimisation run uses **one** connection inside a single
  ``REPEATABLE READ, READ ONLY`` transaction. All EXPLAIN / execution / comparison
  calls therefore see the **same snapshot** of the database.
* Individual statements run inside savepoints, so a statement timeout or an error
  in one candidate does not abort the surrounding snapshot transaction.
* The connection never commits. The transaction is rolled back on close.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Optional

from pydantic import BaseModel, Field, SecretStr

from backend.utils.logger import get_logger

log = get_logger("db")


class DBConfig(BaseModel):
    """Validated connection parameters. The password is a ``SecretStr`` (masked in repr)."""

    host: str = "localhost"
    port: int = Field(5432, ge=1, le=65535)
    dbname: str = "promptopt_sample"
    user: str = "promptopt_ro"
    password: SecretStr = SecretStr("")

    @classmethod
    def from_settings(cls, settings: Any) -> "DBConfig":
        return cls(
            host=settings.db_host,
            port=settings.db_port,
            dbname=settings.db_name,
            user=settings.db_user,
            password=SecretStr(settings.db_password or ""),
        )

    def conninfo(self) -> str:
        """libpq conninfo string. Contains the password: never log it."""
        return psycopg_conninfo(
            host=self.host,
            port=self.port,
            dbname=self.dbname,
            user=self.user,
            password=self.password.get_secret_value(),
        )

    def display(self) -> str:
        return f"{self.user}@{self.host}:{self.port}/{self.dbname}"


def psycopg_conninfo(**kwargs: Any) -> str:
    """Build a conninfo string with proper quoting (no psycopg import required)."""

    def q(v: Any) -> str:
        s = str(v).replace("\\", "\\\\").replace("'", "\\'")
        return f"'{s}'"

    return " ".join(f"{k}={q(v)}" for k, v in kwargs.items() if v not in (None, ""))


def _psycopg():
    try:
        import psycopg  # type: ignore

        return psycopg
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise RuntimeError(
            "The 'psycopg' package is not installed. Run: pip install -r requirements.txt"
        ) from exc


@dataclass
class ConnectionStatus:
    ok: bool
    message: str
    server_version: str = ""
    warnings: List[str] = field(default_factory=list)


def role_warnings(conn: Any) -> List[str]:
    """Return warnings if the connected role is more privileged than a read-only account should be."""
    warnings: List[str] = []
    try:
        row = conn.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
        if row and row[0]:
            warnings.append("Connected role is a SUPERUSER. Use the least-privilege 'promptopt_ro' account.")
        elif row and (row[1] or row[2]):
            warnings.append("Connected role can create databases/roles; a read-only account is recommended.")
        can_create = conn.execute(
            "SELECT has_schema_privilege(current_user, 'public', 'CREATE')"
        ).fetchone()
        if can_create and can_create[0]:
            warnings.append("Role has CREATE privilege on schema public; a read-only account is recommended.")
    except Exception as exc:  # pragma: no cover - informational only
        log.debug("role check failed: %s", exc)
    return warnings


def test_connection(cfg: DBConfig, timeout_s: int = 5) -> ConnectionStatus:
    """Try to connect and run ``SELECT version()``. Never raises."""
    try:
        psycopg = _psycopg()
        with psycopg.connect(cfg.conninfo(), connect_timeout=timeout_s) as conn:
            version = conn.execute("SHOW server_version").fetchone()[0]
            warns = role_warnings(conn)
        return ConnectionStatus(True, f"Connected to {cfg.display()}", str(version), warns)
    except Exception as exc:
        # Do not include conninfo (it holds the password); the driver message is safe.
        return ConnectionStatus(False, f"Connection failed: {type(exc).__name__}: {str(exc).strip()[:300]}")


class ReadOnlySession:
    """Context manager holding one snapshot-consistent, read-only transaction.

    Usage::

        with ReadOnlySession(cfg, statement_timeout_ms=30000) as s:
            rows = fetch_rows(s.conn, "SELECT ...")
    """

    def __init__(self, cfg: DBConfig, statement_timeout_ms: int = 30000, idle_timeout_min: int = 30):
        self.cfg = cfg
        self.statement_timeout_ms = int(statement_timeout_ms)
        self.idle_timeout_min = idle_timeout_min
        self.conn: Any = None
        self.warnings: List[str] = []

    def __enter__(self) -> "ReadOnlySession":
        psycopg = _psycopg()
        self.conn = psycopg.connect(self.cfg.conninfo(), connect_timeout=8, autocommit=False)
        try:
            # Must be the first statement of the transaction.
            self.conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            self.conn.execute(f"SET statement_timeout = {int(self.statement_timeout_ms)}")
            self.conn.execute("SET lock_timeout = '5s'")
            self.conn.execute(f"SET idle_in_transaction_session_timeout = '{int(self.idle_timeout_min)}min'")
            self.conn.execute("SELECT 1").fetchone()  # takes the snapshot
            self.warnings = role_warnings(self.conn)
        except Exception:
            self.close()
            raise
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        if self.conn is not None:
            try:
                self.conn.rollback()
            except Exception:
                pass
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None
