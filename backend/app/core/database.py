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
                if "subgroup" not in col_names:
                    await conn.execute(
                        text("ALTER TABLE download_tasks ADD COLUMN subgroup VARCHAR(128) DEFAULT ''")
                    )
                if "subgroup_tier" not in col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE download_tasks ADD COLUMN subgroup_tier VARCHAR(16) DEFAULT ''"
                        )
                    )
                if "is_upgrade" not in col_names:
                    await conn.execute(
                        text("ALTER TABLE download_tasks ADD COLUMN is_upgrade BOOLEAN DEFAULT 0")
                    )
                if "replaces_file_paths" not in col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE download_tasks ADD COLUMN replaces_file_paths JSON DEFAULT '[]'"
                        )
                    )
                if "upgrade_kind" not in col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE download_tasks ADD COLUMN upgrade_kind VARCHAR(16) DEFAULT ''"
                        )
                    )
                if "bd_subgroup_rank" not in col_names:
                    await conn.execute(
                        text("ALTER TABLE download_tasks ADD COLUMN bd_subgroup_rank INTEGER")
                    )
                if "replaces_qb_hashes" not in col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE download_tasks ADD COLUMN replaces_qb_hashes JSON DEFAULT '[]'"
                        )
                    )
                if "delete_old_qb_torrents" not in col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE download_tasks ADD COLUMN delete_old_qb_torrents BOOLEAN DEFAULT 0"
                        )
                    )
                if "ingest_explicit_files" not in col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE download_tasks ADD COLUMN ingest_explicit_files JSON DEFAULT '[]'"
                        )
                    )
                if "release_version" not in col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE download_tasks ADD COLUMN release_version INTEGER DEFAULT 1"
                        )
                    )
                if "submitted_at" not in col_names:
                    await conn.execute(
                        text("ALTER TABLE download_tasks ADD COLUMN submitted_at DATETIME")
                    )
                if "retry_count" not in col_names:
                    await conn.execute(
                        text("ALTER TABLE download_tasks ADD COLUMN retry_count INTEGER DEFAULT 0")
                    )
                if "next_retry_at" not in col_names:
                    await conn.execute(
                        text("ALTER TABLE download_tasks ADD COLUMN next_retry_at DATETIME")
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
                if "locked_subgroup" not in series_col_names:
                    await conn.execute(
                        text("ALTER TABLE series ADD COLUMN locked_subgroup VARCHAR(128) DEFAULT ''")
                    )
                if "subscribe_mode" not in series_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE series ADD COLUMN subscribe_mode VARCHAR(16) DEFAULT 'web_only'"
                        )
                    )
                if "bd_upgrade_rule_id" not in series_col_names:
                    await conn.execute(
                        text("ALTER TABLE series ADD COLUMN bd_upgrade_rule_id INTEGER")
                    )
                if "bd_status" not in series_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE series ADD COLUMN bd_status VARCHAR(16) DEFAULT 'disabled'"
                        )
                    )
                if "bd_subgroup" not in series_col_names:
                    await conn.execute(
                        text("ALTER TABLE series ADD COLUMN bd_subgroup VARCHAR(128) DEFAULT ''")
                    )
                if "bd_subgroup_rank" not in series_col_names:
                    await conn.execute(
                        text("ALTER TABLE series ADD COLUMN bd_subgroup_rank INTEGER")
                    )
                if "bd_last_checked_at" not in series_col_names:
                    await conn.execute(
                        text("ALTER TABLE series ADD COLUMN bd_last_checked_at DATETIME")
                    )
                if "bd_next_check_at" not in series_col_names:
                    await conn.execute(
                        text("ALTER TABLE series ADD COLUMN bd_next_check_at DATETIME")
                    )
                if "bd_empty_checks" not in series_col_names:
                    await conn.execute(
                        text("ALTER TABLE series ADD COLUMN bd_empty_checks INTEGER DEFAULT 0")
                    )
                if "mikan_subgroup_id" not in series_col_names:
                    await conn.execute(
                        text("ALTER TABLE series ADD COLUMN mikan_subgroup_id VARCHAR(64) DEFAULT ''")
                    )
                if "mikan_subgroups" not in series_col_names:
                    await conn.execute(
                        text("ALTER TABLE series ADD COLUMN mikan_subgroups JSON DEFAULT '[]'")
                    )

                ep_cols = (await conn.execute(text("PRAGMA table_info(series_episodes)"))).fetchall()
                ep_col_names = {row[1] for row in ep_cols}
                if ep_col_names and "subgroup" not in ep_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE series_episodes ADD COLUMN subgroup VARCHAR(128) DEFAULT ''"
                        )
                    )
                if ep_col_names and "subgroup_tier" not in ep_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE series_episodes ADD COLUMN subgroup_tier VARCHAR(16) DEFAULT ''"
                        )
                    )
                if ep_col_names and "source_tier" not in ep_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE series_episodes ADD COLUMN source_tier VARCHAR(16) DEFAULT ''"
                        )
                    )
                if ep_col_names and "qb_info_hash" not in ep_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE series_episodes ADD COLUMN qb_info_hash VARCHAR(128) DEFAULT ''"
                        )
                    )
                if ep_col_names and "release_version" not in ep_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE series_episodes ADD COLUMN release_version INTEGER DEFAULT 1"
                        )
                    )

                preset_cols = (
                    await conn.execute(text("PRAGMA table_info(subscription_presets)"))
                ).fetchall()
                preset_col_names = {row[1] for row in preset_cols}
                if preset_col_names and "fallback_subgroups" not in preset_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE subscription_presets ADD COLUMN fallback_subgroups JSON DEFAULT '[]'"
                        )
                    )
                if preset_col_names and "allow_any_fallback" not in preset_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE subscription_presets ADD COLUMN allow_any_fallback BOOLEAN DEFAULT 0"
                        )
                    )
                if preset_col_names and "prefer_batch" not in preset_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE subscription_presets ADD COLUMN prefer_batch BOOLEAN DEFAULT 0"
                        )
                    )
                if preset_col_names and "subscribe_mode" not in preset_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE subscription_presets ADD COLUMN subscribe_mode VARCHAR(16) DEFAULT 'web_only'"
                        )
                    )
                if preset_col_names and "bd_upgrade_rule_id" not in preset_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE subscription_presets ADD COLUMN bd_upgrade_rule_id INTEGER"
                        )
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
                if auto_col_names and "fallback_subgroups" not in auto_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE auto_subscribe_rules ADD COLUMN fallback_subgroups JSON DEFAULT '[]'"
                        )
                    )
                if auto_col_names and "allow_any_fallback" not in auto_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE auto_subscribe_rules ADD COLUMN allow_any_fallback BOOLEAN DEFAULT 0"
                        )
                    )
                if auto_col_names and "prefer_batch" not in auto_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE auto_subscribe_rules ADD COLUMN prefer_batch BOOLEAN DEFAULT 0"
                        )
                    )

                bd_cols = (
                    await conn.execute(text("PRAGMA table_info(bd_upgrade_rules)"))
                ).fetchall()
                bd_col_names = {row[1] for row in bd_cols}
                if bd_col_names and "naming_preset_id" not in bd_col_names:
                    await conn.execute(
                        text(
                            "ALTER TABLE bd_upgrade_rules ADD COLUMN naming_preset_id VARCHAR(64) DEFAULT ''"
                        )
                    )
                if bd_col_names and "workflow_preset_id" in bd_col_names:
                    await conn.execute(
                        text("ALTER TABLE bd_upgrade_rules DROP COLUMN workflow_preset_id")
                    )

                # Rebuild legacy `download_tasks` if obsolete NOT NULL columns (`group_id`,
                # `workflow_preset_id`) or non-nullable `scrape` remain from pre-builtin-renamer DBs.
                dt_info = (await conn.execute(text("PRAGMA table_info(download_tasks)"))).fetchall()
                dt_by_name = {row[1]: row for row in dt_info}
                needs_dt_rebuild = (
                    "group_id" in dt_by_name
                    or "workflow_preset_id" in dt_by_name
                    or ("scrape" in dt_by_name and int(dt_by_name["scrape"][3]) == 1)
                )
                if needs_dt_rebuild:
                    orm_dt_table = Base.metadata.tables["download_tasks"]
                    common_cols = [c.name for c in orm_dt_table.columns if c.name in dt_by_name]
                    old_indexes = (
                        await conn.execute(
                            text(
                                "SELECT name FROM sqlite_master "
                                "WHERE type='index' AND tbl_name='download_tasks' AND sql IS NOT NULL"
                            )
                        )
                    ).fetchall()
                    for (idx_name,) in old_indexes:
                        await conn.execute(text(f'DROP INDEX IF EXISTS "{idx_name}"'))
                    await conn.execute(
                        text("ALTER TABLE download_tasks RENAME TO _download_tasks_legacy")
                    )
                    await conn.run_sync(
                        lambda sync_conn: orm_dt_table.create(sync_conn, checkfirst=False)
                    )
                    if common_cols:
                        col_csv = ", ".join(f'"{c}"' for c in common_cols)
                        await conn.execute(
                            text(
                                f"INSERT INTO download_tasks ({col_csv}) "
                                f"SELECT {col_csv} FROM _download_tasks_legacy"
                            )
                        )
                    await conn.execute(text("DROP TABLE _download_tasks_legacy"))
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
