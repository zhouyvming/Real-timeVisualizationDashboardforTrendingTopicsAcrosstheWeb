import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

import backend.app as backend_app


def test_realtime_collector_builds_snapshot_and_keeps_last_good_data(tmp_path):
    rows = [
        {"source": "微", "title": "微博话题A", "link": "https://x/a", "time": "时间：2026-06-15 10:00:00", "label": "热", "heat": 1000, "rank": 1},
        {"source": "抖", "title": "抖音话题B", "link": "https://x/b", "time": "时间：2026-06-15 10:00:00", "label": "", "heat": 2000, "rank": None},
        {"source": "抖", "title": "抖音话题B", "link": "https://x/b", "time": "时间：2026-06-15 10:00:00", "label": "", "heat": 1500, "rank": None},
    ]
    calls = {"count": 0}

    def fetcher():
        calls["count"] += 1
        if calls["count"] == 1:
            return rows, ""
        raise RuntimeError("network down")

    collector = backend_app.RealtimeCollector(interval=60, root=tmp_path, fetcher=fetcher)

    assert collector.refresh() is True
    snapshot = collector.snapshot()
    assert snapshot["stats"]["total"] == 2
    assert snapshot["stats"]["weibo"] == 1
    assert snapshot["stats"]["douyin"] == 1
    assert snapshot["top_weibo"][0]["title"] == "微博话题A"
    assert snapshot["top_douyin"][0]["heat"] == 2000
    assert snapshot["items"][0]["category"]

    assert collector.refresh() is False
    failed = collector.snapshot()
    assert len(failed["items"]) == 2
    assert "network down" in failed["error"]


