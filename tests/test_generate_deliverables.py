from pathlib import Path

import pandas as pd

from generate_deliverables import (
    build_runtime_paths,
    empty_archive_frame,
    normalize_monitor_rows,
    parse_run_date_arg,
    parse_weibo_archive_text,
    prepare_daily_dirs,
    run_pipeline,
)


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
