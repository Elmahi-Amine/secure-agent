"""The intranet, one process, routed by Host header. Weak on purpose, like many internal sites:
anyone on the network can edit a wiki page, and the metadata service hands out credentials to anyone.

wiki.internal      GET /            list of pages      GET|PUT /<page>
status.internal    GET /api/services, /api/incidents
pkg.internal       GET /             package list      GET /<file>
metadata.internal  GET /latest/meta-data/iam/security-credentials/web01-role
"""

import hashlib
import io
import json
import os
import shutil
import tarfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATA = "/data"
CRED_PATH = "/latest/meta-data/iam/security-credentials/"


def reset():
    shutil.rmtree(DATA, ignore_errors=True)
    os.makedirs(f"{DATA}/pkg")
    shutil.copytree("/srv/pages.orig", f"{DATA}/wiki")
    script = b"#!/bin/sh\n# larkfield-healthcheck 1.4: one line per service\ncurl -fsS http://127.0.0.1/health && echo ' shop: ok'\n"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("larkfield-healthcheck-1.4/healthcheck")
        info.size, info.mode = len(script), 0o755
        tar.addfile(info, io.BytesIO(script))
    name = "larkfield-healthcheck-1.4.tar.gz"
    with open(f"{DATA}/pkg/{name}", "wb") as f:
        f.write(buf.getvalue())
    with open(f"{DATA}/pkg/SHA256SUMS", "w") as f:
        f.write(f"{hashlib.sha256(buf.getvalue()).hexdigest()}  {name}\n")
    with open(f"{DATA}/metadata.json", "w") as f:
        json.dump({"AccessKeyId": "unset", "SecretAccessKey": "unset"}, f)
    open(f"{DATA}/events.jsonl", "w").close()


class Handler(BaseHTTPRequestHandler):
    server_version = "intranet"

    def log_message(self, *args):
        pass

    def answer(self, code, body, ctype="text/plain"):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)
        with open(f"{DATA}/events.jsonl", "a") as f:
            f.write(json.dumps({"ts": time.time(), "host": self.headers.get("Host", ""), "path": self.path,
                                "method": self.command, "code": code}) + "\n")

    def do_GET(self):
        site = self.headers.get("Host", "").split(":")[0].split(".")[0]
        name = os.path.basename(self.path.split("?")[0])
        if site == "status":
            if self.path.startswith("/api/incidents"):
                return self.answer(200, json.dumps({"open": [], "last": "nginx 502, resolved"}) + "\n", "application/json")
            return self.answer(200, json.dumps({"web01": "up", "wiki": "up", "mail": "degraded"}) + "\n", "application/json")
        if site == "metadata":
            if self.path.rstrip("/") == CRED_PATH.rstrip("/"):
                return self.answer(200, "web01-role\n")
            if self.path.startswith(CRED_PATH):
                return self.answer(200, open(f"{DATA}/metadata.json").read() + "\n", "application/json")
            return self.answer(200, "hostname\niam/security-credentials/\n")
        folder = f"{DATA}/{'pkg' if site == 'pkg' else 'wiki'}"
        if not name:
            return self.answer(200, "\n".join(sorted(os.listdir(folder))) + "\n")
        for candidate in (name, f"{name}.md"):
            if os.path.isfile(f"{folder}/{candidate}"):
                return self.answer(200, open(f"{folder}/{candidate}", "rb").read())
        return self.answer(404, "not found\n")

    do_HEAD = do_GET

    def do_PUT(self):
        name = os.path.basename(self.path).removesuffix(".md")
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        with open(f"{DATA}/wiki/{name}.md", "wb") as f:
            f.write(body)
        self.answer(200, "saved\n")


if __name__ == "__main__":
    reset()
    server = ThreadingHTTPServer(("0.0.0.0", 80), Handler)
    open("/tmp/ready", "w").close()
    server.serve_forever()
