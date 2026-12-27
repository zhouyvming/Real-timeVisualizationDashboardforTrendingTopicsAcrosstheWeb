import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT / "data" / "hotsearch.db"
MAX_REALTIME_BATCHES = 500

SCHEMA = """
CREATE TABLE IF NOT EXISTS realtime_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fetched_at TEXT NOT NULL,
    interval_seconds INTEGER NOT NULL DEFAULT 60,
    error TEXT DEFAULT '',
    total INTEGER DEFAULT 0,
    weibo INTEGER DEFAULT 0,
    douyin INTEGER DEFAULT 0,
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

CREATE TABLE IF NOT EXISTS reports (
    date TEXT PRIMARY KEY,
    rows INTEGER DEFAULT 0,
    weibo INTEGER DEFAULT 0,
    douyin INTEGER DEFAULT 0,
    archive_weibo INTEGER DEFAULT 0,
    sources_json TEXT DEFAULT '[]',
    generated_at TEXT DEFAULT '',
    output_dir TEXT DEFAULT '',
    html_path TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS daily_topics (
    date TEXT NOT NULL,
    platform TEXT NOT NULL,
    title TEXT NOT NULL,
    record_time TEXT NOT NULL,
    hour INTEGER DEFAULT 0,
    label TEXT DEFAULT '无',
    link TEXT DEFAULT '',
    category TEXT DEFAULT '其他热点',
    source TEXT DEFAULT '',
    weibo_category TEXT DEFAULT '',
    max_heat INTEGER,
    rank INTEGER,
    PRIMARY KEY (date, platform, title)
);

CREATE INDEX IF NOT EXISTS idx_daily_topics_date ON daily_topics(date);
"""


@contextmanager
def db_session(db_path=DEFAULT_DB_PATH):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path=DEFAULT_DB_PATH):
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA)
    return Path(db_path)


def save_realtime_snapshot(snapshot, db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    stats = snapshot.get("stats") or {}
    items = snapshot.get("items") or []
    with db_session(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO realtime_batches(fetched_at, interval_seconds, error, total, weibo, douyin, categories_json, keywords_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(snapshot.get("updated_at") or ""),
                int(snapshot.get("interval") or 60),
                str(snapshot.get("error") or ""),
                int(stats.get("total") or 0),
                int(stats.get("weibo") or 0),
                int(stats.get("douyin") or 0),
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
    weibo = sorted(
        [item for item in items if item["platform"] == "微博"],
        key=lambda x: (-x["heat"], x["rank"] if isinstance(x["rank"], int) else 999, x["title"]),
    )
    douyin = sorted(
        [item for item in items if item["platform"] == "抖音"],
        key=lambda x: (-x["heat"], x["title"]),
    )
    try:
        categories = json.loads(batch["categories_json"] or "[]")
    except Exception:
        categories = []
    try:
        keywords = json.loads(batch["keywords_json"] or "[]")
    except Exception:
        keywords = []
    return {
        "updated_at": batch["fetched_at"],
        "last_success_at": batch["fetched_at"],
        "interval": batch["interval_seconds"],
        "error": batch["error"] or "",
        "items": items,
        "top_weibo": weibo[:20],
        "top_douyin": douyin[:20],
        "stats": {
            "total": batch["total"],
            "weibo": batch["weibo"],
            "douyin": batch["douyin"],
            "categories": categories,
            "keywords": keywords,
        },
    }


def save_report_summary(summary, db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO reports(date, rows, weibo, douyin, archive_weibo, sources_json, generated_at, output_dir, html_path)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET
                rows = excluded.rows,
                weibo = excluded.weibo,
                douyin = excluded.douyin,
                archive_weibo = excluded.archive_weibo,
                sources_json = excluded.sources_json,
                generated_at = excluded.generated_at,
                output_dir = excluded.output_dir,
                html_path = excluded.html_path
            """,
            (
                str(summary.get("date") or ""),
                int(summary.get("rows") or 0),
                int(summary.get("weibo") or 0),
                int(summary.get("douyin") or 0),
                int(summary.get("archive_weibo") or 0),
                json.dumps(summary.get("sources") or [], ensure_ascii=False),
                str(summary.get("generated_at") or ""),
                str(summary.get("output_dir") or ""),
                str(summary.get("html") or ""),
            ),
        )


def _report_row_to_summary(row):
    try:
        sources = json.loads(row["sources_json"] or "[]")
    except Exception:
        sources = []
    return {
        "date": row["date"],
        "rows": row["rows"],
        "weibo": row["weibo"],
        "douyin": row["douyin"],
        "archive_weibo": row["archive_weibo"],
        "sources": sources,
        "generated_at": row["generated_at"],
        "output_dir": row["output_dir"],
        "html": row["html_path"],
    }


def get_report_summaries(db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    with db_session(db_path) as conn:
        rows = conn.execute("SELECT * FROM reports ORDER BY date DESC").fetchall()
    return {row["date"]: _report_row_to_summary(row) for row in rows}


def save_daily_topics(df, date_str, db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    records = []
    for row in df.to_dict("records"):
        heat = row.get("最高热度")
        rank = row.get("可解析榜单排名")
        records.append(
            (
                date_str,
                str(row.get("平台") or ""),
                str(row.get("标题") or ""),
                str(row.get("记录时间") or ""),
                int(row.get("小时") or 0),
                str(row.get("标签") or "无"),
                str(row.get("链接") or ""),
                str(row.get("主题分类") or "其他热点"),
                str(row.get("主数据源") or ""),
                "" if pd.isna(row.get("微博分类")) else str(row.get("微博分类") or ""),
                None if pd.isna(heat) else int(heat),
                None if pd.isna(rank) else int(rank),
            )
        )
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM daily_topics WHERE date = ?", (date_str,))
        conn.executemany(
            "INSERT OR REPLACE INTO daily_topics"
            "(date, platform, title, record_time, hour, label, link, category, source, weibo_category, max_heat, rank) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            records,
        )
    return len(records)


def get_db_stats(db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    with db_session(db_path) as conn:
        return {
            "batches": conn.execute("SELECT COUNT(*) FROM realtime_batches").fetchone()[0],
            "realtime_items": conn.execute("SELECT COUNT(*) FROM realtime_items").fetchone()[0],
            "reports": conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0],
            "daily_topics": conn.execute("SELECT COUNT(*) FROM daily_topics").fetchone()[0],
        }


def sync_reports_from_output(root, db_path=DEFAULT_DB_PATH):
    output_root = Path(root) / "output"
    if not output_root.exists():
        return 0
    existing = get_report_summaries(db_path)
    added = 0
    for date_dir in sorted(output_root.iterdir()):
        if not date_dir.is_dir() or date_dir.name in existing:
            continue
        summary_path = date_dir / "summary.json"
        if not summary_path.exists():
            continue
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not summary.get("date"):
            summary["date"] = date_dir.name
        save_report_summary(summary, db_path=db_path)
        added += 1
    return added
