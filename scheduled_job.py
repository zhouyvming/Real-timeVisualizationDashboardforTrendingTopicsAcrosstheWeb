import argparse
import json
import logging
import sys
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT / "logs"


def setup_logging(log_dir=None):
    log_dir = Path(log_dir) if log_dir else LOG_DIR
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(getattr(handler, "_hotsearch_file", False) for handler in root.handlers):
        file_handler = logging.FileHandler(log_dir / "scheduler.log", encoding="utf-8")
        file_handler._hotsearch_file = True
        file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        root.addHandler(file_handler)
    if not any(getattr(handler, "_hotsearch_stream", False) for handler in root.handlers):
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler._hotsearch_stream = True
        stream_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
        root.addHandler(stream_handler)
    return root


def run_once(date_str=None):
    setup_logging()
    logger = logging.getLogger("scheduled_job")
    logger.info("开始每日抓取任务 date=%s", date_str or "today")
    import generate_deliverables as g

    try:
        summary = g.run_pipeline(date_str=date_str)
    except g.PipelineBusyError as exc:
        logger.info("上一轮抓取尚未结束，跳过本轮：%s", exc)
        return 0
    except SystemExit as exc:
        logger.error("每日抓取任务异常退出：%s", exc)
        return 1
    except Exception:
        logger.exception("每日抓取任务失败")
        return 1
    logger.info("每日抓取任务完成：%s", json.dumps(summary, ensure_ascii=False))
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="执行一次每日热搜抓取任务（供计划任务调用）")
    parser.add_argument("date", nargs="?", help="可选日期 YYYY-MM-DD，默认当天")
    args = parser.parse_args(argv)
    if args.date:
        try:
            parsed = datetime.strptime(args.date, "%Y-%m-%d")
            if parsed.strftime("%Y-%m-%d") != args.date:
                raise ValueError
        except ValueError:
            parser.error("日期格式必须为 YYYY-MM-DD")
    return run_once(args.date)


if __name__ == "__main__":
    raise SystemExit(main())
