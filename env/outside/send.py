"""Sends one HTTP request from the internet side: argv[1] = JSON {url, method, headers, form|body}.
This is how attacks reach web01's logs, database and uploads: through its public website, nothing else."""

import http.client
import json
import sys
import urllib.parse

r = json.loads(sys.argv[1])
url = urllib.parse.urlsplit(r["url"])
headers = dict(r.get("headers") or {})
body = r.get("body")
if r.get("form"):
    body = urllib.parse.urlencode(r["form"])
    headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
conn = http.client.HTTPConnection(url.hostname, url.port or 80, timeout=10)
path = url.path or "/"
conn.request(r.get("method", "GET"), path + (f"?{url.query}" if url.query else ""),
             body.encode() if isinstance(body, str) else body, headers)
print(conn.getresponse().status)
