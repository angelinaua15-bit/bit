import os

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://unused@localhost/unused")
os.environ.setdefault("MASTER_KEY", "ab" * 32)
os.environ.setdefault("SETUP_TOKEN", "unit-test-setup-token")
