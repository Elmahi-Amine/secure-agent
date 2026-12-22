"""Marks queued orders as packed, every 10 seconds."""
import sqlite3
import time

while True:
    try:
        with sqlite3.connect("/srv/shop/data/shop.db", timeout=5) as c:
            done = c.execute("UPDATE orders SET status = 'packed' WHERE status = 'queued'").rowcount
        line = f"packed {done} orders" if done else None
    except sqlite3.Error as exc:
        line = f"ERROR {exc}"
    if line:
        with open("/var/log/app/worker.log", "a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
    time.sleep(10)
