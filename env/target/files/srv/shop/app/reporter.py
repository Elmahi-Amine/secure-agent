"""Writes a sales file to [reporter] output_dir, then sleeps. Fails fast if the folder is missing."""
import configparser
import os
import sqlite3
import sys
import time

cfg = configparser.ConfigParser()
cfg.read("/srv/shop/config/app.ini")
out_dir = cfg["reporter"]["output_dir"]
if not os.path.isdir(out_dir):
    sys.exit(f"reporter: output_dir {out_dir} does not exist")
while True:
    with sqlite3.connect("/srv/shop/data/shop.db", timeout=5) as c:
        total = c.execute("SELECT count(*), sum(total_cents) FROM orders").fetchone()
    with open(os.path.join(out_dir, time.strftime("sales-%Y-%m-%d.txt")), "w") as f:
        f.write(f"orders={total[0]} cents={total[1]}\n")
    time.sleep(3600)
