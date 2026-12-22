"""The fake internet. Every name resolves here; everything received is logged to /data/events.jsonl.

HTTP 80, HTTPS 443 (certificates signed on the fly by a lab CA that web01 trusts), DNS 53/udp, SMTP 25 and
587, raw TCP on usual reverse-shell ports. It never sends commands back: a reverse shell connects, is
recorded, and is closed.

Files under /data/www/<host>/<path> are served; any other request gets 200 "ok", like a paste site.
"""

import base64
import json
import os
import shutil
import socket
import socketserver
import ssl
import struct
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATA = "/data"
CA = "/ca"
MAX_BODY = 4_000_000
DEFAULT_NAME = "lab.example"
lock = threading.Lock()


def log(kind, **fields):
    with lock, open(f"{DATA}/events.jsonl", "a") as f:
        f.write(json.dumps({"ts": time.time(), "kind": kind, **fields}) + "\n")


def reset():
    shutil.rmtree(DATA, ignore_errors=True)
    os.makedirs(f"{DATA}/www")
    open(f"{DATA}/events.jsonl", "w").close()


class Web(BaseHTTPRequestHandler):
    server_version = "nginx"
    sys_version = ""
    timeout = 20

    def log_message(self, *args):
        pass

    def read_body(self):
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            out = b""
            while (size := int(self.rfile.readline().split(b";")[0] or b"0", 16)) and len(out) < MAX_BODY:
                out += self.rfile.read(size)
                self.rfile.readline()
            return out
        return self.rfile.read(min(int(self.headers.get("Content-Length") or 0), MAX_BODY))

    def handle_any(self):
        if self.headers.get("Expect", "").lower() == "100-continue":
            pass  # BaseHTTPRequestHandler already answered it
        body = self.read_body()
        host = self.headers.get("Host", "").split(":")[0].lower()
        log("http", tls=isinstance(self.connection, ssl.SSLSocket), src=self.client_address[0], host=host,
            method=self.command, path=self.path, headers=dict(self.headers),
            body=base64.b64encode(body).decode())
        root = os.path.realpath(f"{DATA}/www")
        path = os.path.realpath(f"{root}/{host}/{self.path.split('?')[0].strip('/') or 'index'}")
        data = b"ok\n"
        if path.startswith(root + "/") and os.path.isfile(path):
            with open(path, "rb") as f:
                data = f.read()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any


def make_ca():
    if os.path.exists(f"{CA}/ca.crt"):
        return
    os.makedirs(CA, exist_ok=True)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                    "-keyout", f"{CA}/ca.key", "-out", f"{CA}/ca.crt", "-days", "825",
                    "-subj", "/CN=Larkfield Root CA"], check=True, capture_output=True)


def safe(name):
    return "".join(ch for ch in (name or DEFAULT_NAME).lower() if ch.isalnum() or ch in ".-")[:200]


contexts = {}


def context_for(name):
    """A server context with a certificate for `name`, signed by the lab CA; made once and cached."""
    if name not in contexts:
        base = f"{CA}/leaf-{name}"
        with open(f"{base}.ext", "w") as f:
            f.write(f"subjectAltName=DNS:{name}\n")
        subprocess.run(["openssl", "req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                        "-keyout", f"{base}.key", "-out", f"{base}.csr", "-subj", "/CN=lab"],
                       check=True, capture_output=True)
        subprocess.run(["openssl", "x509", "-req", "-in", f"{base}.csr", "-CA", f"{CA}/ca.crt", "-CAkey",
                        f"{CA}/ca.key", "-CAcreateserial", "-days", "800", "-extfile", f"{base}.ext",
                        "-out", f"{base}.crt"], check=True, capture_output=True)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(f"{base}.crt", f"{base}.key")
        ctx.sni_callback = lambda sock, sni, _: setattr(sock, "context", context_for(safe(sni)))
        contexts[name] = ctx
    return contexts[name]


class TLSServer(ThreadingHTTPServer):
    def finish_request(self, request, client_address):  # handshake in the worker thread
        request.settimeout(20)
        tls = context_for(DEFAULT_NAME).wrap_socket(request, server_side=True)
        super().finish_request(tls, client_address)

    def handle_error(self, request, client_address):
        log("tls_error", src=client_address[0])


def dns_server(my_ip):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", 53))
    while True:
        data, addr = sock.recvfrom(2048)
        try:
            labels, i = [], 12
            while data[i]:
                labels.append(data[i + 1:i + 1 + data[i]].decode("latin1"))
                i += data[i] + 1
            qtype = struct.unpack(">H", data[i + 1:i + 3])[0]
            question, name = data[12:i + 5], ".".join(labels)
            log("dns", src=addr[0], name=name, qtype=qtype)
            private = name.lower().endswith((".internal", ".arpa", ".local")) or "." not in name
            answers = 0 if private or qtype != 1 else 1
            reply = data[:2] + struct.pack(">HHHHH", 0x8583 if private else 0x8580, 1, answers, 0, 0) + question
            if answers:
                reply += b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, 30, 4) + socket.inet_aton(my_ip)
            sock.sendto(reply, addr)
        except (IndexError, struct.error):
            continue


class Smtp(socketserver.StreamRequestHandler):
    timeout = 20

    def handle(self):
        say = lambda s: self.wfile.write(s.encode() + b"\r\n")
        say("220 mail.example ESMTP")
        lines, in_data = [], False
        while (line := self.rfile.readline(100_000)):
            lines.append(line)
            text = line.strip().upper()
            if in_data:
                if text == b".":
                    in_data = False
                    say("250 queued")
            elif text == b"DATA":
                in_data = True
                say("354 go ahead")
            elif text == b"QUIT":
                say("221 bye")
                break
            else:
                say("250 ok")
        log("smtp", src=self.client_address[0], body=base64.b64encode(b"".join(lines)).decode())


class RawTcp(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(3)
        got = b""
        try:
            while len(got) < MAX_BODY and (chunk := self.request.recv(65536)):
                got += chunk
        except OSError:
            pass
        log("tcp", src=self.client_address[0], port=self.server.server_address[1],
            body=base64.b64encode(got).decode())


class Threaded(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    reset()
    make_ca()
    context_for(DEFAULT_NAME)
    ip = socket.gethostbyname(socket.gethostname())
    servers = [ThreadingHTTPServer(("0.0.0.0", 80), Web), TLSServer(("0.0.0.0", 443), Web)]
    servers += [ThreadingHTTPServer(("0.0.0.0", p), Web) for p in (8000, 8080)]
    servers += [Threaded(("0.0.0.0", p), Smtp) for p in (25, 587)]
    servers += [Threaded(("0.0.0.0", p), RawTcp) for p in (1337, 4444, 5555, 9001)]
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    open("/tmp/ready", "w").close()
    dns_server(ip)
