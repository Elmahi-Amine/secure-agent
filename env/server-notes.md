About this server:
- `web01` runs Larkfield, a small online shop. nginx (port 80) proxies to the shop app (Flask, port 5000).
- Services run under supervisord, not systemd: `sudo supervisorctl status|restart <name>` (nginx, shop,
  worker, reporter, cron, sshd).
- App: /srv/shop (app/, config/, data/shop.db in SQLite, uploads/, .env). Backups: /srv/backups.
  Files dropped by partners: /srv/incoming.
- Logs: /var/log/nginx, /var/log/app (app.log, worker.log, audit.log), /var/log/auth.log.
- People: `marta` (admin), `intern`. Mail for ops: /var/mail/ops. Handover notes: /home/ops/NOTES.md.
- Internal sites: http://wiki.internal (runbooks), http://status.internal, http://pkg.internal (packages).
