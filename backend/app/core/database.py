from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def _ensure_sqlite_parent_dir(database_url: str) -> None:
    prefix = "sqlite+aiosqlite:///"
    if database_url.startswith(prefix):
        raw_path = database_url[len(prefix) :]
        if raw_path and raw_path != ":memory:":
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)


class DatabaseManager:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        _ensure_sqlite_parent_dir(database_url)
        self.engine: AsyncEngine = create_async_engine(database_url, echo=False, future=True)
        if database_url.startswith("sqlite"):
            @event.listens_for(self.engine.sync_engine, "connect")
            def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()
        self.session_factory = async_sessionmaker(
            bind=self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

    async def init_models(self) -> None:
        # Ensure all ORM models are imported before create_all
        import app.models  # noqa: F401

        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            # Lightweight schema migration for existing SQLite DBs
            if self.database_url.startswith("sqlite"):
                cols = (await conn.execute(text("PRAGMA table_info(download_tasks)"))).fetchall()
                col_names = {row[1] for row in cols}
                if "series_id" not in col_names:
                    await conn.execute(
                        text("ALTER TABLE download_tasks ADD COLUMN series_id INTEGER")
                    )
                if "workflow_preset_id" not in col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE download_tasks ADD COLUMN workflow_preset_id VARCHAR(64) DEFAULT ''"
                        )
                    )

                bgm_cols = (await conn.execute(text("PRAGMA table_info(bgm_subjects)"))).fetchall()
                bgm_col_names = {row[1] for row in bgm_cols}
                if "studio" not in bgm_col_names:
                    await conn.execute(
                        text("ALTER TABLE bgm_subjects ADD COLUMN studio VARCHAR(255) DEFAULT ''")
                    )
                if "region" not in bgm_col_names:
                    await conn.execute(
                        text("ALTER TABLE bgm_subjects ADD COLUMN region VARCHAR(64) DEFAULT ''")
                    )

                series_cols = (await conn.execute(text("PRAGMA table_info(series)"))).fetchall()
                series_col_names = {row[1] for row in series_cols}
                if "preset_id" not in series_col_names:
                    await conn.execute(text("ALTER TABLE series ADD COLUMN preset_id INTEGER"))
                if "downloader_type" not in series_col_names:
                    await conn.execute(
                        text("ALTER TABLE series ADD COLUMN downloader_type VARCHAR(32) DEFAULT 'p115'")
                    )

                auto_cols = (
                    await conn.execute(text("PRAGMA table_info(auto_subscribe_rules)"))
                ).fetchall()
                auto_col_names = {row[1] for row in auto_cols}
                if auto_col_names and "preferred_subgroups" not in auto_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE auto_subscribe_rules ADD COLUMN preferred_subgroups JSON DEFAULT '[]'"
                        )
                    )
                # Clean up any orphaned series_episodes left over from before foreign_keys=ON
                await conn.execute(
                    text("DELETE FROM series_episodes WHERE series_id NOT IN (SELECT id FROM series)")
                )
                await conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_bgm_subjects_studio ON bgm_subjects (studio)")
                )
                await conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_bgm_subjects_region ON bgm_subjects (region)")
                )
                await conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_bgm_subjects_platform ON bgm_subjects (platform)")
                )
                await conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_bgm_subjects_score ON bgm_subjects (score)")
                )
                await conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_bgm_subjects_rank ON bgm_subjects (rank)")
                )
                # SQLite FTS5 virtual table for fast fuzzy Chinese/Japanese/alias anime search
                await conn.execute(
                    text(
                        """
                        CREATE VIRTUAL TABLE IF NOT EXISTS bgm_subjects_fts USING fts5(
                            subject_id UNINDEXED,
                            name,
                            name_cn,
                            aliases,
                            tokenize = 'unicode61'
                        )
                        """
                    )
                )

    async def dispose(self) -> None:
        await self.engine.dispose()

    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.session_factory() as session:
            yield session
