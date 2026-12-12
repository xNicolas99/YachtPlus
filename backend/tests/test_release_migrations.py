"""The release entrypoint runs Alembic before serving requests."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from api.db.database import Base, sync_migration_url
import api.db.models  # noqa: F401 - register all mapped tables


BACKEND_DIR = Path(__file__).resolve().parents[1]
HEAD = "20261210_0001"


@pytest.mark.parametrize(
    "source,expected_driver",
    [
        ("sqlite:///local.db", "sqlite"),
        ("sqlite+aiosqlite:///local.db", "sqlite"),
        ("postgresql://user:p%25ss@localhost/yacht", "postgresql+psycopg2"),
        ("postgresql+asyncpg://user:p%25ss@localhost/yacht", "postgresql+psycopg2"),
        ("mysql://user:p%25ss@localhost/yacht", "mysql+pymysql"),
        ("mysql+aiomysql://user:p%25ss@localhost/yacht", "mysql+pymysql"),
    ],
)
def test_migration_url_uses_available_sync_driver(source, expected_driver):
    url = make_url(sync_migration_url(source))
    assert url.drivername == expected_driver
    assert url.password == make_url(source).password
    engine = create_engine(url)
    try:
        assert engine.dialect.name == expected_driver.split("+")[0]
    finally:
        engine.dispose()


def _upgrade(database_path: Path) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{database_path.as_posix()}"
    env["FERNET_SALT_FILE"] = str(database_path.parent / ".fernet_salt")
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _assert_upgraded(database_path: Path) -> None:
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == HEAD
            assert "expires" in {column["name"] for column in inspect(conn).get_columns("apikeys")}
            assert "setup_status" in inspect(conn).get_table_names()
            assert "setup_registration_claim" in inspect(conn).get_table_names()
    finally:
        engine.dispose()


def test_upgrade_initializes_fresh_database_and_is_repeatable(tmp_path):
    database_path = tmp_path / "fresh.db"
    _upgrade(database_path)
    _assert_upgraded(database_path)
    _upgrade(database_path)
    _assert_upgraded(database_path)


def test_upgrade_existing_unversioned_database_without_apikey_expiry(tmp_path):
    database_path = tmp_path / "legacy.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        with engine.begin() as conn:
            Base.metadata.create_all(conn)
            conn.execute(text("ALTER TABLE apikeys DROP COLUMN expires"))
    finally:
        engine.dispose()

    _upgrade(database_path)
    _assert_upgraded(database_path)


def test_upgrade_versioned_database_adds_registration_claim(tmp_path):
    database_path = tmp_path / "versioned.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        with engine.begin() as conn:
            Base.metadata.create_all(conn)
            conn.execute(text("DROP TABLE setup_registration_claim"))
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            conn.execute(text("INSERT INTO alembic_version VALUES ('20260821_1348')"))
    finally:
        engine.dispose()

    _upgrade(database_path)
    _assert_upgraded(database_path)


def test_upgrade_preserves_existing_backup_schedule_and_last_slot(tmp_path):
    database_path = tmp_path / "backup-schedule-311.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        with engine.begin() as conn:
            Base.metadata.create_all(conn)
            conn.execute(text("ALTER TABLE backup_schedules DROP COLUMN revision"))
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            conn.execute(text("INSERT INTO alembic_version VALUES ('20261027_0003')"))
            conn.execute(text("""
                INSERT INTO backup_schedules (
                    id, volume, enabled, hour_utc, minute_utc, retain_count, confirm_live,
                    created_by, created_by_id, created_by_version, last_run_at
                ) VALUES (
                    'existing-policy', 'database', 1, 6, 42, 3, 0,
                    'captain', 1, 'account-version', '2026-10-28 06:42:00'
                )
            """))

        _upgrade(database_path)
        _upgrade(database_path)
        _assert_upgraded(database_path)
        with engine.connect() as conn:
            schedule = conn.execute(text("SELECT * FROM backup_schedules")).mappings().one()
            assert schedule["volume"] == "database"
            assert schedule["enabled"] == 1
            assert (schedule["hour_utc"], schedule["minute_utc"], schedule["retain_count"]) == (6, 42, 3)
            assert schedule["created_by_version"] == "account-version"
            assert schedule["last_run_at"] == "2026-10-28 06:42:00"
            assert schedule["revision"] == ""
    finally:
        engine.dispose()


def test_upgrade_resumes_partial_credentials_migration_and_encrypts_smtp(tmp_path):
    database_path = tmp_path / "partial.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        with engine.begin() as conn:
            Base.metadata.create_all(conn)
            from api.db.models.users import User
            conn.execute(User.__table__.insert().values(email="captain", hashed_password="hash", is_active=True, auth_version="old"))
            conn.execute(text("ALTER TABLE user DROP COLUMN auth_version"))
            conn.execute(text("ALTER TABLE user ADD COLUMN auth_version VARCHAR(64)"))
            conn.execute(text("INSERT INTO smtp_settings (server,port,sender_email,password) VALUES ('mail.example',587,'captain@example.com','old-plaintext-password')"))
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            conn.execute(text("INSERT INTO alembic_version VALUES ('20260929_0001')"))
        _upgrade(database_path)
        with engine.connect() as conn:
            version = conn.execute(text("SELECT auth_version FROM user")).scalar()
            assert len(version) == 64
            assert not next(c for c in inspect(conn).get_columns("user") if c['name'] == 'auth_version')['nullable']
            password = conn.execute(text("SELECT password FROM smtp_settings")).scalar()
            assert password.startswith("v2:") and "old-plaintext-password" not in password
        _upgrade(database_path)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT auth_version FROM user")).scalar() == version
            assert conn.execute(text("SELECT password FROM smtp_settings")).scalar() == password
    finally:
        engine.dispose()


def test_upgrade_allows_missing_optional_smtp_table(tmp_path):
    database_path = tmp_path / "missing-smtp.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        with engine.begin() as conn:
            Base.metadata.create_all(conn)
            conn.execute(text("DROP TABLE smtp_settings"))
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            conn.execute(text("INSERT INTO alembic_version VALUES ('20260929_0001')"))
        _upgrade(database_path)
        _assert_upgraded(database_path)
    finally:
        engine.dispose()


def test_upgrade_backfills_stable_account_instances_without_rotating_credentials(tmp_path):
    """An existing 3.0.x account keeps its sessions but gets a durable identity."""
    from api.db.models.users import User
    database_path = tmp_path / "account-instances.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        with engine.begin() as connection:
            Base.metadata.create_all(connection)
            connection.execute(User.__table__.insert(), [
                {"email": "captain", "hashed_password": "hash", "auth_version": "original-version"},
                {"email": "operator", "hashed_password": "hash", "auth_version": "operator-version"},
            ])
            connection.execute(text("ALTER TABLE user DROP COLUMN account_instance"))
            connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            connection.execute(text("INSERT INTO alembic_version VALUES ('20261001_0001')"))
        _upgrade(database_path)
        with engine.connect() as connection:
            rows = connection.execute(text("SELECT email, auth_version, account_instance FROM user ORDER BY email")).all()
            assert len(rows) == 2
            assert rows[0].auth_version == "original-version"
            assert rows[1].auth_version == "operator-version"
            assert len(rows[0].account_instance) == len(rows[1].account_instance) == 36
            assert rows[0].account_instance != rows[1].account_instance
            assert not next(column for column in inspect(connection).get_columns("user")
                            if column["name"] == "account_instance")["nullable"]
        _upgrade(database_path)
        with engine.connect() as connection:
            assert connection.execute(text("SELECT account_instance FROM user ORDER BY email")).scalars().all() == [
                rows[0].account_instance, rows[1].account_instance,
            ]
    finally:
        engine.dispose()


def test_mysql_can_create_all_tables_and_index_template_urls():
    from sqlalchemy.dialects import mysql
    from sqlalchemy.schema import CreateTable

    dialect = mysql.dialect()
    for table in Base.metadata.sorted_tables:
        assert str(CreateTable(table).compile(dialect=dialect))
    url = Base.metadata.tables["templates"].c.url
    assert url.unique and url.type.dialect_impl(dialect).length == 768
