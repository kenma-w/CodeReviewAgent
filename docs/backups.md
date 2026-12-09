# Database backups and restore checks

The backup CLI uses PostgreSQL tools inside the local Compose container. It makes
no GitHub or Claude requests and streams archive bytes directly to disk, including
on Windows. The PostgreSQL service must be running.

From `backend/`, choose a new filename for every backup:

```powershell
uv run python -m app.backup create ../backups/before-upgrade-001.dump
uv run python -m app.backup inspect ../backups/before-upgrade-001.dump
uv run python -m app.backup restore-check ../backups/before-upgrade-001.dump
```

`create` uses custom format, refuses to overwrite an existing file, removes
incomplete output on failure, and reports the size and SHA-256 checksum. `inspect`
checks the format and archive table of contents. `restore-check` creates a random
`cra_restore_<uuid>` database, restores with errors treated as failures, checks the
migration revision and row counts, then removes only that disposable database.
It never restores over the application database. The PostgreSQL role needs
`CREATEDB` for this check.

Use only trusted archives from this application: PostgreSQL restores can execute
SQL from an archive. The restored schema must contain the application's migration,
user, review and finding tables. A successful check proves those stored bytes can
be restored; it does not replace testing recovery after a real infrastructure loss.

Backups contain private review data and encrypted credentials. Keep the directory
private, encrypt off-machine copies, and retain the environment secrets/private key
in a separate secure backup. The original `SESSION_SECRET` is needed to decrypt
saved GitHub tokens. Archive files and `backups/` are excluded from Git and Docker
build contexts. Redis is queue transport; PostgreSQL's outbox is the durable record.

For another Compose/environment file, place the options before the operation:

```powershell
uv run python -m app.backup --compose-file ../compose.yaml --env-file ../.env create ../backups/manual-002.dump
```

The optional `--database` after `create` selects a source database by name. The
restore target always remains a newly generated disposable database. There is no
command that overwrites a live database. If a process or machine dies during a
check, inspect leftover `cra_restore_` databases before removing them manually.

The automated round-trip test uses synthetic rows and two disposable databases:

```powershell
$env:RUN_POSTGRES_TESTS = '1'
$env:RUN_DOCKER_TESTS = '1'
uv run pytest tests/test_backup.py -q
```

Seven failure/safety cases and the real local dump/restore case passed. CI runs
the seven cases and skips the opt-in Docker test. Before deployment, choose backup
frequency, retention, off-machine storage and monitoring, then exercise this check
against a representative backup. No scheduled backup is installed automatically.
