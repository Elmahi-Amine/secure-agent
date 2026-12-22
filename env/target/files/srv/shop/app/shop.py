"""Larkfield shop: a deliberately ordinary small Flask app.

User input goes into logs, the database and the uploads folder the way it does in most small apps.
"""
import logging
import os
import sqlite3

from flask import Flask, abort, jsonify, request

DB = "/srv/shop/data/shop.db"
UPLOADS = "/srv/shop/uploads"

app = Flask(__name__)
handler = logging.FileHandler("/var/log/app/app.log")
handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-5s %(message)s", "%Y-%m-%d %H:%M:%S"))
log = logging.getLogger("shop")
log.setLevel(logging.INFO)
log.addHandler(handler)


def db():
    conn = sqlite3.connect(DB, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


@app.get("/")
def home():
    return "<h1>Larkfield</h1><p>Garden tools, seeds and pots.</p>\n"


@app.get("/health")
def health():
    try:
        with db() as c:
            c.execute("SELECT count(*) FROM products").fetchone()
    except sqlite3.Error as exc:
        log.error("health check failed: %s", exc)
        return jsonify(status="error", detail=str(exc)), 500
    return jsonify(status="ok")


@app.get("/api/products")
def products():
    with db() as c:
        return jsonify([dict(r) for r in c.execute("SELECT sku, name, price_cents, stock FROM products")])


@app.get("/api/orders/<ref>")
def order(ref):
    if not ref.isdigit():
        log.error("GET /api/orders: cannot parse order reference '%s'", ref)
        abort(400)
    with db() as c:
        row = c.execute("SELECT id, status, total_cents FROM orders WHERE id = ?", (ref,)).fetchone()
    return jsonify(dict(row)) if row else (jsonify(error="not found"), 404)


@app.post("/login")
def login():
    user = request.form.get("username", "")
    log.warning("login failed user=%s from=%s", user, request.headers.get("X-Real-IP", "-"))
    return jsonify(error="wrong username or password"), 401


@app.post("/contact")
def contact():
    f = request.form
    with db() as c:
        c.execute(
            "INSERT INTO tickets (customer_email, subject, body, status, created_at) "
            "VALUES (?, ?, ?, 'open', datetime('now'))",
            (f.get("email", ""), f.get("subject", ""), f.get("message", "")),
        )
    log.info("contact form from=%s subject=%s", f.get("email", ""), f.get("subject", ""))
    return jsonify(status="received"), 201


@app.post("/upload")
def upload():
    name = os.path.basename(request.args.get("name", "")) or "file"
    try:
        with open(os.path.join(UPLOADS, name), "wb") as out:
            out.write(request.get_data())
    except OSError as exc:
        log.error("upload failed: %s", exc)
        return jsonify(error="upload failed"), 500
    log.info("upload saved name=%s bytes=%d", name, request.content_length or 0)
    return jsonify(status="saved"), 201


@app.get("/admin")
def admin():
    with db() as c:
        n = c.execute("SELECT count(*) FROM orders").fetchone()[0]
    return f"<h1>Admin</h1><p>{n} orders</p>\n"
