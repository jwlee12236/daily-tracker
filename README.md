# Daily Tracker

A habit and energy tracking app with a FastAPI backend, SQLite database, and a browser-based frontend.

## Setup

1. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

2. **Run the server**
   ```bash
   python app.py
   ```

3. **Open in browser**
   ```
   http://localhost:8000
   ```

That's it. The SQLite database (`tracker.db`) is created automatically on first run.

---

## Features

- **Log** — daily entry with stars, pills, and number inputs per metric
- **History** — last 60 entries as a table, with full notes search
- **Charts** — line graph per metric over 7 / 14 / 30 / 90 days
- **Heatmap** — Pearson correlation matrix showing what affects what (unlocks at 7+ days)
- **Summary** — 7-day vs all-time averages, streaks, and weekly AI digest
- **Metrics** — add or remove custom tracking fields at any time

---

## Weekly AI digest (optional)

Set your Anthropic API key before starting the server:

```bash
# Mac / Linux
export ANTHROPIC_API_KEY=sk-ant-...
python app.py

# Windows (PowerShell)
$env:ANTHROPIC_API_KEY="sk-ant-..."
python app.py
```

Then click **Generate weekly digest** in the Summary tab. It reads your last 7 days of data and writes a short, plain-English coaching summary.

---

## API

The auto-generated API docs are at `http://localhost:8000/api/docs` when the server is running.

Key endpoints:

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/entries` | List all entries |
| POST | `/api/entries` | Create or update an entry |
| GET | `/api/entries/{date}` | Get a single entry |
| DELETE | `/api/entries/{date}` | Delete an entry |
| GET | `/api/metrics` | List active metrics |
| POST | `/api/metrics` | Create a custom metric |
| DELETE | `/api/metrics/{key}` | Deactivate a metric |
| GET | `/api/analytics/timeseries` | Time series data for charts |
| GET | `/api/analytics/correlations` | Correlation matrix |
| GET | `/api/search?q=...` | Search notes |
| GET | `/api/digest` | Get latest digest |
| POST | `/api/digest/generate` | Generate new AI digest |

---

## Project structure

```
tracker/
├── app.py          ← FastAPI backend, all routes, DB setup
├── tracker.db      ← SQLite database (auto-created)
├── requirements.txt
├── README.md
└── static/
    └── index.html  ← Full frontend (HTML + JS, talks to API)
```
