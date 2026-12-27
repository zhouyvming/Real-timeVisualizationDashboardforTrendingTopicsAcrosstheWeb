import argparse
import copy
import logging
import mimetypes
import os
import re
import sys
import threading
import time
import webbrowser
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

import generate_deliverables as g
from . import db as store


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ARCHIVE_INTERVAL_MINUTES = 10
logger = logging.getLogger("dashboard")


class MemoryLogHandler(logging.Handler):
    def __init__(self, maxlen=300):
        super().__init__()
        self.records = deque(maxlen=maxlen)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))

    def emit(self, record):
        try:
            self.records.append(self.format(record))
        except Exception:
            pass

    def lines(self):
        return list(self.records)


LOG_BUFFER = MemoryLogHandler()


def setup_logging():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    if LOG_BUFFER not in root_logger.handlers:
        root_logger.addHandler(LOG_BUFFER)
    if not any(getattr(handler, "_dashboard_file", False) for handler in root_logger.handlers):
        try:
            log_dir = ROOT / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            file_handler = logging.FileHandler(log_dir / "app.log", encoding="utf-8")
            file_handler._dashboard_file = True
            file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            root_logger.addHandler(file_handler)
        except Exception:
            pass
    if not any(getattr(handler, "_dashboard_stream", False) for handler in root_logger.handlers):
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler._dashboard_stream = True
        stream_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
        root_logger.addHandler(stream_handler)


def build_realtime_snapshot(rows, errors="", interval=60):
    items_by_key = {}
    for row in rows or []:
        source = row.get("source")
        title = str(row.get("title") or "").strip()
        platform = g.platform_for_source(source)
        if not title or not platform:
            continue
        heat = int(row.get("heat") or 0)
        rank = row.get("rank")
        key = (platform, title)
        item = {
            "platform": platform,
            "title": title,
            "heat": heat,
            "rank": int(rank) if isinstance(rank, (int, float)) and rank else None,
            "label": str(row.get("label") or "无").strip() or "无",
            "category": g.category_for(title),
            "link": g.safe_link(row.get("link", "")),
            "fetched_at": str(row.get("time") or "").replace("时间：", "").strip(),
        }
        if key not in items_by_key or heat > items_by_key[key]["heat"]:
            items_by_key[key] = item

    items = list(items_by_key.values())
    platforms = g.ordered_platforms(item["platform"] for item in items)
    grouped = {name: [] for name in platforms}
    for item in items:
        grouped.setdefault(item["platform"], []).append(item)
    tops = {}
    for name in platforms:
        tops[name] = sorted(
            grouped.get(name, []),
            key=lambda x: (-x["heat"], x["rank"] if isinstance(x["rank"], int) else 999, x["title"]),
        )[:20]

    keywords = []
    try:
        keywords = g.keyword_counts_from_titles([item["title"] for item in items], 40)
    except Exception:
        keywords = []

    category_map = {}
    for item in items:
        entry = category_map.setdefault(item["category"], {"name": item["category"], "total": 0, "counts": {}})
        entry["counts"][item["platform"]] = entry["counts"].get(item["platform"], 0) + 1
        entry["total"] += 1
    categories = sorted(category_map.values(), key=lambda x: -x["total"])

    total = len(items)
    platform_stats = [
        {
            "name": name,
            "count": len(grouped.get(name, [])),
            "share": round(len(grouped.get(name, [])) / total, 4) if total else 0,
        }
        for name in platforms
    ]
    counts = {entry["name"]: entry["count"] for entry in platform_stats}
    now = g.format_beijing_time()
    return {
        "updated_at": now,
        "last_success_at": now,
        "interval": interval,
        "error": errors or "",
        "items": items,
        "platforms": platforms,
        "tops": tops,
        "top_weibo": tops.get("微博", []),
        "top_douyin": tops.get("抖音", []),
        "stats": {
            "total": total,
            "platforms": platform_stats,
            "weibo": counts.get("微博", 0),
            "douyin": counts.get("抖音", 0),
            "categories": categories,
            "keywords": keywords,
        },
    }


