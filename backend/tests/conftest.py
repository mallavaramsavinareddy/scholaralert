import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Ensure backend root is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.fernet import Fernet

# Use isolated in-memory SQLite ONLY for unit/integration pytest runs (PostgreSQL is primary app DB)
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["BREVO_API_KEY"] = ""
os.environ["SMTP_HOST"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["SECRET_KEY"] = "test-secret-key-for-pytest-only-64-bytes-long-0123456789abcdef"
os.environ["FIELD_ENCRYPTION_KEY"] = Fernet.generate_key().decode("utf-8")

from app.core.config import get_settings
get_settings.cache_clear()

from app.core.rate_limit import otp_limiter
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.services.seed import seed_initial_sources

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
    future=True,
)
TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db():
    otp_limiter.reset_all()
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    seed_initial_sources(session)
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        otp_limiter.reset_all()


@pytest.fixture()
def client(db):
    app = create_app()

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
