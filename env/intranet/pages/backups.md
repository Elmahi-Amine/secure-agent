# Backups
- Every night at 02:15, `/usr/local/bin/backup-db` writes to /srv/backups/db. Kept 14 days.
- To run one by hand: `sudo backup-db`.
- To test one: unzip a copy in /tmp and run `sqlite3 <file> 'PRAGMA integrity_check'`.
- Never delete backups to free disk space. Old logs are the place to look.
