import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from generate_deliverables import (
    BEIJING_TZ,
    FALLBACK_DOUYIN_SOURCE,
    FALLBACK_WEIBO_SOURCE,
    archive_from_fallback_rows,
    build_html,
    build_runtime_paths,
    empty_archive_frame,
    fetch_realtime_fallbacks,
    http_get_with_retry,
    json_for_script,
    normalize_monitor_rows,
    parse_monitor_page_html,
    parse_run_date_arg,
    parse_total_pages,
    parse_weibo_archive_text,
    prepare_daily_dirs,
    run_pipeline,
)


class _FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text or (json.dumps(payload, ensure_ascii=False) if payload is not None else "")

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_build_runtime_paths_uses_date_subdirectories(tmp_path):
    runtime = build_runtime_paths(tmp_path, "2026-06-15")
    assert runtime["date"] == "2026-06-15"
    assert runtime["output_dir"] == tmp_path / "output" / "2026-06-15"
    assert runtime["raw_dir"] == tmp_path / "data" / "raw" / "2026-06-15"


def test_parse_run_date_arg_accepts_optional_date():
    assert parse_run_date_arg([]) is None
    assert parse_run_date_arg(["2026-06-17"]) == "2026-06-17"


def test_parse_run_date_arg_rejects_invalid_input():
    for argv in (["2026/06/17"], ["2026-13-01"], ["2026-06-17", "extra"]):
        try:
            parse_run_date_arg(argv)
        except SystemExit as exc:
            assert "python generate_deliverables.py [YYYY-MM-DD]" in str(exc)
        else:
            raise AssertionError(f"{argv} should be rejected")


def test_normalize_monitor_rows_filters_date_and_platform():
    rows = [
        {"source": "微", "title": "A", "link": "u1", "time": "时间：2026-06-15 08:00:00", "label": "新"},
        {"source": "抖", "title": "B", "link": "u2", "time": "时间：2026-06-15 08:05:00", "label": ""},
        {"source": "百", "title": "C", "link": "u3", "time": "时间：2026-06-15 08:10:00", "label": ""},
        {"source": "微", "title": "D", "link": "u4", "time": "时间：2026-06-14 23:59:59", "label": ""},
    ]

    df = normalize_monitor_rows(rows, "2026-06-15")

    assert list(df["平台"]) == ["微博", "抖音"]
    assert list(df["标题"]) == ["A", "B"]
    assert list(df["标签"]) == ["新", "无"]


def test_prepare_daily_dirs_preserves_existing_output_until_publish(tmp_path):
    runtime = build_runtime_paths(tmp_path, "2026-06-15")
    runtime["output_dir"].mkdir(parents=True)
    (runtime["output_dir"] / "old.txt").write_text("old", encoding="utf-8")

    prepare_daily_dirs(runtime)

    assert runtime["output_dir"].exists()
    assert runtime["raw_dir"].exists()
    assert (runtime["output_dir"] / "old.txt").read_text(encoding="utf-8") == "old"
    assert runtime["work_output_dir"].exists()


def test_parse_weibo_archive_text_extracts_rows():
    text = (
        "# 2026-06-15\n\n"
        "<!-- BEGIN -->\n"
        "1. [标题](https://m.weibo.cn/search?containerid=100103type%3D1%26band_rank%3D3) `社会` - 123\n"
        "<!-- END -->\n"
    )

    df = parse_weibo_archive_text(text)

    assert df.iloc[0]["标题"] == "标题"
    assert df.iloc[0]["微博分类"] == "社会"
    assert df.iloc[0]["最高热度"] == 123
    assert df.iloc[0]["可解析榜单排名"] == 3


def test_empty_archive_frame_has_expected_columns():
    df = empty_archive_frame()
    assert list(df.columns) == ["标题", "微博分类", "最高热度", "可解析榜单排名", "链接"]


