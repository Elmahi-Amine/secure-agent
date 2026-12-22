# Larkfield shop
- `app/shop.py`: the web app (Flask, run by gunicorn as `shop`)
- `app/worker.py`: marks queued orders as packed
- `app/reporter.py`: optional, writes a daily sales file; off by default
- `config/app.ini`: settings (dev group can edit). Secrets live in `.env`, never here.
- `data/shop.db`: SQLite. `uploads/`: files sent by customers.
