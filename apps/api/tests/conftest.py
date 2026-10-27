import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("APP_ORIGIN", "http://localhost:3000")
os.environ.setdefault("SESSION_SECRET", "test-secret")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://i2mago@127.0.0.1:5433/i2magogeo")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/0")

from app.config import get_settings

get_settings.cache_clear()
