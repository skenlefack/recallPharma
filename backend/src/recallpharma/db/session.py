from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from recallpharma.config import get_settings


@lru_cache
def get_engine() -> Engine:
    from recallpharma.observability import instrument_engine

    engine = create_engine(get_settings().database_url, pool_pre_ping=True)
    instrument_engine(engine)  # chaque requête SQL devient une étape de la trace de la requête HTTP
    return engine


def session_factory() -> sessionmaker[Session]:
    return sessionmaker(get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    with session_factory()() as session:
        yield session
