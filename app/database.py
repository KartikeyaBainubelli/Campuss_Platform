import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

URL = os.getenv("DATABASE_URL", "sqlite:///./campus.db")
if URL.startswith("sqlite"):
    kw = {"connect_args": {"check_same_thread": False}}
    if URL in ("sqlite://", "sqlite:///:memory:"):
        kw["poolclass"] = StaticPool  # keep one in-memory DB for tests
else:
    kw = {}
engine = create_engine(URL, **kw)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
