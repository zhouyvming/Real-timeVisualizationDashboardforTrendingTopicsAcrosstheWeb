"""兼容入口：后端服务已迁移到 backend.app（FastAPI），此文件保留旧命令与导入。"""

from backend.app import (  # noqa: F401
    LOG_BUFFER,
    AutoArchiveScheduler,
    MemoryLogHandler,
    RealtimeCollector,
    ReportRunner,
    app,
    build_realtime_snapshot,
    create_app,
    list_history,
    main,
    setup_logging,
    tail_file,
)


if __name__ == "__main__":
    raise SystemExit(main())
