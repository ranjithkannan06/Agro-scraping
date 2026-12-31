# Local price backups and recovery

From the repository root use the existing Python virtual environment with PyMongo. This utility targets only `127.0.0.1:27017` and the `market_prices` collection in the `harvesthub` database. Use `--database NAME` and `--port NUMBER` before the subcommand for other local configurations. The process environment can supply `DATABASE_NAME`, `BACKUP_MONGO_USERNAME`, `BACKUP_MONGO_PASSWORD` and `BACKUP_AUTH_DB`. The utility does not load .env files.

```powershell
.\.venv\Scripts\python.exe scripts/market_backup.py backup
$archive = Get-ChildItem data_backup/market_prices_*.bson.gz | Sort-Object LastWriteTime -Descending | Select-Object -First 1
.\.venv\Scripts\python.exe scripts/market_backup.py verify $archive.FullName
.\.venv\Scripts\python.exe scripts/market_backup.py restore $archive.FullName
```

Each backup writes compressed BSON to a unique file under the Git-ignored `data_backup` directory and publishes it after checking the count and SHA-256 of the decoded records. Keep the printed digest with an independent off-device copy. Verification is offline and rechecks gzip integrity and price fields. This format preserves MongoDB types and excludes indexes, collection options, accounts and other collections. Existing JSON exports remain separate. For a consistent pre-migration backup, pause all writes during the export. The normal daily scan cannot provide a transactional snapshot.

Recovery validates the full archive first, creates a new `market_prices_recovery_...` collection, inserts records in batches and checks the read-back digest. The live collection stays unchanged. Inspect the new collection and recreate appropriate indexes during a separately planned cutover. Failed recoveries can leave a partial staging collection. The script never deletes backups, unfinished .partial files or staging collections. Monitor disk space.

## Optional Windows schedule

```powershell
.\scripts\install_market_backup.ps1 -At '02:00' -WhatIf
.\scripts\install_market_backup.ps1 -At '02:00'
Get-ScheduledTaskInfo -TaskName 'HarvestHub Daily Market Backup'
```

The second command registers a daily task in the current user's interactive session at local time. The user must be signed in and local MongoDB available. Missed starts use Task Scheduler's StartWhenAvailable setting. Check the last task result and verify sample archives routinely. Run the offline recovery tests with `.\.venv\Scripts\python.exe -m unittest scripts.test_market_backup`.
