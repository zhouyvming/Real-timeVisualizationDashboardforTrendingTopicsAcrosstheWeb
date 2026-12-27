import argparse
import json
import locale
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
TASK_NAME = "WeiboDouyinHotSearchAuto"
LEGACY_TASK_NAMES = ("WeiboDouyinHotSearchDaily",)
DEFAULT_TIME = "23:30"
DEFAULT_INTERVAL_MINUTES = 30
TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
FIELD_ALIASES = {
    "next_run": ("下次运行时间", "next run time", "下一次运行时间"),
    "last_run": ("上次运行时间", "last run time"),
    "last_result": ("上次结果", "last result"),
    "status": ("模式", "status", "状态"),
    "schedule": ("计划类型", "schedule type"),
    "task_to_run": ("要运行的任务", "task to run"),
    "start_time": ("开始时间", "start time", "起始时间"),
}


def validate_time(value):
    text = str(value or "").strip()
    if not TIME_PATTERN.fullmatch(text):
        raise ValueError("时间格式必须为 HH:MM，例如 23:30")
    return text


def validate_interval(value):
    try:
        minutes = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("间隔必须是整数分钟") from exc
    if minutes < 1 or minutes > 1440:
        raise ValueError("间隔分钟数必须在 1 到 1440 之间")
    return minutes


def _decode_output(data):
    if isinstance(data, str):
        return data
    if not data:
        return ""
    for encoding in ("utf-8", locale.getpreferredencoding(False), "gbk", "mbcs"):
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def resolve_python(root=ROOT):
    venv_python = Path(root) / ".venv" / "Scripts" / "python.exe"
    if venv_python.exists():
        return str(venv_python)
    return sys.executable


def build_task_command(root=ROOT, python_exe=None):
    root = Path(root)
    python_exe = python_exe or resolve_python(root)
    return f'"{python_exe}" "{root / "scheduled_job.py"}"'


def _apply_task_settings(task_name, run=subprocess.run):
    if sys.platform != "win32":
        return False
    script = (
        "$ErrorActionPreference='Stop';"
        "$s=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries "
        "-DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 25);"
        f"Set-ScheduledTask -TaskName '{task_name}' -Settings $s | Out-Null"
    )
    try:
        result = run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            timeout=30,
        )
        return result.returncode == 0
    except Exception:
        return False


def _remove_legacy_tasks(run=subprocess.run):
    for name in LEGACY_TASK_NAMES:
        if name == TASK_NAME:
            continue
        try:
            run(["schtasks", "/Delete", "/TN", name, "/F"], capture_output=True)
        except Exception:
            pass


def install_interval_task(minutes=DEFAULT_INTERVAL_MINUTES, root=ROOT, task_name=TASK_NAME, run=subprocess.run):
    minutes = validate_interval(minutes)
    if sys.platform != "win32":
        raise RuntimeError("当前仅支持 Windows 任务计划程序")
    _remove_legacy_tasks(run=run)
    command = build_task_command(root)
    result = run(
        ["schtasks", "/Create", "/TN", task_name, "/TR", command, "/SC", "MINUTE", "/MO", str(minutes), "/ST", "00:00", "/F"],
        capture_output=True,
    )
    if result.returncode != 0:
        message = _decode_output(result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"创建定时任务失败：{message or result.returncode}")
    catch_up = _apply_task_settings(task_name, run=run)
    return {
        "task_name": task_name,
        "interval_minutes": minutes,
        "command": command,
        "catch_up_missed_run": catch_up,
        "message": _decode_output(result.stdout or "").strip(),
    }


