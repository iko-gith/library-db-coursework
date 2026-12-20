import os
from pathlib import Path
from dotenv import load_dotenv, dotenv_values

BASE_DIR = Path(__file__).resolve().parent.parent
env_path = BASE_DIR / '.env'

class Config:
    def __init__(self):
        if env_path.exists():
            load_dotenv(dotenv_path=env_path)
            env_vars = dotenv_values(env_path)
            for key, value in env_vars.items():
                setattr(self, key, self._cast_value(value))

    @staticmethod
    def _cast_value(val: str):
        if val is None:
            return None

        try:
            return int(val)
        except ValueError:
            pass

        try:
            return float(val)
        except ValueError:
            pass

        if val.lower() in ('true', 'yes', '1'):
            return True
        if val.lower() in ('false', 'no', '0'):
            return False

        return val

    @property
    def DATABASE_URL(self) -> str:
        user     = os.getenv("DB_USER") or getattr(self, "DB_USER", "postgres")
        password = os.getenv("DB_PASSWORD") or getattr(self, "DB_PASSWORD", "postgres")
        host     = os.getenv("DB_HOST") or getattr(self, "DB_HOST", "localhost")
        port     = os.getenv("DB_PORT") or getattr(self, "DB_PORT", "5432")
        name     = os.getenv("DB_NAME") or getattr(self, "DB_NAME", "library_db")

        return f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{name}"

config = Config()
