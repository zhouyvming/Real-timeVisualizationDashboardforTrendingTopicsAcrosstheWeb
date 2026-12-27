import argparse
import copy
import logging
import os
import sys
import threading
import webbrowser
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import realtime_sources as rs
from . import db as store


ROOT = Path(__file__).resolve().parent.parent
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
        platform = rs.platform_for_source(source)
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
            "category": rs.category_for(title),
            "link": rs.safe_link(row.get("link", "")),
            "fetched_at": str(row.get("time") or "").replace("时间：", "").strip(),
        }
        if key not in items_by_key or heat > items_by_key[key]["heat"]:
            items_by_key[key] = item

    items = list(items_by_key.values())
    platforms = rs.ordered_platforms(item["platform"] for item in items)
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
        keywords = rs.keyword_counts_from_titles([item["title"] for item in items], 40)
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
    now = rs.format_beijing_time()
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
        rows, errors = rs.fetch_all_realtime()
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
                    self._snapshot = {**self._snapshot, "error": f"实时刷新失败：{exc}", "checked_at": rs.format_beijing_time()}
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


def create_app(
    root=ROOT,
    db_path=None,
    collector=None,
    log_handler=None,
    start_collector=True,
):
    root = Path(root)
    db_path = Path(db_path) if db_path else root / "data" / "hotsearch.db"
    store.init_db(db_path)
    collector = collector or RealtimeCollector(root=root, db_path=db_path)
    log_handler = log_handler or LOG_BUFFER

    @asynccontextmanager
    async def lifespan(app):
        setup_logging()
        if start_collector and hasattr(collector, "start"):
            collector.start()
        try:
            yield
        finally:
            if start_collector and hasattr(collector, "stop"):
                collector.stop()

    app = FastAPI(title="全网实时热点大屏 API", version="4.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/")
    def index():
        return {
            "service": "全网实时热点大屏 API",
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

    @app.get("/api/logs")
    def logs():
        return {"live": log_handler.lines(), "file": tail_file(root / "logs" / "app.log")}

    return app


def __getattr__(name):
    if name == "app":
        app_instance = create_app()
        globals()["app"] = app_instance
        return app_instance
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="启动全网实时热点大屏后端 API（FastAPI）")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认仅本机 127.0.0.1")
    parser.add_argument("--port", type=int, default=8000, help="监听端口，默认 8000")
    parser.add_argument("--interval", type=int, default=60, help="实时数据刷新间隔（秒），默认 60")
    parser.add_argument("--open", action="store_true", help="启动后打开前端地址")
    args = parser.parse_args(argv)

    setup_logging()
    collector = RealtimeCollector(interval=args.interval, root=ROOT)
    web_app = create_app(root=ROOT, collector=collector, start_collector=True)
    url = f"http://127.0.0.1:{args.port}/"
    logger.info(
        "后端 API 已启动（FastAPI）：%s（监听 %s:%s，实时刷新 %ss，SQLite：%s）",
        url,
        args.host,
        args.port,
        collector.interval,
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
