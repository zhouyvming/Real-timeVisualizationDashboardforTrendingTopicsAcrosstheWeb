import json

import pytest
from fastapi.testclient import TestClient

import dashboard_server
import generate_deliverables as g
import scheduler


class _FakeCompleted:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_validate_time_accepts_and_rejects():
    assert scheduler.validate_time("23:30") == "23:30"
    assert scheduler.validate_time("00:05") == "00:05"
    for value in ("24:00", "9:30", "23:60", "", "abc"):
        try:
            scheduler.validate_time(value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"{value!r} should be rejected")


def test_build_task_command_uses_venv_python_when_present(tmp_path):
    venv_python = tmp_path / ".venv" / "Scripts" / "python.exe"
    venv_python.parent.mkdir(parents=True)
    venv_python.write_text("", encoding="utf-8")

    command = scheduler.build_task_command(tmp_path)

    assert str(venv_python) in command
    assert "scheduled_job.py" in command


def test_install_daily_task_builds_schtasks_command(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduler.sys, "platform", "win32")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return _FakeCompleted(0, "SUCCESS")

    result = scheduler.install_daily_task("23:30", root=tmp_path, run=fake_run)

    assert result["time"] == "23:30"
    assert result["task_name"] == scheduler.TASK_NAME
    create_call = next(call for call in calls if "/Create" in call)
    assert create_call[:4] == ["schtasks", "/Create", "/TN", scheduler.TASK_NAME]
    assert create_call[create_call.index("/SC") + 1] == "DAILY"
    assert create_call[create_call.index("/ST") + 1] == "23:30"
    assert any(call[0] == "powershell" for call in calls)


def test_install_interval_task_builds_minute_schedule(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduler.sys, "platform", "win32")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return _FakeCompleted(0, "SUCCESS")

    result = scheduler.install_interval_task(30, root=tmp_path, run=fake_run)

    assert result["interval_minutes"] == 30
    create_call = next(call for call in calls if "/Create" in call)
    assert create_call[create_call.index("/SC") + 1] == "MINUTE"
    assert create_call[create_call.index("/MO") + 1] == "30"
    assert create_call[create_call.index("/ST") + 1] == "00:00"


def test_validate_interval_accepts_and_rejects():
    assert scheduler.validate_interval("30") == 30
    for value in (0, -5, 1441, "abc"):
        try:
            scheduler.validate_interval(value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"{value!r} should be rejected")


def test_install_daily_task_raises_on_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduler.sys, "platform", "win32")

    def fake_run(args, **kwargs):
        return _FakeCompleted(1, "", "access denied")

    try:
        scheduler.install_daily_task("23:30", root=tmp_path, run=fake_run)
    except RuntimeError as exc:
        assert "access denied" in str(exc)
    else:
        raise AssertionError("should raise")


def test_get_task_status_parses_localized_output(monkeypatch):
    monkeypatch.setattr(scheduler.sys, "platform", "win32")
    output = "\n".join(
        [
            "任务名                                  : \\WeiboDouyinHotSearchAuto",
            "模式                                    : 就绪",
            "下次运行时间                            : 2026/12/28 23:30:00",
            "上次运行时间                            : 2026/12/27 23:30:00",
            "上次结果                                : 0",
            "计划类型                                : 一次性, 分钟",
            "要运行的任务                            : python.exe scheduled_job.py",
            "开始时间                                : 0:00:00",
            "重复: 每:                               0 小时， 30 分钟",
            "重复: 如果还在运行，停止:               已禁用",
        ]
    )

    def fake_run(args, **kwargs):
        return _FakeCompleted(0, output)

    status = scheduler.get_task_status(run=fake_run)

    assert status["installed"] is True
    assert status["next_run"] == "2026/12/28 23:30:00"
    assert status["status"] == "就绪"
    assert status["last_result"] == "0"
    assert status["start_time"] == "0:00:00"
    assert "30 分钟" in status["repeat"]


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

    collector = dashboard_server.RealtimeCollector(interval=60, root=tmp_path, fetcher=fetcher)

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
    date_dir = tmp_path / "output" / "2026-06-15"
    date_dir.mkdir(parents=True)
    (date_dir / "summary.json").write_text(json.dumps({"date": "2026-06-15", "rows": 10}), encoding="utf-8")
    (date_dir / "2026-06-15_微博抖音热搜可视化大屏.html").write_text("<html></html>", encoding="utf-8")
    (date_dir / "数据来源与口径.txt").write_text("note", encoding="utf-8")

    entries = dashboard_server.list_history(tmp_path)

    assert len(entries) == 1
    assert entries[0]["date"] == "2026-06-15"
    assert entries[0]["summary"]["rows"] == 10
    names = [item["name"] for item in entries[0]["files"]]
    assert "2026-06-15_微博抖音热搜可视化大屏.html" in names
    assert all(item["url"].startswith("/files/2026-06-15/") for item in entries[0]["files"])


def test_dashboard_http_endpoints(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "get_task_status", lambda *a, **k: {"supported": True, "installed": False})
    schedule_calls = []
    monkeypatch.setattr(
        scheduler,
        "install_interval_task",
        lambda minutes, root=None: schedule_calls.append(minutes) or {"interval_minutes": minutes},
    )
    date_dir = tmp_path / "output" / "2026-06-15"
    date_dir.mkdir(parents=True)
    (date_dir / "report.html").write_text("<h1>ok</h1>", encoding="utf-8")

    class FakeCollector:
        def snapshot(self):
            return {"updated_at": "2026-06-15 10:00:00", "items": [], "stats": {"total": 0}, "interval": 60, "error": ""}

        def refresh(self):
            return True

    class FakeRunner:
        def __init__(self):
            self.started = []

        def status(self):
            return {"running": False, "last_error": "", "last_summary": None}

        def start(self, date_str=None):
            self.started.append(date_str)
            return True

    runner = FakeRunner()
    app = dashboard_server.create_app(
        root=tmp_path,
        collector=FakeCollector(),
        runner=runner,
        log_handler=dashboard_server.MemoryLogHandler(),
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
        assert "schedule" in response.json()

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

        response = client.post("/api/schedule", json={"action": "install", "every": 30})
        assert response.status_code == 200
        assert schedule_calls == [30]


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
    collector = dashboard_server.RealtimeCollector(interval=60, root=tmp_path, fetcher=lambda: (rows, ""))

    assert collector.refresh() is True
    db_path = tmp_path / "data" / "hotsearch.db"
    assert db_path.exists()
    loaded = store.get_latest_snapshot(db_path)
    assert loaded["stats"]["total"] == 2
    assert loaded["top_douyin"][0]["heat"] == 200


def test_run_pipeline_rejects_concurrent_run(tmp_path):
    lock_dir = tmp_path / "data"
    lock_dir.mkdir(parents=True)
    (lock_dir / ".pipeline.lock").write_text("99999", encoding="utf-8")

    with pytest.raises(g.PipelineBusyError):
        g.run_pipeline(
            root=tmp_path,
            date_str="2026-06-15",
            fetch_monitor=lambda date_str, raw_dir: [],
            fetch_archive=lambda date_str, raw_dir: None,
        )
