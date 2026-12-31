from functools import lru_cache
from sqlalchemy import create_engine
from collections.abc import Iterator

from sqlalchemy.orm import Session, sessionmaker
from app.core.config import get_settings
@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    url = get_settings().database_url
    if not url:
        raise RuntimeError("Set TLAI_DATABASE_URL before using database functionality.")
    engine = create_engine(url, pool_pre_ping=True)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db_session() -> Iterator[Session]:
    session_factory = get_session_factory()
    with session_factory() as session:
        yield session