class RealtimeCollector:
    def __init__(self, interval=60, root=ROOT, fetcher=None, db_path=None):
        self.interval = max(10, int(interval))
        self.root = Path(root)
        self.db_path = Path(db_path) if db_path else self.root / "data" / "hotsearch.db"
        self._fetcher = fetcher
        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._snapshot = {
            "updated_at": "",
            "last_success_at": "",
            "interval": self.interval,
            "error": "",
            "items": [],
            "platforms": [],
            "tops": {},
            "top_weibo": [],
            "top_douyin": [],
            "stats": {"total": 0, "platforms": [], "weibo": 0, "douyin": 0, "categories": [], "keywords": []},
        }
        try:
            stored = store.get_latest_snapshot(self.db_path)
            if stored:
                stored["interval"] = self.interval
                self._snapshot = stored
        except Exception:
            logger.warning("读取 SQLite 实时快照失败", exc_info=True)

    def _default_fetch(self):
        raw_dir = self.root / "data"
        date_str = g.get_run_date()
        rows, errors = g.fetch_all_realtime(date_str, raw_dir, write_snapshot=False)
        if not rows:
            raise RuntimeError(errors or "实时接口未返回数据")
        return rows, errors

    def _fetch(self):
        if self._fetcher is None:
            return self._default_fetch()
        result = self._fetcher()
        if isinstance(result, tuple):
            return result
        return result, ""

    def refresh(self):
        with self._refresh_lock:
            try:
                rows, errors = self._fetch()
                snapshot = build_realtime_snapshot(rows, errors, self.interval)
            except Exception as exc:
                logger.warning("实时数据刷新失败：%s", exc)
                with self._lock:
                    self._snapshot = {**self._snapshot, "error": f"实时刷新失败：{exc}", "checked_at": g.format_beijing_time()}
                return False
            try:
                store.save_realtime_snapshot(snapshot, db_path=self.db_path)
            except Exception:
                logger.warning("实时快照写入 SQLite 失败", exc_info=True)
            with self._lock:
                self._snapshot = snapshot
            return True

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self._snapshot)

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="realtime-collector", daemon=True)
        self._thread.start()

    def _loop(self):
        while not self._stop.is_set():
            self.refresh()
            self._stop.wait(self.interval)

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)


class ReportRunner:
    def __init__(self, root=ROOT, pipeline=None):
        self.root = Path(root)
        self.pipeline = pipeline or g.run_pipeline
        self._lock = threading.Lock()
        self._thread = None
        self._state = {
            "running": False,
            "last_run_at": "",
            "last_success_at": "",
            "last_error": "",
            "last_summary": None,
        }

    def status(self):
        with self._lock:
            return dict(self._state)

    def start(self, date_str=None):
        with self._lock:
            if self._state["running"]:
                return False
            self._state.update({"running": True, "last_error": "", "last_run_at": g.format_beijing_time()})
        self._thread = threading.Thread(target=self._run, args=(date_str,), name="report-runner", daemon=True)
        self._thread.start()
        return True

    def _run(self, date_str):
        try:
            summary = self.pipeline(root=self.root, date_str=date_str)
        except Exception as exc:
            logger.exception("生成报告失败")
            with self._lock:
                self._state.update({"running": False, "last_error": str(exc)})
            return
        with self._lock:
            self._state.update(
                {
                    "running": False,
                    "last_error": "",
                    "last_success_at": g.format_beijing_time(),
                    "last_summary": summary,
                }
            )


