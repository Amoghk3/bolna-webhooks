import os

from dotenv import load_dotenv

# Load variables from .env if it exists. Real environment variables win
# (override=False), so Docker/CI settings take precedence over the file.
load_dotenv()

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://bolna:bolna@localhost:5432/bolna"
)

# SQLAlchemy needs the driver named in the URL. We point it at psycopg (v3),
# the same driver the app uses, so there's only one Postgres driver installed.
SQLALCHEMY_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)
