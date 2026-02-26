"""Data layer for market data storage and retrieval."""

try:
    from backend.data.database import Database, DatabaseConfig
    from backend.data.postgres import PostgresDatabase, PostgresConfig

    __all__ = [
        "Database",
        "DatabaseConfig",
        "PostgresDatabase",
        "PostgresConfig",
    ]
except ModuleNotFoundError:
    # duckdb / polars not installed; import submodules directly as needed.
    __all__ = []