class AutoArchiveScheduler:
    """项目运行期间的后台自动归档调度器；服务停止即停止，不注册任何系统任务。"""

    def __init__(self, runner, interval_minutes=DEFAULT_ARCHIVE_INTERVAL_MINUTES, root=ROOT, enabled=True, run_on_start=True):
        self.runner = runner
        self.root = Path(root)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._run_on_start = bool(run_on_start)
        self._state = {
            "enabled": bool(enabled),
            "interval_minutes": max(1, min(1440, int(interval_minutes))),
            "next_run_at": "",
            "last_trigger_at": "",
            "mode": "in-process",
            "note": "仅在本项目运行期间生效，停止服务后不会继续抓取",
        }

    def update(self, enabled=None, minutes=None):
        with self._lock:
            if enabled is not None:
                self._state["enabled"] = bool(enabled)
            if minutes is not None:
                minutes = int(minutes)
                if minutes < 1 or minutes > 1440:
                    raise ValueError("间隔分钟数必须在 1 到 1440 之间")
                self._state["interval_minutes"] = minutes
            if not self._state["enabled"]:
                self._state["next_run_at"] = ""
        return self.status()

    def status(self):
        with self._lock:
            return dict(self._state)

    def trigger_now(self):
        with self._lock:
            self._state["last_trigger_at"] = g.format_beijing_time()
        started = self.runner.start(None)
        if not started:
            logger.info("自动归档触发时已有报告生成任务在运行，跳过本轮")
        return started

    def _loop(self):
        if self._run_on_start:
            self.trigger_now()
        while not self._stop.is_set():
            with self._lock:
                enabled = self._state["enabled"]
                interval = self._state["interval_minutes"]
                if not enabled:
                    self._state["next_run_at"] = ""
            if not enabled:
                self._stop.wait(1.0)
                continue
            next_ts = time.time() + interval * 60
            with self._lock:
                self._state["next_run_at"] = g.format_beijing_time(datetime.fromtimestamp(next_ts, g.BEIJING_TZ))
            while not self._stop.is_set() and time.time() < next_ts:
                with self._lock:
                    if not self._state["enabled"] or self._state["interval_minutes"] != interval:
                        break
                self._stop.wait(min(1.0, max(0.0, next_ts - time.time())))
            if self._stop.is_set():
                break
            with self._lock:
                if not self._state["enabled"] or self._state["interval_minutes"] != interval:
                    continue
            self.trigger_now()

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="auto-archive-scheduler", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)


def list_history(root=ROOT, db_path=None):
    root = Path(root)
    db_path = Path(db_path) if db_path else root / "data" / "hotsearch.db"
    store.init_db(db_path)
    summaries = store.get_report_summaries(db_path)
    files_by_date = store.get_report_files_by_date(db_path)
    entries = []
    for date_str in sorted(summaries.keys(), reverse=True):
        entries.append(
            {
                "date": date_str,
                "summary": summaries[date_str],
                "files": files_by_date.get(date_str, []),
            }
        )
    return entries


def tail_file(path, max_lines=120):
    try:
        with Path(path).open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            pos = fh.tell()
            chunks = []
            newlines = 0
            while pos > 0 and newlines <= max_lines:
                size = min(64 * 1024, pos)
                pos -= size
                fh.seek(pos)
                chunk = fh.read(size)
                chunks.append(chunk)
                newlines += chunk.count(b"\n")
        text = b"".join(reversed(chunks)).decode("utf-8", errors="replace")
        return text.splitlines()[-max_lines:]
    except Exception:
        return []


class RunRequest(BaseModel):
    date: str | None = None


class AutoArchiveRequest(BaseModel):
    enabled: bool | None = None
    minutes: int | None = None


def _error(message, status_code=400):
    return JSONResponse(status_code=status_code, content={"error": message})


