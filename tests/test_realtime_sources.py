import json
from datetime import datetime

from realtime_sources import (
    BEIJING_TZ,
    category_for,
    fetch_all_realtime,
    http_get_with_retry,
    keyword_counts_from_titles,
    ordered_platforms,
    platform_for_source,
    safe_link,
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


def test_platform_category_and_link_helpers():
    assert platform_for_source("微") == "微博"
    assert platform_for_source("抖") == "抖音"
    assert platform_for_source("百") == "百度"
    assert platform_for_source("头") == "头条"
    assert platform_for_source("B") == "B站"
    assert platform_for_source("知") is None

    assert ordered_platforms(["B站", "未知平台", "微博", "抖音"]) == ["微博", "抖音", "B站", "未知平台"]
    assert category_for("国足球迷热议比赛") == "体育赛事"
    assert category_for("完全无关的句子") == "其他热点"
    assert safe_link("https://example.test/a") == "https://example.test/a"
    assert safe_link("javascript:alert(1)") == ""
    assert safe_link("") == ""


def test_keyword_counts_from_titles_filters_stopwords_and_short_words():
    counts = dict(keyword_counts_from_titles(["苹果 香蕉", "苹果", "的"], 10))

    assert counts["苹果"] == 2
    assert counts["香蕉"] == 1
    assert "的" not in counts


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


def test_fetch_all_realtime_parses_multiple_platforms():
    def fake_get(url, timeout=30, headers=None):
        if "weibo.com" in url:
            return _FakeResponse(payload={"data": {"realtime": [{"word": "微博热词", "num": 100, "label_name": "新", "realpos": 1}]}})
        if "iesdouyin" in url:
            return _FakeResponse(payload={"word_list": [{"word": "抖音热词", "hot_value": 200, "label": 3}]})
        if "top.baidu.com" in url:
            return _FakeResponse(
                payload={
                    "data": {
                        "cards": [
                            {"content": [{"content": [{"word": "百度热词", "hotScore": "300", "url": "https://baidu.test/a", "newHotName": "热", "index": 0}]}]}
                        ]
                    }
                }
            )
        if "toutiao.com" in url:
            return _FakeResponse(payload={"data": [{"Title": "头条热词", "HotValue": "400", "Url": "https://toutiao.test/a", "Label": "hot"}]})
        if "bilibili.com" in url:
            return _FakeResponse(payload={"list": [{"keyword": "B站热词", "heat_score": 500, "pos": 1}]})
        raise AssertionError(url)

    now = datetime(2026, 6, 15, 10, 30, 0, tzinfo=BEIJING_TZ)
    rows, errors = fetch_all_realtime(http_get=fake_get, now=now)

    assert errors == ""
    assert [platform_for_source(row["source"]) for row in rows] == ["微博", "抖音", "百度", "头条", "B站"]
    by_platform = {platform_for_source(row["source"]): row for row in rows}
    assert by_platform["微博"]["title"] == "微博热词"
    assert by_platform["微博"]["heat"] == 100 and by_platform["微博"]["rank"] == 1
    assert by_platform["微博"]["label"] == "新"
    assert by_platform["微博"]["link"].startswith("https://s.weibo.com/weibo?q=")
    assert by_platform["抖音"]["title"] == "抖音热词"
    assert by_platform["抖音"]["heat"] == 200 and by_platform["抖音"]["label"] == "热"
    assert by_platform["抖音"]["link"].startswith("https://www.douyin.com/search/")
    assert by_platform["百度"]["title"] == "百度热词"
    assert by_platform["百度"]["heat"] == 300
    assert by_platform["百度"]["rank"] == 1
    assert by_platform["头条"]["title"] == "头条热词"
    assert by_platform["头条"]["label"] == "热"
    assert by_platform["B站"]["title"] == "B站热词"
    assert by_platform["B站"]["heat"] == 500
    assert all(row["time"] == "时间：2026-06-15 10:30:00" for row in rows)


def test_fetch_all_realtime_reports_errors_in_platform_order():
    def fake_get(url, timeout=30, headers=None):
        if "weibo.com" in url:
            return _FakeResponse(payload={"data": {"realtime": [{"word": "微博热词", "num": 100, "realpos": 1}]}})
        raise RuntimeError("boom")

    rows, errors = fetch_all_realtime(http_get=fake_get)

    assert [row["title"] for row in rows] == ["微博热词"]
    assert errors == "；".join(f"{name}实时接口失败：boom" for name in ("抖音", "百度", "头条", "B站"))
