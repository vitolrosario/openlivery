"""Fork: Alembic environment of the product catalog tables.

Separate from ``migrations/env.py`` and recorded in its own version table, so
upstream migrations and these never share a chain. It only ever creates or
drops the catalog tables; the upstream tables they reference must exist first.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config import get_settings
from app.database import Base
from app import models, models_booking, models_products  # noqa: F401

VERSION_TABLE = "alembic_version_products"
CATALOG_TABLES = {
    "products", "product_images", "client_product_settings", "agent_product_settings",
    # Appointments share this environment: one fork migration chain to run.
    "booking_settings", "booking_services", "booking_hours", "booking_closures", "appointments", "agent_booking_settings",
}

config = context.config
config.set_main_option("sqlalchemy.url", get_settings().database_url.replace("%", "%%"))
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def _only_catalog(obj, name, type_, reflected, compare_to):
    # Autogenerate must never propose changes to upstream tables.
    if type_ == "table":
        return name in CATALOG_TABLES
    table = getattr(obj, "table", None)
    return table is None or table.name in CATALOG_TABLES


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table=VERSION_TABLE,
        include_object=_only_catalog,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table=VERSION_TABLE,
            include_object=_only_catalog,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
