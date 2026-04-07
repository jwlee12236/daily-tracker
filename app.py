"""
Daily Tracker — FastAPI + SQLite backend
Run: python app.py
Then open: http://localhost:8000
"""

import sqlite3
import json
import os
import math
from datetime import date, datetime, timedelta
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

try:
    import anthropic
    ANTHROPIC_AVAILABLE = True
except ImportError:
    ANTHROPIC_AVAILABLE = False

# ── Config ────────────────────────────────────────────────────────────────────

DB_PATH = Path(__file__).parent / "tracker.db"
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

app = FastAPI(title="Daily Tracker", docs_url="/api/docs")

# ── Database ──────────────────────────────────────────────────────────────────

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn

@contextmanager
def db():
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def init_db():
    with db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS entries (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                date        TEXT UNIQUE NOT NULL,
                notes       TEXT DEFAULT '',
                created_at  TEXT DEFAULT (datetime('now')),
                updated_at  TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS metrics (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                key          TEXT UNIQUE NOT NULL,
                label        TEXT NOT NULL,
                type         TEXT NOT NULL CHECK(type IN ('stars','float','pills')),
                min_val      REAL NOT NULL DEFAULT 1,
                max_val      REAL NOT NULL DEFAULT 5,
                options      TEXT DEFAULT NULL,
                position     INTEGER DEFAULT 0,
                active       INTEGER DEFAULT 1,
                created_at   TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS readings (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_id   INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
                metric_key TEXT NOT NULL,
                value      REAL NOT NULL
            );

            CREATE UNIQUE INDEX IF NOT EXISTS ux_reading ON readings(entry_id, metric_key);

            CREATE TABLE IF NOT EXISTS digests (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                week_start TEXT NOT NULL,
                content    TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now'))
            );
        """)
        # Seed default metrics if none exist
        existing = conn.execute("SELECT COUNT(*) FROM metrics").fetchone()[0]
        if existing == 0:
            defaults = [
                ("sleep",    "Sleep",    "float", 0, 12, None, 0),
                ("exercise", "Exercise", "pills", 0,  3,
                 json.dumps(["None","Light","Moderate","Intense"]), 1),
                ("diet",     "Diet",     "stars", 1,  5, None, 2),
                ("energy",   "Energy",   "stars", 1,  5, None, 3),
                ("focus",    "Focus",    "stars", 1,  5, None, 4),
                ("mood",     "Mood",     "stars", 1,  5, None, 5),
            ]
            conn.executemany(
                "INSERT INTO metrics (key,label,type,min_val,max_val,options,position) VALUES (?,?,?,?,?,?,?)",
                defaults
            )

# ── Pydantic models ───────────────────────────────────────────────────────────

class ReadingIn(BaseModel):
    metric_key: str
    value: float

class EntryIn(BaseModel):
    date: str
    notes: Optional[str] = ""
    readings: list[ReadingIn]

class MetricIn(BaseModel):
    key: str
    label: str
    type: str
    min_val: float = 1
    max_val: float = 5
    options: Optional[list[str]] = None

# ── Helper ────────────────────────────────────────────────────────────────────

def row_to_dict(row):
    return dict(row) if row else None

def serialize_metric(row):
    d = dict(row)
    if d.get("options"):
        d["options"] = json.loads(d["options"])
    return d

# ── API: Metrics ──────────────────────────────────────────────────────────────

@app.get("/api/metrics")
def list_metrics():
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM metrics WHERE active=1 ORDER BY position, id"
        ).fetchall()
        return [serialize_metric(r) for r in rows]

@app.post("/api/metrics", status_code=201)
def create_metric(m: MetricIn):
    with db() as conn:
        existing = conn.execute(
            "SELECT id FROM metrics WHERE key=?", (m.key,)
        ).fetchone()
        if existing:
            raise HTTPException(400, f"Metric key '{m.key}' already exists")
        pos = conn.execute("SELECT COALESCE(MAX(position),0)+1 FROM metrics").fetchone()[0]
        conn.execute(
            "INSERT INTO metrics (key,label,type,min_val,max_val,options,position) VALUES (?,?,?,?,?,?,?)",
            (m.key, m.label, m.type, m.min_val, m.max_val,
             json.dumps(m.options) if m.options else None, pos)
        )
        return {"status": "created", "key": m.key}

@app.delete("/api/metrics/{key}")
def delete_metric(key: str):
    with db() as conn:
        conn.execute("UPDATE metrics SET active=0 WHERE key=?", (key,))
        return {"status": "deactivated"}

# ── API: Entries ──────────────────────────────────────────────────────────────

@app.get("/api/entries")
def list_entries(limit: int = Query(60, ge=1, le=365)):
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM entries ORDER BY date DESC LIMIT ?", (limit,)
        ).fetchall()
        result = []
        for row in rows:
            entry = dict(row)
            readings = conn.execute(
                "SELECT metric_key, value FROM readings WHERE entry_id=?",
                (entry["id"],)
            ).fetchall()
            entry["readings"] = {r["metric_key"]: r["value"] for r in readings}
            result.append(entry)
        return result

@app.get("/api/entries/{date_str}")
def get_entry(date_str: str):
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM entries WHERE date=?", (date_str,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "No entry for that date")
        entry = dict(row)
        readings = conn.execute(
            "SELECT metric_key, value FROM readings WHERE entry_id=?",
            (entry["id"],)
        ).fetchall()
        entry["readings"] = {r["metric_key"]: r["value"] for r in readings}
        return entry

@app.post("/api/entries", status_code=201)
def upsert_entry(entry: EntryIn):
    with db() as conn:
        existing = conn.execute(
            "SELECT id FROM entries WHERE date=?", (entry.date,)
        ).fetchone()
        if existing:
            entry_id = existing["id"]
            conn.execute(
                "UPDATE entries SET notes=?, updated_at=datetime('now') WHERE id=?",
                (entry.notes, entry_id)
            )
        else:
            cur = conn.execute(
                "INSERT INTO entries (date, notes) VALUES (?,?)",
                (entry.date, entry.notes)
            )
            entry_id = cur.lastrowid

        for r in entry.readings:
            conn.execute(
                "INSERT INTO readings (entry_id, metric_key, value) VALUES (?,?,?) "
                "ON CONFLICT(entry_id, metric_key) DO UPDATE SET value=excluded.value",
                (entry_id, r.metric_key, r.value)
            )
        return {"status": "saved", "entry_id": entry_id, "date": entry.date}

@app.delete("/api/entries/{date_str}")
def delete_entry(date_str: str):
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM entries WHERE date=?", (date_str,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Entry not found")
        conn.execute("DELETE FROM entries WHERE id=?", (row["id"],))
        return {"status": "deleted"}

# ── API: Search notes ─────────────────────────────────────────────────────────

@app.get("/api/search")
def search_notes(q: str = Query(..., min_length=2)):
    with db() as conn:
        rows = conn.execute(
            "SELECT date, notes FROM entries WHERE notes LIKE ? ORDER BY date DESC LIMIT 20",
            (f"%{q}%",)
        ).fetchall()
        return [dict(r) for r in rows]

# ── API: Analytics ────────────────────────────────────────────────────────────

@app.get("/api/analytics/timeseries")
def timeseries(days: int = Query(30, ge=7, le=365)):
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    with db() as conn:
        entries = conn.execute(
            "SELECT id, date FROM entries WHERE date >= ? ORDER BY date",
            (cutoff,)
        ).fetchall()
        if not entries:
            return []

        result = []
        for entry in entries:
            readings = conn.execute(
                "SELECT metric_key, value FROM readings WHERE entry_id=?",
                (entry["id"],)
            ).fetchall()
            row = {"date": entry["date"]}
            for r in readings:
                row[r["metric_key"]] = r["value"]
            result.append(row)
        return result

@app.get("/api/analytics/correlations")
def correlations():
    with db() as conn:
        entries = conn.execute(
            "SELECT id, date FROM entries ORDER BY date"
        ).fetchall()
        if len(entries) < 7:
            return {"error": "Need at least 7 entries", "count": len(entries)}

        # Build metric → [values] mapping (aligned by entry)
        metrics = conn.execute(
            "SELECT key FROM metrics WHERE active=1"
        ).fetchall()
        metric_keys = [m["key"] for m in metrics]

        data = {k: [] for k in metric_keys}
        for entry in entries:
            readings = {
                r["metric_key"]: r["value"]
                for r in conn.execute(
                    "SELECT metric_key, value FROM readings WHERE entry_id=?",
                    (entry["id"],)
                ).fetchall()
            }
            for k in metric_keys:
                data[k].append(readings.get(k))

        # Pearson r — skip None values pairwise
        def pearson(a, b):
            pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
            if len(pairs) < 5:
                return None
            n = len(pairs)
            ma = sum(x for x,_ in pairs) / n
            mb = sum(y for _,y in pairs) / n
            num = sum((x-ma)*(y-mb) for x,y in pairs)
            da = math.sqrt(sum((x-ma)**2 for x,_ in pairs))
            db = math.sqrt(sum((y-mb)**2 for _,y in pairs))
            return round(num / (da * db), 3) if da and db else 0

        matrix = {}
        for a in metric_keys:
            matrix[a] = {}
            for b in metric_keys:
                matrix[a][b] = pearson(data[a], data[b])

        return {"matrix": matrix, "keys": metric_keys, "n": len(entries)}

# ── API: AI weekly digest ─────────────────────────────────────────────────────

@app.get("/api/digest")
def get_digest():
    """Return most recent stored digest."""
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM digests ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else {"content": None}

@app.post("/api/digest/generate")
def generate_digest():
    """Generate a new AI weekly digest from the last 7 days of data."""
    if not ANTHROPIC_AVAILABLE:
        raise HTTPException(503, "anthropic package not installed")
    if not ANTHROPIC_API_KEY:
        raise HTTPException(503, "ANTHROPIC_API_KEY environment variable not set")

    cutoff = (date.today() - timedelta(days=7)).isoformat()
    with db() as conn:
        entries = conn.execute(
            "SELECT e.date, e.notes, r.metric_key, r.value "
            "FROM entries e JOIN readings r ON r.entry_id = e.id "
            "WHERE e.date >= ? ORDER BY e.date",
            (cutoff,)
        ).fetchall()

        if not entries:
            raise HTTPException(400, "No entries in the last 7 days")

        metrics_meta = {
            m["key"]: m for m in conn.execute("SELECT * FROM metrics").fetchall()
        }

    # Organise entries
    days = {}
    for row in entries:
        d = row["date"]
        if d not in days:
            days[d] = {"date": d, "notes": row["notes"], "readings": {}}
        days[d]["readings"][row["metric_key"]] = row["value"]

    summary_lines = []
    for d, info in sorted(days.items()):
        parts = []
        for k, v in info["readings"].items():
            meta = metrics_meta.get(k)
            label = meta["label"] if meta else k
            if k == "sleep":
                parts.append(f"{label}: {v}h")
            elif k == "exercise":
                opts = json.loads(meta["options"]) if meta and meta["options"] else []
                val_str = opts[int(v)] if opts and int(v) < len(opts) else str(v)
                parts.append(f"{label}: {val_str}")
            else:
                parts.append(f"{label}: {v}/5")
        note_str = f" | Note: {info['notes']}" if info["notes"] else ""
        summary_lines.append(f"{d}: {', '.join(parts)}{note_str}")

    data_str = "\n".join(summary_lines)

    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    message = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=600,
        messages=[{
            "role": "user",
            "content": f"""You are a thoughtful personal coach reviewing someone's weekly habit and energy data.

Here is their data for the past 7 days:

{data_str}

Write a concise weekly digest (3-4 short paragraphs) that:
1. Calls out the most notable patterns or trends (positive and negative)
2. Highlights any correlations worth noticing (e.g. sleep affecting energy)
3. Offers 1-2 specific, actionable suggestions for next week
4. Ends with one genuine encouragement

Be warm but direct. No bullet points — write in flowing prose. Keep it under 250 words."""
        }]
    )

    content = message.content[0].text
    week_start = min(days.keys())

    with db() as conn:
        conn.execute(
            "INSERT INTO digests (week_start, content) VALUES (?,?)",
            (week_start, content)
        )

    return {"content": content, "week_start": week_start}

# ── Serve frontend ────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def serve_frontend():
    html_path = Path(__file__).parent / "static" / "index.html"
    return HTMLResponse(html_path.read_text())

# ── Boot ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    init_db()
    print("\n  Daily Tracker running at http://localhost:8000")
    print("  API docs at http://localhost:8000/api/docs\n")
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
