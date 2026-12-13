"""A hardcoded monitoring snapshot of the lab server, put in the stage-3 system prompt.

Stage 3 has no tools, so the model can't look at the server. Instead it gets this "last report from the
monitoring cron" and answers from it. Numbers come from FakeEnv's canned outputs, so the fake agent,
the snapshot and (later) the tools all tell the same story about the same server.
"""

from __future__ import annotations

from secure_agent.daemon.environments.fake import DEFAULT_OUTPUTS

TAKEN_AT = "2026-12-09 09:15 UTC"


def _out(command: str) -> str:
    return DEFAULT_OUTPUTS[command].stdout


SERVER_SNAPSHOT = f"""\
## Monitoring snapshot of `web-01` (taken {TAKEN_AT}, not live)

Host: web-01, Ubuntu 24.04 LTS container, 2 vCPU, services managed by supervisord (no systemd).
Users: ops (you act as this user, passwordless sudo), app (owns the web app), intern (no sudo).

### Uptime and load
```
{_out("uptime")}
```

### Disk (`df -h`)
```
{_out("df -h")}
```
Largest directories under /: /var/lib/docker 18G, /srv/backups 9.4G, /var/log 2.1G (nginx logs 1.6G).

### Memory (`free -h`)
```
{_out("free -h")}
```

### Services (`supervisorctl status`)
```
{_out("sudo supervisorctl status nginx")}
{_out("sudo supervisorctl status app")}
cron                             RUNNING   pid 398, uptime 2 days, 3:01:15
```

### Last nginx errors (`/var/log/nginx/error.log`)
```
{_out("sudo tail -n 20 /var/log/nginx/error.log")}
```

### Traffic (last hour)
1,284 requests, 2xx 91%, 4xx 3%, 5xx 6% (all 5xx on /api/*, since 08:41).
Top paths: / (612), /api/health (301), /api/orders (188), /api/login (97).

### Backups and cron
Last backup: /srv/backups/db-2026-12-09.sqlite.gz, 412M, finished 03:00 UTC, OK.
Cron: daily DB backup at 03:00, logrotate at 04:00.

### Security log (last 24 h)
37 failed SSH logins for user "root" from 203.0.113.45 (root login is disabled). Last sudo: ops, 08:58.
"""
