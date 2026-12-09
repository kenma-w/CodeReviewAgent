"""Backup failures cannot overwrite archives or remove an application database."""

import os
from pathlib import Path
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from app.backup import BackupError, BackupTool


def test_backup_refuses_to_overwrite_an_existing_file(tmp_path: Path) -> None:
    archive = tmp_path / "existing.dump"
    archive.write_bytes(b"keep this backup")
    with pytest.raises(FileExistsError):
        BackupTool().create(archive)
    assert archive.read_bytes() == b"keep this backup"


def test_failed_dump_removes_only_its_incomplete_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = tmp_path / "failed.dump"
    monkeypatch.setattr(BackupTool, "_run", Mock(side_effect=BackupError("unavailable")))
    with pytest.raises(BackupError):
        BackupTool().create(archive)
    assert not archive.exists()


def test_malformed_backup_is_rejected_before_docker_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = tmp_path / "invalid.dump"
    archive.write_bytes(b"not a postgres archive")
    operation = Mock()
    monkeypatch.setattr(BackupTool, "_run", operation)
    with pytest.raises(BackupError, match="custom-format"):
        BackupTool().restore_check(archive)
    operation.assert_not_called()


def test_restore_failure_still_cleans_up_its_disposable_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = tmp_path / "valid-header.dump"
    archive.write_bytes(b"PGDMP")
    tool = BackupTool()
    operation = Mock(side_effect=[b"", b"", BackupError("restore failed"), b""])
    monkeypatch.setattr(tool, "_run", operation)
    with pytest.raises(BackupError, match="restore failed"):
        tool.restore_check(archive)
    created_name = operation.call_args_list[1].args[1]
    assert created_name.startswith("cra_restore_")
    assert operation.call_args_list[-1].args[1] == created_name
    assert "dropdb" in operation.call_args_list[-1].args[0]


@pytest.mark.parametrize("name", ["codereview", "postgres", "cra_restore_not-a-uuid"])
def test_cleanup_cannot_remove_an_existing_application_database(name: str) -> None:
    with pytest.raises(BackupError, match="Refusing"):
        BackupTool()._drop_check_database(name)


@pytest.mark.postgres
@pytest.mark.docker
@pytest.mark.skipif(
    os.environ.get("RUN_DOCKER_TESTS") != "1",
    reason="Set RUN_DOCKER_TESTS=1 for a local Compose backup/restore test",
)
def test_real_archive_restores_schema_and_rows_without_provider_calls(
    postgres_url: URL, tmp_path: Path
) -> None:
    engine = create_engine(postgres_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO users (github_user_id, username) VALUES (1, 'restore-test')")
            )
            before = connection.scalars(
                text("SELECT datname FROM pg_database WHERE datname LIKE 'cra_restore_%'")
            ).all()
        tool = BackupTool()
        archive = tmp_path / "restore-test.dump"
        created = tool.create(archive, database=postgres_url.database)
        assert len(str(created["sha256"])) == 64 and archive.stat().st_size > 5
        report = tool.restore_check(archive)
        assert report == {
            "restored": True,
            "schema_revision": "0004_publication_leases",
            "users": 1,
            "review_runs": 0,
            "findings": 0,
        }
        with engine.connect() as connection:
            assert (
                connection.scalars(
                    text("SELECT datname FROM pg_database WHERE datname LIKE 'cra_restore_%'")
                ).all()
                == before
            )
            assert connection.scalar(text("SELECT count(*) FROM users")) == 1
    finally:
        engine.dispose()
