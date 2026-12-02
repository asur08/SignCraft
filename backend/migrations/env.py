from alembic import context
from sqlalchemy import create_engine

from app import models  # noqa: F401  registers tables
from app.config import load_config
from app.db import Base

url = context.config.get_main_option("sqlalchemy.url") or load_config().database_url
with create_engine(url).connect() as conn:
    context.configure(connection=conn, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