def install_daily_task(time_str=DEFAULT_TIME, root=ROOT, task_name=TASK_NAME, run=subprocess.run):
    time_str = validate_time(time_str)
    if sys.platform != "win32":
        raise RuntimeError("当前仅支持 Windows 任务计划程序")
    _remove_legacy_tasks(run=run)
    command = build_task_command(root)
    result = run(
        ["schtasks", "/Create", "/TN", task_name, "/TR", command, "/SC", "DAILY", "/ST", time_str, "/F"],
        capture_output=True,
    )
    if result.returncode != 0:
        message = _decode_output(result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"创建定时任务失败：{message or result.returncode}")
    catch_up = _apply_task_settings(task_name, run=run)
    return {
        "task_name": task_name,
        "time": time_str,
        "command": command,
        "catch_up_missed_run": catch_up,
        "message": _decode_output(result.stdout or "").strip(),
    }


def uninstall_daily_task(task_name=TASK_NAME, run=subprocess.run):
    if sys.platform != "win32":
        raise RuntimeError("当前仅支持 Windows 任务计划程序")
    result = run(["schtasks", "/Delete", "/TN", task_name, "/F"], capture_output=True)
    if result.returncode != 0:
        message = _decode_output(result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"删除定时任务失败：{message or result.returncode}")
    return {"task_name": task_name, "message": _decode_output(result.stdout or "").strip()}


def _parse_task_output(text):
    text = str(text or "")
    parsed = {}
    for line in text.splitlines():
        if ":" not in line and "：" not in line:
            continue
        key, value = re.split(r"[:：]", line, maxsplit=1)
        parsed[key.strip().lower()] = value.strip()
    result = {}
    for field, aliases in FIELD_ALIASES.items():
        result[field] = ""
        for alias in aliases:
            if alias in parsed:
                result[field] = parsed[alias]
                break
    repeat_match = re.search(r"重复\s*[:：]\s*每\s*[:：]\s*([^\r\n]+)", text)
    if not repeat_match:
        repeat_match = re.search(r"Repeat\s*:\s*Every\s*:\s*([^\r\n]+)", text, re.I)
    result["repeat"] = repeat_match.group(1).strip() if repeat_match else ""
    return result


def get_task_status(task_name=TASK_NAME, run=subprocess.run):
    if sys.platform != "win32":
        return {"supported": False, "installed": False, "task_name": task_name, "message": "仅支持 Windows 任务计划程序"}
    try:
        result = run(["schtasks", "/Query", "/TN", task_name, "/FO", "LIST", "/V"], capture_output=True)
    except Exception as exc:
        return {"supported": True, "installed": False, "task_name": task_name, "message": str(exc)}
    if result.returncode != 0:
        return {"supported": True, "installed": False, "task_name": task_name, "message": "未安装定时任务"}
    info = _parse_task_output(_decode_output(result.stdout))
    return {"supported": True, "installed": True, "task_name": task_name, "message": "", **info}


def main(argv=None):
    parser = argparse.ArgumentParser(description="管理自动抓取任务（Windows 任务计划程序）")
    sub = parser.add_subparsers(dest="command")
    install_parser = sub.add_parser("install", help="创建或更新自动抓取任务")
    install_parser.add_argument("--every", type=int, default=None, help=f"每 N 分钟执行一次，默认 {DEFAULT_INTERVAL_MINUTES}")
    install_parser.add_argument("--time", default=None, help="改为每天固定时间执行 HH:MM")
    sub.add_parser("uninstall", help="删除自动抓取任务")
    sub.add_parser("status", help="查看定时任务状态")
    sub.add_parser("run-now", help="立即执行一次完整抓取")
    args = parser.parse_args(argv)

    if args.command == "install":
        try:
            if args.time:
                result = install_daily_task(args.time)
            else:
                result = install_interval_task(args.every or DEFAULT_INTERVAL_MINUTES)
        except Exception as exc:
            print(f"安装失败：{exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.command == "uninstall":
        try:
            result = uninstall_daily_task()
        except Exception as exc:
            print(f"卸载失败：{exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.command == "status":
        print(json.dumps(get_task_status(), ensure_ascii=False, indent=2))
        return 0
    if args.command == "run-now":
        from scheduled_job import run_once

        return run_once()
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