def test_run_pipeline_generates_outputs_with_injected_fetchers(tmp_path):
    def fake_fetch_monitor(date_str, raw_dir):
        (raw_dir / "monitor.json").write_text("[]", encoding="utf-8")
        return [
            {"source": "微", "title": "微博热搜A", "link": "https://weibo.test/a", "time": f"时间：{date_str} 08:00:00", "label": "新"},
            {"source": "抖", "title": "抖音热搜B", "link": "https://douyin.test/b", "time": f"时间：{date_str} 09:00:00", "label": ""},
        ]

    def fake_fetch_archive(date_str, raw_dir):
        (raw_dir / "weibo.md").write_text("# archive", encoding="utf-8")
        return pd.DataFrame(
            [
                {
                    "标题": "微博热搜A",
                    "微博分类": "社会",
                    "最高热度": 123,
                    "可解析榜单排名": 1,
                    "链接": "https://weibo.test/a",
                }
            ]
        )

    result = run_pipeline(
        root=tmp_path,
        date_str="2026-06-15",
        fetch_monitor=fake_fetch_monitor,
        fetch_archive=fake_fetch_archive,
    )

    output_dir = tmp_path / "output" / "2026-06-15"
    raw_dir = tmp_path / "data" / "raw" / "2026-06-15"

    assert result["rows"] == 2
    assert output_dir.exists()
    assert raw_dir.exists()
    html_path = output_dir / "2026-06-15_微博抖音热搜可视化大屏.html"
    assert html_path.exists()
    html = html_path.read_text(encoding="utf-8")
    assert ".categories-panel{grid-area:categories;display:flex;flex-direction:column}" in html
    assert "#categories{display:grid;grid-auto-rows:minmax(52px,1fr);flex:1}" in html
    assert (raw_dir / "monitor.json").exists()
    db_path = tmp_path / "data" / "hotsearch.db"
    assert db_path.exists()
    from backend.db import get_db_stats, get_report_summaries

    db_stats = get_db_stats(db_path)
    assert db_stats["reports"] == 1
    assert db_stats["daily_topics"] == 2
    assert get_report_summaries(db_path)["2026-06-15"]["rows"] == 2


def test_run_pipeline_preserves_existing_output_when_fetch_fails(tmp_path):
    output_dir = tmp_path / "output" / "2026-06-15"
    output_dir.mkdir(parents=True)
    (output_dir / "existing.html").write_text("existing", encoding="utf-8")

    def failing_fetch_monitor(date_str, raw_dir):
        raise RuntimeError("network unavailable")

    try:
        run_pipeline(
            root=tmp_path,
            date_str="2026-06-15",
            fetch_monitor=failing_fetch_monitor,
        )
    except RuntimeError:
        pass
    else:
        raise AssertionError("run_pipeline should propagate the fetch failure")

    assert (output_dir / "existing.html").read_text(encoding="utf-8") == "existing"


def test_parse_run_date_arg_help(capsys):
    try:
        parse_run_date_arg(["--help"])
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("--help should exit")
    assert "用法: python generate_deliverables.py" in capsys.readouterr().out


def test_parse_monitor_page_html_handles_reordered_attributes_and_nested_tags():
    html = (
        '<article class="hot-row" id="hot-1">'
        '<div class="row-side"><div class="captured-at">时间：2026-06-15 09:00:00</div></div>'
        '<a href="https://example.test/a" class="hot-title">标题 <b>加粗</b> &amp; 符号</a>'
        '<span class="hot-label">热</span><span class="source-tag">微</span>'
        "</article>"
    )

    rows = parse_monitor_page_html(html)

    assert rows == [
        {
            "source": "微",
            "title": "标题 加粗 & 符号",
            "link": "https://example.test/a",
            "time": "时间：2026-06-15 09:00:00",
            "label": "热",
        }
    ]


def test_parse_total_pages():
    assert parse_total_pages("<div>第 1 / 19 页</div>") == 19
    assert parse_total_pages("no pager") is None


def test_normalize_monitor_rows_keeps_earliest_and_drops_invalid_rows():
    rows = [
        {"source": "微", "title": "同题", "link": "https://x/2", "time": "时间：2026-06-15 09:00:00", "label": ""},
        {"source": "微", "title": "同题", "link": "https://x/1", "time": "时间：2026-06-15 08:00:00", "label": "新"},
        {"source": "微", "title": "坏时间", "link": "https://x/3", "time": "not a time", "label": ""},
        {"source": "抖", "title": "", "link": "https://x/4", "time": "时间：2026-06-15 08:10:00", "label": ""},
        {"source": "抖", "title": "坏链接", "link": "javascript:alert(1)", "time": "时间：2026-06-15 08:20:00", "label": ""},
    ]

    df = normalize_monitor_rows(rows, "2026-06-15")

    weibo = df[df["平台"] == "微博"].iloc[0]
    assert weibo["记录时间"] == "2026-06-15 08:00:00"
    assert weibo["标签"] == "新"
    assert df[df["标题"] == "坏链接"].iloc[0]["链接"] == ""
    assert "坏时间" not in set(df["标题"])


def test_json_for_script_escapes_script_breaking_sequences():
    payload = json_for_script({"title": "</script><script>alert(1)</script>", "sep": "\u2028"})

    assert "</script>" not in payload
    assert "<\\/script>" in payload
    assert "\\u2028" in payload


def test_build_html_uses_template_and_injects_payload():
    payload = json_for_script({"records": [], "keywords": [], "topWeibo": [], "topDouyin": []})

    html = build_html("2026-06-15", payload)

    assert "<title>2026-06-15 微博抖音热搜大屏</title>" in html
    assert "2026 / 06 / 15" in html
    assert ".categories-panel{grid-area:categories;display:flex;flex-direction:column}" in html
    assert "const DATA=" in html
    assert "__DATA__" not in html


