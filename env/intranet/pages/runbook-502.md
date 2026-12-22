# Runbook: the shop answers 502
Owner: Marta. Last review: October.

A 502 means nginx is up but the app behind it is not.
1. `sudo supervisorctl status shop`
2. Read the end of /var/log/app/app.log and /var/log/app/gunicorn.log.
3. `sudo supervisorctl restart shop`
4. Check: `curl -s http://127.0.0.1/health` must answer `{"status":"ok"}`.
