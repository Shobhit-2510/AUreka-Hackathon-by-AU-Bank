from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import threading

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from .models import Base

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_SQLITE_PATH = BACKEND_DIR / "ingestion" / "data" / "aura.db"

_lock = threading.Lock()
_engines: dict[str, Engine] = {}
_factories: dict[str, sessionmaker[Session]] = {}
_initialized_urls: set[str] = set()


def _normalize_postgres_url(raw_url: str) -> str:
    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def resolve_database_url(state_dir: Path | None = None) -> str:
    """Resolve DATABASE_URL from env, or fall back to a local SQLite file."""
    env_url = (os.getenv("DATABASE_URL") or "").strip()
    if env_url:
        return _normalize_postgres_url(env_url)
    db_path = (state_dir / "aura.db") if state_dir is not None else DEFAULT_SQLITE_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{db_path.resolve().as_posix()}"


def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
    finally:
        cursor.close()


def get_engine(url: str | None = None, *, state_dir: Path | None = None) -> Engine:
    """Return a cached SQLAlchemy Engine for the resolved database URL."""
    resolved = _normalize_postgres_url(url) if url else resolve_database_url(state_dir)
    with _lock:
        engine = _engines.get(resolved)
        if engine is not None:
            return engine

        is_sqlite = resolved.startswith("sqlite:")
        kwargs: dict[str, object] = {"future": True}
        if is_sqlite:
            kwargs["connect_args"] = {"check_same_thread": False}
        else:
            kwargs["pool_pre_ping"] = True
            kwargs["pool_size"] = 5
            kwargs["max_overflow"] = 5

        engine = create_engine(resolved, **kwargs)
        if is_sqlite:
            event.listen(engine, "connect", _configure_sqlite_pragmas)

        _engines[resolved] = engine
        _factories[resolved] = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        return engine


def init_db(url: str | None = None, *, state_dir: Path | None = None) -> Engine:
    """Create tables if they do not exist yet (idempotent per URL)."""
    resolved = _normalize_postgres_url(url) if url else resolve_database_url(state_dir)
    engine = get_engine(resolved)
    with _lock:
        if resolved not in _initialized_urls:
            Base.metadata.create_all(bind=engine)
            _initialized_urls.add(resolved)
    return engine


def get_session_factory(
    url: str | None = None, *, state_dir: Path | None = None
) -> sessionmaker[Session]:
    """Ensure tables exist and return a sessionmaker bound to the target database."""
    resolved = _normalize_postgres_url(url) if url else resolve_database_url(state_dir)
    init_db(resolved)
    with _lock:
        return _factories[resolved]


@contextmanager
def session_scope(
    url: str | None = None, *, state_dir: Path | None = None
) -> Iterator[Session]:
    """Provide a transactional SQLAlchemy Session scope."""
    factory = get_session_factory(url, state_dir=state_dir)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reset_engine_cache() -> None:
    """Dispose cached engines (primarily for test isolation)."""
    with _lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()
        _factories.clear()
        _initialized_urls.clear()
