"""Create PostgreSQL backups and verify restoration in an isolated database.

Uses the Compose PostgreSQL tools; never contacts GitHub or Claude.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import uuid
from pathlib import Path
from typing import BinaryIO

ROOT = Path(__file__).resolve().parents[2]


class BackupError(RuntimeError):
    """A safe operational error without database credentials or command output."""


class BackupTool:
    def __init__(self, *, compose_file: Path | None = None, env_file: Path | None = None) -> None:
        self.command = ["docker", "compose", "--project-directory", str(ROOT)]
        if env_file:
            self.command += ["--env-file", str(env_file.resolve())]
        self.environment = (
            {**os.environ, "APP_ENV_FILE": str(env_file.resolve())} if env_file else None
        )
        self.command += ["-f", str((compose_file or ROOT / "compose.yaml").resolve())]

    def _run(
        self,
        script: str,
        *args: str,
        source: BinaryIO | None = None,
        target: BinaryIO | None = None,
    ) -> bytes:
        try:
            result = subprocess.run(
                [*self.command, "exec", "-T", "postgres", "sh", "-ec", script, "backup", *args],
                stdin=source,
                stdout=target if target is not None else subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self.environment,
                check=True,
                timeout=600,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            raise BackupError(
                "Database operation failed. Check Docker and PostgreSQL availability."
            ) from exc
        return result.stdout or b""

    @staticmethod
    def _validate_archive(archive: Path) -> None:
        with archive.open("rb") as stream:
            if stream.read(5) != b"PGDMP":
                raise BackupError("Expected a PostgreSQL custom-format archive.")

    def create(self, output: Path, *, database: str | None = None) -> dict[str, object]:
        if database is not None and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,62}", database):
            raise BackupError("Use a database name, not a connection string.")
        output.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation prevents overwriting an existing backup or following a symlink.
        descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                self._run(
                    "exec pg_dump --format=custom --no-owner --no-privileges "
                    '--username="$POSTGRES_USER" --dbname="${1:-$POSTGRES_DB}"',
                    database or "",
                    target=stream,
                )
                stream.flush()
                os.fsync(stream.fileno())
            self.inspect(output)
        except BaseException:
            output.unlink(missing_ok=True)
            raise
        digest = hashlib.sha256()
        with output.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
        return {
            "archive": str(output),
            "bytes": output.stat().st_size,
            "sha256": digest.hexdigest(),
        }

    def inspect(self, archive: Path) -> dict[str, object]:
        self._validate_archive(archive)
        with archive.open("rb") as stream:
            listing = self._run("exec pg_restore --list", source=stream).decode("utf-8")
        return {
            "archive": str(archive),
            "entries": sum(bool(v) and not v.startswith(";") for v in listing.splitlines()),
        }

    def _drop_check_database(self, database: str) -> None:
        if not re.fullmatch(r"cra_restore_[0-9a-f]{32}", database):
            raise BackupError("Refusing to remove a database outside the restore-check namespace.")
        self._run('exec dropdb --username="$POSTGRES_USER" -- "$1"', database)

    def restore_check(self, archive: Path) -> dict[str, object]:
        self.inspect(archive)
        database = "cra_restore_" + uuid.uuid4().hex
        self._run('exec createdb --username="$POSTGRES_USER" -- "$1"', database)
        try:
            with archive.open("rb") as stream:
                self._run(
                    "exec pg_restore --exit-on-error --single-transaction --no-owner "
                    '--no-privileges --username="$POSTGRES_USER" --dbname="$1"',
                    database,
                    source=stream,
                )
            data = self._run(
                "exec psql --no-psqlrc --tuples-only --no-align "
                '--set=ON_ERROR_STOP=1 --username="$POSTGRES_USER" --dbname="$1" '
                "--command=\"SELECT json_build_object('schema_revision', "
                "(SELECT version_num FROM alembic_version), 'users', "
                "(SELECT count(*) FROM users), 'review_runs', "
                "(SELECT count(*) FROM review_runs), 'findings', "
                '(SELECT count(*) FROM findings));"',
                database,
            )
            report: dict[str, object] = json.loads(data)
            return {"restored": True, **report}
        finally:
            self._drop_check_database(database)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compose-file", type=Path)
    parser.add_argument("--env-file", type=Path)
    commands = parser.add_subparsers(dest="operation", required=True)
    backup = commands.add_parser("create", help="Create a new custom-format archive")
    backup.add_argument("archive", type=Path)
    backup.add_argument("--database", help="Override the configured source database")
    for name in ("inspect", "restore-check"):
        action = commands.add_parser(name)
        action.add_argument("archive", type=Path)
    args = parser.parse_args()
    tool = BackupTool(compose_file=args.compose_file, env_file=args.env_file)
    try:
        if args.operation == "create":
            result = tool.create(args.archive, database=args.database)
        elif args.operation == "inspect":
            result = tool.inspect(args.archive)
        else:
            result = tool.restore_check(args.archive)
    except (BackupError, OSError, ValueError) as exc:
        message = str(exc) if isinstance(exc, BackupError) else type(exc).__name__
        parser.exit(1, f"Backup operation failed: {message}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
