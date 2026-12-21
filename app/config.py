"""All configuration comes from environment variables, so the code is identical in every environment."""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    database_url: str
    redis_url: str
    jwt_secret: str
    jwt_minutes: int
    model: str
    refund_auto_limit: float


def get_settings() -> Settings:
    return Settings(
        database_url=os.getenv("DATABASE_URL", "sqlite:///./data/copilot.sqlite"),
        redis_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        jwt_secret=os.getenv("JWT_SECRET", ""),
        jwt_minutes=int(os.getenv("JWT_MINUTES", "60")),
        model=os.getenv("MODEL", "gpt-4o-mini"),
        refund_auto_limit=float(os.getenv("REFUND_AUTO_LIMIT", "100")),
    )