def create_app(
    root=ROOT,
    db_path=None,
    collector=None,
    runner=None,
    log_handler=None,
    start_collector=True,
    archive_interval_minutes=DEFAULT_ARCHIVE_INTERVAL_MINUTES,
    auto_archive_enabled=True,
    run_archive_on_start=True,
):
    root = Path(root)
    db_path = Path(db_path) if db_path else root / "data" / "hotsearch.db"
    store.init_db(db_path)
    collector = collector or RealtimeCollector(root=root, db_path=db_path)
    runner = runner or ReportRunner(root=root)
    log_handler = log_handler or LOG_BUFFER
    auto_scheduler = AutoArchiveScheduler(
        runner,
        interval_minutes=archive_interval_minutes,
        root=root,
        enabled=auto_archive_enabled,
        run_on_start=run_archive_on_start,
    )

    @asynccontextmanager
    async def lifespan(app):
        setup_logging()
        if start_collector:
            if hasattr(collector, "start"):
                collector.start()
            auto_scheduler.start()
        try:
            yield
        finally:
            auto_scheduler.stop()
            if start_collector and hasattr(collector, "stop"):
                collector.stop()

    app = FastAPI(title="微博抖音实时热点大屏 API", version="3.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/")
    def index():
        return {
            "service": "微博抖音实时热点大屏 API",
            "frontend": "http://localhost:5173",
            "docs": "/docs",
            "database": str(db_path),
        }

    @app.get("/api/health")
    def health():
        return {"status": "ok", "database": str(db_path), "db": store.get_db_stats(db_path)}

    @app.get("/api/realtime")
    def realtime():
        return collector.snapshot()

    @app.post("/api/realtime/refresh")
    def refresh_realtime():
        ok = collector.refresh()
        return {"ok": ok, "snapshot": collector.snapshot()}

    @app.get("/api/status")
    def status():
        latest_summary = store.get_latest_report_summary(db_path)
        latest = None
        if latest_summary:
            latest = {
                "date": latest_summary["date"],
                "summary": latest_summary,
                "files": [
                    {"name": item["name"], "ext": item["ext"], "size": item["size"], "url": item["url"]}
                    for item in store.list_report_files(latest_summary["date"], db_path)
                ],
            }
        return {
            "now": g.format_beijing_time(),
            "root": str(root),
            "runner": runner.status(),
            "auto_archive": auto_scheduler.status(),
            "latest": latest,
            "history_count": store.count_reports(db_path),
            "database": {"path": str(db_path), **store.get_db_stats(db_path)},
        }

    @app.get("/api/history")
    def history():
        return {"items": list_history(root, db_path)}

    @app.get("/api/logs")
    def logs():
        return {"live": log_handler.lines(), "file": tail_file(root / "logs" / "app.log")}

    @app.post("/api/run")
    def run_report(payload: RunRequest | None = None):
        payload = payload or RunRequest()
        date_str = payload.date
        if date_str:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str):
                return _error("日期格式必须为 YYYY-MM-DD", 400)
            try:
                datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                return _error("日期格式必须为 YYYY-MM-DD", 400)
        if not runner.start(date_str):
            return _error("已有报告生成任务正在运行", 409)
        return JSONResponse(status_code=202, content={"ok": True, "runner": runner.status()})

    @app.post("/api/auto-archive")
    def update_auto_archive(payload: AutoArchiveRequest):
        try:
            state = auto_scheduler.update(enabled=payload.enabled, minutes=payload.minutes)
        except Exception as exc:
            return _error(str(exc), 400)
        return {"ok": True, "auto_archive": state}

    @app.get("/files/{date_str}/{filename}")
    def serve_file(date_str: str, filename: str):
        if (
            not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str)
            or not filename
            or filename in {".", ".."}
            or "/" in filename
            or "\\" in filename
        ):
            return _error("not found", 404)
        record = store.get_report_file(date_str, filename, db_path=db_path)
        if record is None:
            return _error("not found", 404)
        media_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        if filename.endswith(".html"):
            media_type = "text/html; charset=utf-8"
        elif filename.endswith(".txt"):
            media_type = "text/plain; charset=utf-8"
        headers = {"Cache-Control": "no-store"}
        if filename.endswith((".xlsx", ".docx")):
            headers["Content-Disposition"] = f'attachment; filename="{quote(filename)}"'
        return Response(content=record["content"], media_type=media_type, headers=headers)

    return app


def __getattr__(name):
    if name == "app":
        app_instance = create_app()
        globals()["app"] = app_instance
        return app_instance
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="启动微博抖音实时数据大屏后端 API（FastAPI）")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认仅本机 127.0.0.1")
    parser.add_argument("--port", type=int, default=8000, help="监听端口，默认 8000")
    parser.add_argument("--interval", type=int, default=60, help="实时数据刷新间隔（秒），默认 60")
    parser.add_argument(
        "--archive-interval",
        type=int,
        default=DEFAULT_ARCHIVE_INTERVAL_MINUTES,
        help=f"运行期间自动归档间隔（分钟），默认 {DEFAULT_ARCHIVE_INTERVAL_MINUTES}",
    )
    parser.add_argument("--open", action="store_true", help="启动后打开前端地址")
    args = parser.parse_args(argv)

    setup_logging()
    collector = RealtimeCollector(interval=args.interval, root=ROOT)
    web_app = create_app(
        root=ROOT,
        collector=collector,
        start_collector=True,
        archive_interval_minutes=args.archive_interval,
    )
    url = f"http://127.0.0.1:{args.port}/"
    logger.info(
        "后端 API 已启动（FastAPI）：%s（监听 %s:%s，实时刷新 %ss，运行期自动归档每 %s 分钟，SQLite：%s）",
        url,
        args.host,
        args.port,
        collector.interval,
        args.archive_interval,
        store.DEFAULT_DB_PATH,
    )
    if args.open:
        try:
            webbrowser.open("http://127.0.0.1:5173/")
        except Exception:
            pass
    uvicorn.run(web_app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