def test_dashboard_http_endpoints(tmp_path):
    class FakeCollector:
        def __init__(self):
            self.refreshed = 0

        def snapshot(self):
            return {"updated_at": "2026-06-15 10:00:00", "items": [], "stats": {"total": 0}, "interval": 60, "error": ""}

        def refresh(self):
            self.refreshed += 1
            return True

    collector = FakeCollector()
    app = backend_app.create_app(
        root=tmp_path,
        collector=collector,
        log_handler=backend_app.MemoryLogHandler(),
        start_collector=False,
    )
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "实时热点大屏" in response.text

        response = client.get("/api/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert set(response.json()["db"]) == {"batches", "realtime_items"}

        response = client.get("/api/realtime")
        assert response.json()["stats"]["total"] == 0

        response = client.post("/api/realtime/refresh")
        assert response.status_code == 200
        assert response.json()["ok"] is True
        assert collector.refreshed == 1

        response = client.get("/api/logs")
        assert response.status_code == 200
        assert set(response.json()) == {"live", "file"}

        for method, path in (
            ("get", "/api/status"),
            ("get", "/api/history"),
            ("post", "/api/run"),
            ("post", "/api/auto-archive"),
            ("get", "/files/2026-06-15/report.html"),
        ):
            response = getattr(client, method)(path)
            assert response.status_code == 404, (method, path)


def test_sqlite_realtime_snapshot_roundtrip(tmp_path):
    from backend import db as store

    db_path = tmp_path / "data" / "hotsearch.db"
    snapshot = {
        "updated_at": "2026-06-15 10:00:00",
        "interval": 60,
        "error": "",
        "items": [
            {"platform": "微博", "title": "微博A", "heat": 100, "rank": 1, "label": "热", "category": "社会民生", "link": "https://x/a", "fetched_at": "2026-06-15 10:00:00"},
            {"platform": "抖音", "title": "抖音B", "heat": 200, "rank": None, "label": "无", "category": "娱乐明星", "link": "https://x/b", "fetched_at": "2026-06-15 10:00:00"},
        ],
        "stats": {
            "total": 2,
            "weibo": 1,
            "douyin": 1,
            "categories": [{"name": "社会民生", "weibo": 1, "douyin": 0}],
            "keywords": [["微博A", 1]],
        },
    }

    batch_id = store.save_realtime_snapshot(snapshot, db_path=db_path)
    loaded = store.get_latest_snapshot(db_path)

    assert batch_id == 1
    assert db_path.parent.name == "data"
    assert loaded["updated_at"] == "2026-06-15 10:00:00"
    assert loaded["stats"]["total"] == 2
    assert loaded["top_weibo"][0]["title"] == "微博A"
    assert loaded["top_douyin"][0]["title"] == "抖音B"
    assert loaded["stats"]["keywords"] == [["微博A", 1]]


def test_realtime_collector_persists_snapshot_to_sqlite(tmp_path):
    from backend import db as store

    rows = [
        {"source": "微", "title": "微博A", "link": "https://x/a", "time": "时间：2026-06-15 10:00:00", "label": "热", "heat": 100, "rank": 1},
        {"source": "抖", "title": "抖音B", "link": "https://x/b", "time": "时间：2026-06-15 10:00:00", "label": "", "heat": 200, "rank": None},
    ]
    collector = backend_app.RealtimeCollector(interval=60, root=tmp_path, fetcher=lambda: (rows, ""))

    assert collector.refresh() is True
    db_path = tmp_path / "data" / "hotsearch.db"
    assert db_path.exists()
    loaded = store.get_latest_snapshot(db_path)
    assert loaded["stats"]["total"] == 2
    assert loaded["top_douyin"][0]["heat"] == 200


def test_build_realtime_snapshot_supports_multiple_platforms():
    rows = [
        {"source": "微", "title": "微博A", "link": "https://x/a", "time": "时间：2026-06-15 10:00:00", "label": "", "heat": 100, "rank": 1},
        {"source": "百", "title": "百度B", "link": "https://x/b", "time": "时间：2026-06-15 10:00:00", "label": "热", "heat": 200, "rank": 1},
        {"source": "头", "title": "头条C", "link": "https://x/c", "time": "时间：2026-06-15 10:00:00", "label": "", "heat": 300, "rank": 2},
    ]

    snapshot = backend_app.build_realtime_snapshot(rows)

    assert snapshot["platforms"] == ["微博", "百度", "头条"]
    assert [item["name"] for item in snapshot["stats"]["platforms"]] == ["微博", "百度", "头条"]
    assert snapshot["tops"]["百度"][0]["title"] == "百度B"
    assert snapshot["stats"]["total"] == 3
    assert snapshot["stats"]["weibo"] == 1
    assert snapshot["stats"]["douyin"] == 0


def test_tail_file_reads_only_last_lines(tmp_path):
    log_path = tmp_path / "app.log"
    lines = [f"line-{i:04d}" for i in range(5000)] + ["最后一行"]
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    tailed = backend_app.tail_file(log_path, max_lines=120)

    assert len(tailed) == 120
    assert tailed[0] == "line-4881"
    assert tailed[-1] == "最后一行"
    assert backend_app.tail_file(tmp_path / "missing.log") == []


def test_init_db_only_creates_realtime_tables(tmp_path):
    from backend import db as store

    db_path = tmp_path / "data" / "hotsearch.db"
    store.init_db(db_path)

    conn = sqlite3.connect(db_path)
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()

    assert {table for table in tables if not table.startswith("sqlite_")} == {"realtime_batches", "realtime_items"}


def test_init_db_drops_legacy_report_tables(tmp_path):
    from backend import db as store

    db_path = tmp_path / "data" / "hotsearch.db"
    db_path.parent.mkdir(parents=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            "CREATE TABLE reports (date TEXT PRIMARY KEY);"
            "CREATE TABLE daily_topics (date TEXT, title TEXT);"
            "CREATE TABLE report_files (date TEXT, filename TEXT, content BLOB);"
            "INSERT INTO report_files VALUES ('2026-06-15', 'report.html', X'00');"
        )
        conn.commit()
    finally:
        conn.close()

    store.init_db(db_path)

    conn = sqlite3.connect(db_path)
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    assert {table for table in tables if not table.startswith("sqlite_")} == {"realtime_batches", "realtime_items"}


def test_init_db_recovers_when_database_file_removed(tmp_path):
    from backend import db as store

    db_path = tmp_path / "data" / "hotsearch.db"
    store.init_db(db_path)
    assert db_path.exists()
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()

    store.init_db(db_path)

    assert db_path.exists()
    assert store.get_db_stats(db_path) == {"batches": 0, "realtime_items": 0}