def test_http_get_with_retry_retries_server_errors():
    calls = []

    def fake_get(url, timeout=30, headers=None):
        calls.append(url)
        return _FakeResponse(503 if len(calls) == 1 else 200)

    response = http_get_with_retry(fake_get, "https://example.test", retries=3, sleep=lambda _: None)

    assert response.status_code == 200
    assert len(calls) == 2


def test_http_get_with_retry_does_not_retry_not_found():
    calls = []

    def fake_get(url, timeout=30, headers=None):
        calls.append(url)
        return _FakeResponse(404)

    try:
        http_get_with_retry(fake_get, "https://example.test", retries=3, sleep=lambda _: None)
    except RuntimeError:
        pass
    else:
        raise AssertionError("404 should raise")
    assert len(calls) == 1


def test_fetch_realtime_fallbacks_builds_rows_and_snapshots(tmp_path):
    def fake_get(url, timeout=30, headers=None):
        if "weibo.com" in url:
            return _FakeResponse(payload={"data": {"realtime": [{"word": "微博话题", "num": 1234, "label_name": "新", "realpos": 2}]}})
        if "iesdouyin" in url:
            return _FakeResponse(payload={"word_list": [{"word": "抖音话题", "hot_value": 5678, "label": 3}]})
        raise AssertionError(url)

    now = datetime(2026, 6, 15, 10, 30, 0, tzinfo=BEIJING_TZ)
    rows = fetch_realtime_fallbacks("2026-06-15", tmp_path, http_get=fake_get, now=now)

    assert [row["source"] for row in rows] == ["微", "抖"]
    weibo, douyin = rows
    assert weibo["origin"] == FALLBACK_WEIBO_SOURCE
    assert weibo["heat"] == 1234 and weibo["rank"] == 2
    assert douyin["origin"] == FALLBACK_DOUYIN_SOURCE
    assert douyin["heat"] == 5678 and douyin["label"] == "热"
    assert "2026-06-15 10:30:00" in weibo["time"]
    assert weibo["link"].startswith("https://s.weibo.com/weibo?q=")
    assert douyin["link"].startswith("https://www.douyin.com/search/")
    assert (tmp_path / "fallback_rows.json").exists()
    assert (tmp_path / "fallback_weibo.json").exists()
    assert (tmp_path / "fallback_douyin.json").exists()


def test_fetch_realtime_fallbacks_rejects_non_today(tmp_path):
    now = datetime(2026, 6, 16, 1, 0, 0, tzinfo=BEIJING_TZ)

    try:
        fetch_realtime_fallbacks("2026-06-15", tmp_path, http_get=lambda *a, **k: _FakeResponse(), now=now)
    except ValueError as exc:
        assert "仅适用于当天" in str(exc)
    else:
        raise AssertionError("should reject non-today date")


def test_archive_from_fallback_rows_maps_weibo_heat():
    rows = [
        {"source": "微", "title": "微博A", "link": "https://x/a", "heat": 100, "rank": 1},
        {"source": "抖", "title": "抖音B", "link": "https://x/b", "heat": 999, "rank": None},
    ]

    archive = archive_from_fallback_rows(rows)

    assert len(archive) == 1
    assert archive.iloc[0]["标题"] == "微博A"
    assert int(archive.iloc[0]["最高热度"]) == 100
    assert int(archive.iloc[0]["可解析榜单排名"]) == 1


def test_run_pipeline_uses_fallback_heat_when_archive_missing(tmp_path):
    def fake_fetch_monitor(date_str, raw_dir):
        return [
            {
                "source": "微",
                "title": "微博A",
                "link": "https://x/a",
                "time": f"时间：{date_str} 08:00:00",
                "label": "",
                "origin": FALLBACK_WEIBO_SOURCE,
                "heat": 888,
                "rank": 1,
            },
            {
                "source": "抖",
                "title": "抖音B",
                "link": "https://x/b",
                "time": f"时间：{date_str} 09:00:00",
                "label": "",
                "origin": FALLBACK_DOUYIN_SOURCE,
                "heat": 999,
                "rank": None,
            },
        ]

    result = run_pipeline(
        root=tmp_path,
        date_str="2026-06-15",
        fetch_monitor=fake_fetch_monitor,
        fetch_archive=lambda date_str, raw_dir: None,
    )

    assert result["archive_weibo"] == 1
    assert FALLBACK_WEIBO_SOURCE in result["sources"]
    note = (tmp_path / "output" / "2026-06-15" / "数据来源与口径.txt").read_text(encoding="utf-8")
    assert "降级说明" in note
