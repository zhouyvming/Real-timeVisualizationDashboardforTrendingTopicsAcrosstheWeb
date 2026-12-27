import json
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.app as backend_app
import generate_deliverables as g
from backend.app import AutoArchiveScheduler


class _FakeRunner:
    def __init__(self):
        self.started = []

    def status(self):
        return {"running": False}

    def start(self, date_str=None):
        self.started.append(date_str)
        return True


def test_auto_archive_scheduler_updates_and_triggers(tmp_path):
    runner = _FakeRunner()
    scheduler = AutoArchiveScheduler(runner, root=tmp_path, enabled=True, run_on_start=False)

    status = scheduler.status()
    assert status["enabled"] is True
    assert status["interval_minutes"] == 10
    assert status["mode"] == "in-process"
    assert "仅在本项目运行期间生效" in status["note"]

    scheduler.update(minutes=15)
    assert scheduler.status()["interval_minutes"] == 15

    scheduler.update(enabled=False)
    assert scheduler.status()["enabled"] is False

    with pytest.raises(ValueError):
        scheduler.update(minutes=0)

    assert scheduler.trigger_now() is True
    assert runner.started == [None]


def test_auto_archive_scheduler_runs_on_start(tmp_path):
    runner = _FakeRunner()
    scheduler = AutoArchiveScheduler(runner, interval_minutes=30, root=tmp_path, enabled=True, run_on_start=True)

    scheduler.start()
    try:
        for _ in range(50):
            status = scheduler.status()
            if runner.started and status["next_run_at"]:
                break
            time.sleep(0.05)
        assert runner.started == [None]
        assert status["last_trigger_at"]
        assert status["next_run_at"]
    finally:
        scheduler.stop()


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


def test_list_history_reads_summary_and_files(tmp_path):
    from backend import db as store

    db_path = tmp_path / "data" / "hotsearch.db"
    store.save_report_summary(
        {
            "date": "2026-06-15",
            "rows": 10,
            "weibo": 6,
            "douyin": 4,
            "archive_weibo": 1,
            "sources": ["全网热搜监测页"],
            "generated_at": "2026-06-15 10:00:00",
            "html": "report.html",
        },
        db_path=db_path,
    )
    report_file = tmp_path / "report.html"
    report_file.write_text("<html></html>", encoding="utf-8")
    note_file = tmp_path / "数据来源与口径.txt"
    note_file.write_text("note", encoding="utf-8")
    store.save_report_files("2026-06-15", [report_file, note_file], db_path=db_path)

    entries = backend_app.list_history(tmp_path)

    assert len(entries) == 1
    assert entries[0]["date"] == "2026-06-15"
    assert entries[0]["summary"]["rows"] == 10
    names = [item["name"] for item in entries[0]["files"]]
    assert "report.html" in names
    assert all(item["url"].startswith("/files/2026-06-15/") for item in entries[0]["files"])


def test_dashboard_http_endpoints(tmp_path):
    from backend import db as store

    db_path = tmp_path / "data" / "hotsearch.db"
    report_file = tmp_path / "report.html"
    report_file.write_text("<h1>ok</h1>", encoding="utf-8")
    store.save_report_summary({"date": "2026-06-15", "rows": 1, "weibo": 1, "douyin": 0, "html": "report.html"}, db_path=db_path)
    store.save_report_files("2026-06-15", [report_file], db_path=db_path)

    class FakeCollector:
        def snapshot(self):
            return {"updated_at": "2026-06-15 10:00:00", "items": [], "stats": {"total": 0}, "interval": 60, "error": ""}

        def refresh(self):
            return True

    runner = _FakeRunner()
    app = backend_app.create_app(
        root=tmp_path,
        collector=FakeCollector(),
        runner=runner,
        log_handler=backend_app.MemoryLogHandler(),
        start_collector=False,
    )
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "实时热点大屏" in response.text

        response = client.get("/api/realtime")
        assert response.json()["stats"]["total"] == 0

        response = client.get("/api/status")
        assert response.status_code == 200
        payload = response.json()
        assert "auto_archive" in payload
        assert "schedule" not in payload
        assert payload["history_count"] == 1
        assert payload["latest"]["date"] == "2026-06-15"
        assert payload["latest"]["files"] == [
            {"name": "report.html", "ext": "html", "size": len("<h1>ok</h1>"), "url": "/files/2026-06-15/report.html"}
        ]

        response = client.post("/api/auto-archive", json={"minutes": 15})
        assert response.status_code == 200
        assert response.json()["auto_archive"]["interval_minutes"] == 15

        response = client.post("/api/auto-archive", json={"enabled": False})
        assert response.status_code == 200
        assert response.json()["auto_archive"]["enabled"] is False

        response = client.post("/api/auto-archive", json={"minutes": 0})
        assert response.status_code == 400

        response = client.get("/files/2026-06-15/report.html")
        assert response.status_code == 200
        assert "<h1>ok</h1>" in response.text

        response = client.get("/files/2026-06-15/..%2F..%2Fsecret.txt")
        assert response.status_code == 404

        response = client.post("/api/run", json={})
        assert response.status_code == 202
        assert runner.started == [None]

        response = client.post("/api/run", json={"date": "bad"})
        assert response.status_code == 400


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


def test_run_pipeline_rejects_concurrent_run(tmp_path):
    lock_dir = tmp_path / "logs"
    lock_dir.mkdir(parents=True)
    (lock_dir / ".pipeline.lock").write_text(str(os.getpid()), encoding="utf-8")

    with pytest.raises(g.PipelineBusyError):
        g.run_pipeline(
            root=tmp_path,
            date_str="2026-06-15",
            fetch_monitor=lambda date_str, raw_dir: [],
            fetch_archive=lambda date_str, raw_dir: None,
        )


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
    assert store.get_db_stats(db_path)["reports"] == 0
