import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT / "data" / "hotsearch.db"
MAX_REALTIME_BATCHES = 500
PLATFORM_ORDER = ["微博", "抖音", "百度", "头条", "B站"]
# Tables left behind by the former daily-report feature.
LEGACY_REPORT_TABLES = ("report_files", "daily_topics", "reports")
_INITIALIZED_DBS = set()
_INIT_LOCK = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS realtime_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fetched_at TEXT NOT NULL,
    interval_seconds INTEGER NOT NULL DEFAULT 60,
    error TEXT DEFAULT '',
    total INTEGER DEFAULT 0,
    weibo INTEGER DEFAULT 0,
    douyin INTEGER DEFAULT 0,
    platform_counts_json TEXT DEFAULT '[]',
    categories_json TEXT DEFAULT '[]',
    keywords_json TEXT DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS realtime_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL,
    platform TEXT NOT NULL,
    title TEXT NOT NULL,
    heat INTEGER DEFAULT 0,
    rank INTEGER,
    label TEXT DEFAULT '无',
    category TEXT DEFAULT '其他热点',
    link TEXT DEFAULT '',
    fetched_at TEXT DEFAULT '',
    FOREIGN KEY(batch_id) REFERENCES realtime_batches(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_realtime_items_batch ON realtime_items(batch_id);
"""


@contextmanager
def db_session(db_path=DEFAULT_DB_PATH):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_column(conn, table, column, ddl):
    columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def init_db(db_path=DEFAULT_DB_PATH):
    path = Path(db_path).resolve()
    key = str(path)
    if key in _INITIALIZED_DBS and path.exists():
        return path
    with _INIT_LOCK:
        if key in _INITIALIZED_DBS and path.exists():
            return path
        with db_session(path) as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            for table in LEGACY_REPORT_TABLES:
                conn.execute(f"DROP TABLE IF EXISTS {table}")
            conn.executescript(SCHEMA)
            _ensure_column(conn, "realtime_batches", "platform_counts_json", "platform_counts_json TEXT DEFAULT '[]'")
        _INITIALIZED_DBS.add(key)
    return path


def _normalize_platform_stats(stats, batch=None):
    raw = stats.get("platforms")
    if isinstance(raw, dict):
        raw = [{"name": name, "count": int(count or 0)} for name, count in raw.items()]
    if not raw and batch is not None:
        raw = [
            {"name": "微博", "count": int(batch["weibo"] or 0)},
            {"name": "抖音", "count": int(batch["douyin"] or 0)},
        ]
    if not raw:
        raw = []
    result = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        count = int(item.get("count") or 0)
        result.append({"name": name, "count": count})
    order = {name: index for index, name in enumerate(PLATFORM_ORDER)}
    result.sort(key=lambda item: (order.get(item["name"], 99), -item["count"]))
    total = int(stats.get("total") or sum(item["count"] for item in result) or 0)
    for item in result:
        item["share"] = round(item["count"] / total, 4) if total else 0
    return result


def save_realtime_snapshot(snapshot, db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    stats = snapshot.get("stats") or {}
    items = snapshot.get("items") or []
    platform_stats = _normalize_platform_stats(stats)
    platform_counts = {item["name"]: item["count"] for item in platform_stats}
    with db_session(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO realtime_batches(fetched_at, interval_seconds, error, total, weibo, douyin, platform_counts_json, categories_json, keywords_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(snapshot.get("updated_at") or ""),
                int(snapshot.get("interval") or 60),
                str(snapshot.get("error") or ""),
                int(stats.get("total") or 0),
                int(stats.get("weibo") or platform_counts.get("微博", 0)),
                int(stats.get("douyin") or platform_counts.get("抖音", 0)),
                json.dumps(platform_stats, ensure_ascii=False),
                json.dumps(stats.get("categories") or [], ensure_ascii=False),
                json.dumps(stats.get("keywords") or [], ensure_ascii=False),
            ),
        )
        batch_id = cursor.lastrowid
        conn.executemany(
            "INSERT INTO realtime_items(batch_id, platform, title, heat, rank, label, category, link, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    batch_id,
                    str(item.get("platform") or ""),
                    str(item.get("title") or ""),
                    int(item.get("heat") or 0),
                    item.get("rank"),
                    str(item.get("label") or "无"),
                    str(item.get("category") or "其他热点"),
                    str(item.get("link") or ""),
                    str(item.get("fetched_at") or ""),
                )
                for item in items
            ],
        )
        conn.execute(
            "DELETE FROM realtime_items WHERE batch_id NOT IN (SELECT id FROM realtime_batches ORDER BY id DESC LIMIT ?)",
            (MAX_REALTIME_BATCHES,),
        )
        conn.execute(
            "DELETE FROM realtime_batches WHERE id NOT IN (SELECT id FROM realtime_batches ORDER BY id DESC LIMIT ?)",
            (MAX_REALTIME_BATCHES,),
        )
    return batch_id


def get_latest_snapshot(db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    with db_session(db_path) as conn:
        batch = conn.execute("SELECT * FROM realtime_batches ORDER BY id DESC LIMIT 1").fetchone()
        if batch is None:
            return None
        rows = conn.execute(
            "SELECT platform, title, heat, rank, label, category, link, fetched_at "
            "FROM realtime_items WHERE batch_id = ? ORDER BY heat DESC, id ASC",
            (batch["id"],),
        ).fetchall()
    items = [dict(row) for row in rows]
    try:
        stored_stats = json.loads(batch["platform_counts_json"] or "[]")
    except Exception:
        stored_stats = []
    platform_stats = _normalize_platform_stats({"platforms": stored_stats, "total": batch["total"]}, batch=batch)
    platforms = [item["name"] for item in platform_stats]
    grouped = {name: [] for name in platforms}
    for item in items:
        grouped.setdefault(item["platform"], []).append(item)
    tops = {}
    for name, arr in grouped.items():
        tops[name] = sorted(
            arr,
            key=lambda x: (-x["heat"], x["rank"] if isinstance(x["rank"], int) else 999, x["title"]),
        )[:20]
    try:
        raw_categories = json.loads(batch["categories_json"] or "[]")
    except Exception:
        raw_categories = []
    categories = []
    for entry in raw_categories:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("counts"), dict):
            counts = {str(k): int(v or 0) for k, v in entry["counts"].items() if int(v or 0)}
            total = int(entry.get("total") or sum(counts.values()))
            categories.append({"name": str(entry.get("name") or "其他热点"), "total": total, "counts": counts})
        else:
            counts = {}
            for name in ("微博", "抖音"):
                value = int(entry.get(name) or 0)
                if value:
                    counts[name] = value
            categories.append({"name": str(entry.get("name") or "其他热点"), "total": sum(counts.values()), "counts": counts})
    try:
        keywords = json.loads(batch["keywords_json"] or "[]")
    except Exception:
        keywords = []
    counts = {item["name"]: item["count"] for item in platform_stats}
    return {
        "updated_at": batch["fetched_at"],
        "last_success_at": batch["fetched_at"],
        "interval": batch["interval_seconds"],
        "error": batch["error"] or "",
        "items": items,
        "platforms": platforms,
        "tops": tops,
        "top_weibo": tops.get("微博", []),
        "top_douyin": tops.get("抖音", []),
        "stats": {
            "total": batch["total"],
            "platforms": platform_stats,
            "weibo": counts.get("微博", 0),
            "douyin": counts.get("抖音", 0),
            "categories": categories,
            "keywords": keywords,
        },
    }


def get_db_stats(db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    with db_session(db_path) as conn:
        return {
            "batches": conn.execute("SELECT COUNT(*) FROM realtime_batches").fetchone()[0],
            "realtime_items": conn.execute("SELECT COUNT(*) FROM realtime_items").fetchone()[0],
        }
