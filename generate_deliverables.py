import json
import logging
import os
import re
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from html import escape as html_escape, unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

import jieba
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor
from openpyxl import load_workbook
from openpyxl.chart import BarChart, DoughnutChart, LineChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo
from wordcloud import WordCloud


ROOT = Path(__file__).resolve().parent
MONITOR_URL = "https://vip001.net/news-wire"
MONITOR_SOURCE_NAME = "全网热搜监测页"
ARCHIVE_URL_TEMPLATE = "https://raw.githubusercontent.com/lxw15337674/weibo-trending-hot-history/master/archives/{date}.md"
ARCHIVE_REPO_URL_TEMPLATE = "https://github.com/lxw15337674/weibo-trending-hot-history/blob/master/archives/{date}.md"
WEIBO_REALTIME_URL = "https://weibo.com/ajax/side/hotSearch"
DOUYIN_REALTIME_URL = "https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/"
BAIDU_REALTIME_URL = "https://top.baidu.com/api/board?platform=pc&tab=realtime"
TOUTIAO_REALTIME_URL = "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc"
BILIBILI_REALTIME_URL = "https://s.search.bilibili.com/main/hotword"
FALLBACK_WEIBO_SOURCE = "微博实时热搜接口（降级）"
FALLBACK_DOUYIN_SOURCE = "抖音实时热搜接口（降级）"
FALLBACK_BAIDU_SOURCE = "百度实时热搜接口（降级）"
FALLBACK_TOUTIAO_SOURCE = "头条实时热搜接口（降级）"
FALLBACK_BILIBILI_SOURCE = "B站实时热搜接口（降级）"
DOUYIN_LABEL_MAP = {1: "新", 2: "热", 3: "热", 4: "爆", 5: "暖"}
TOUTIAO_LABEL_MAP = {"hot": "热", "new": "新", "boom": "爆", "warm": "暖", "fei": "沸"}
PLATFORM_ORDER = ["微博", "抖音", "百度", "头条", "B站"]
PLATFORM_META = {
    "微博": {"source": "微", "color": "red", "hex": "#ff4d6d", "mpl": "#E94B5F"},
    "抖音": {"source": "抖", "color": "teal", "hex": "#00e5ff", "mpl": "#00B8A9"},
    "百度": {"source": "百", "color": "blue", "hex": "#4f9dff", "mpl": "#2F7BFF"},
    "头条": {"source": "头", "color": "orange", "hex": "#ff9f43", "mpl": "#FF6B35"},
    "B站": {"source": "B", "color": "pink", "hex": "#ff7ab8", "mpl": "#FB7299"},
}
SOURCE_TO_PLATFORM = {meta["source"]: name for name, meta in PLATFORM_META.items()}
PLATFORM_HEX = {name: meta["mpl"] for name, meta in PLATFORM_META.items()}
WEIBO_COLOR = PLATFORM_HEX["微博"].lstrip("#")
DOUYIN_COLOR = PLATFORM_HEX["抖音"].lstrip("#")
INK = "18212B"
MUTED = "67727E"
PAPER = "#F6F4EF"
HTML_PAGE_LIMIT = 20
MAX_MONITOR_PAGES = 200
MONITOR_FETCH_WORKERS = 4
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}
RETRY_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 1.5
BEIJING_TZ = timezone(timedelta(hours=8))
TEMPLATE_PATH = ROOT / "templates" / "dashboard.html"
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    )
}
logger = logging.getLogger(__name__)

MONITOR_COLUMNS = ["平台", "标题", "记录时间", "小时", "标签", "链接", "主题分类", "主数据源"]
ARCHIVE_COLUMNS = ["标题", "微博分类", "最高热度", "可解析榜单排名", "链接"]


CATEGORY_RULES = {
    "体育赛事": "世界杯 足球 球员 球迷 巴西 德国 瑞士 卡塔尔 摩洛哥 比赛 战队 冠军 NBA 篮球 进球 国足".split(),
    "娱乐明星": "演员 明星 演唱会 电影 电视剧 节目 歌手 音乐 肖战 薛之谦 孙怡 张若昀 首映 综艺".split(),
    "社会民生": "男子 女子 老人 孩子 医院 学校 高考 房贷 小区 警方 公安 辟谣 拘留 事故 造谣".split(),
    "国际时政": "外交 总统 国家 伊朗 以色列 美国 中国 俄乌 战争 政府 联合国".split(),
    "科技商业": "科技 手机 AI 人工智能 汽车 品牌 公司 京东 小米 华为 苹果 商业 LV 游戏 技能".split(),
    "生活文化": "美景 旅游 美食 穿搭 挑战 萌宠 情书 文化 遗产 川西 洛阳 香港".split(),
}

STOPWORDS = set(
    "的 了 是 在 和 与 有 也 将 为 对 被 这 那 一个 一种 真的 回应 官宣 视频 网友 今日 最新 首次 可以 已经 进行 没有".split()
)


USAGE = "用法: python generate_deliverables.py [YYYY-MM-DD]"


def platform_for_source(source):
    return SOURCE_TO_PLATFORM.get(str(source or "").strip())


def ordered_platforms(names):
    present = {str(name) for name in names if str(name)}
    ordered = [name for name in PLATFORM_ORDER if name in present]
    ordered.extend(sorted(name for name in present if name not in PLATFORM_ORDER))
    return ordered


def get_run_date():
    return datetime.now(BEIJING_TZ).strftime("%Y-%m-%d")


def format_beijing_time(now=None):
    return (now or datetime.now(BEIJING_TZ)).astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")


def parse_run_date_arg(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return None
    if args[0] in {"-h", "--help"}:
        print(USAGE)
        print("不传日期时抓取当天数据；传入 YYYY-MM-DD 可补跑指定日期。")
        raise SystemExit(0)
    if len(args) != 1:
        raise SystemExit(USAGE)
    date_str = args[0]
    try:
        parsed = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError as exc:
        raise SystemExit(USAGE) from exc
    if parsed.strftime("%Y-%m-%d") != date_str:
        raise SystemExit(USAGE)
    return date_str


def category_for(title):
    scores = {k: sum(1 for w in words if w.lower() in title.lower()) for k, words in CATEGORY_RULES.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "其他热点"


def clean_time(value):
    text = str(value or "").strip()
    match = re.search(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})", text)
    return f"{match.group(1)} {match.group(2)}" if match else ""


def safe_link(value):
    link = str(value or "").strip()
    return link if re.match(r"^https?://", link, re.I) else ""


def empty_archive_frame():
    return pd.DataFrame(columns=ARCHIVE_COLUMNS)


def normalize_monitor_rows(rows, date_str):
    normalized = []
    for row in rows:
        ts = clean_time(row.get("time", ""))
        source = row.get("source")
        title = str(row.get("title", "")).strip()
        platform = platform_for_source(source)
        if not title or not ts.startswith(date_str) or not platform:
            continue
        label = str(row.get("label") or "").strip() or "无"
        normalized.append(
            {
                "平台": platform,
                "标题": title,
                "记录时间": ts,
                "小时": int(ts[11:13]),
                "标签": label,
                "链接": safe_link(row.get("link", "")),
                "主题分类": category_for(title),
                "主数据源": str(row.get("origin") or MONITOR_SOURCE_NAME),
            }
        )
    if not normalized:
        return pd.DataFrame(columns=MONITOR_COLUMNS)
    df = pd.DataFrame(normalized)
    df = df.sort_values(["平台", "标题", "记录时间"], kind="mergesort").drop_duplicates(["平台", "标题"], keep="first")
    df = df.sort_values(["平台", "记录时间"], kind="mergesort")
    return df.reset_index(drop=True)


def parse_weibo_archive_text(text):
    if "<!-- BEGIN -->" in text and "<!-- END -->" in text:
        body = text.split("<!-- BEGIN -->", 1)[1].split("<!-- END -->", 1)[0]
    else:
        body = text
    pattern = re.compile(r"^\d+\. \[(.*?)\]\((.*?)\) `([^`]*)` - (\d+)\s*$", re.M)
    rows = []
    for title, url, cat, heat in pattern.findall(body):
        ranks = [int(x) for x in re.findall(r"band_rank%3D(\d+)", url)]
        rows.append(
            {
                "标题": title,
                "微博分类": cat or "暂无",
                "最高热度": int(heat),
                "可解析榜单排名": min(ranks) if ranks else None,
                "链接": url,
            }
        )
    if not rows:
        return empty_archive_frame()
    return pd.DataFrame(rows, columns=ARCHIVE_COLUMNS)


def get_http_get(http_get=None):
    if http_get is not None:
        return http_get
    import requests

    return requests.get


def http_get_with_retry(http_get, url, *, timeout=30, headers=None, retries=RETRY_ATTEMPTS, backoff=RETRY_BACKOFF_SECONDS, sleep=time.sleep):
    attempts = max(1, retries)
    for attempt in range(attempts):
        try:
            response = http_get(url, timeout=timeout, headers=headers)
        except Exception:
            if attempt >= attempts - 1:
                raise
            sleep(backoff * (2**attempt))
            continue
        status = getattr(response, "status_code", 200)
        if status in RETRY_STATUS_CODES and attempt < attempts - 1:
            logger.warning("请求 %s 返回 %s，准备重试", url, status)
            sleep(backoff * (2**attempt))
            continue
        response.raise_for_status()
        return response
    raise RuntimeError(f"请求失败: {url}")


class _MonitorPageParser(HTMLParser):
    VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self._article = None
        self._capture = None

    def handle_starttag(self, tag, attrs):
        attr_map = {name: (value or "") for name, value in attrs}
        classes = set(attr_map.get("class", "").split())
        if tag == "article" and "hot-row" in classes:
            self._article = {"source": "", "title": "", "link": "", "time": "", "label": ""}
            self._capture = None
            return
        if self._article is None or tag in self.VOID_TAGS:
            return
        if self._capture is not None:
            self._capture["depth"] += 1
            return
        if tag == "span" and "source-tag" in classes:
            self._capture = {"field": "source", "tag": tag, "depth": 0}
        elif tag == "a" and "hot-title" in classes:
            self._article["link"] = attr_map.get("href", "")
            self._capture = {"field": "title", "tag": tag, "depth": 0}
        elif tag == "span" and "hot-label" in classes:
            self._capture = {"field": "label", "tag": tag, "depth": 0}
        elif tag == "div" and "captured-at" in classes:
            self._capture = {"field": "time", "tag": tag, "depth": 0}

    def handle_endtag(self, tag):
        if self._article is None or tag in self.VOID_TAGS:
            return
        if self._capture is not None:
            if self._capture["depth"] > 0:
                self._capture["depth"] -= 1
                return
            if tag == self._capture["tag"]:
                self._capture = None
            return
        if tag == "article":
            self.rows.append(self._article)
            self._article = None

    def handle_data(self, data):
        if self._article is None or self._capture is None:
            return
        field = self._capture["field"]
        self._article[field] += data


def _parse_monitor_page_html_regex(text):
    pattern = re.compile(
        r'<article class="hot-row".*?<span class="source-tag">\s*(.*?)\s*</span>.*?'
        r'<a class="hot-title" href="(.*?)"[^>]*>(.*?)</a>.*?'
        r'(?:<span class="hot-label">(.*?)</span>)?.*?'
        r'<div class="captured-at">\s*(时间：[^<]+)\s*</div>',
        re.S,
    )
    rows = []
    for source, link, title, label, captured_at in pattern.findall(text):
        rows.append(
            {
                "source": unescape(source).strip(),
                "title": unescape(title).strip(),
                "link": unescape(link).strip(),
                "time": unescape(captured_at).strip(),
                "label": unescape((label or "")).strip(),
            }
        )
    return rows


def parse_monitor_page_html(text):
    parser = _MonitorPageParser()
    try:
        parser.feed(text)
        parser.close()
    except Exception:
        logger.debug("HTMLParser 解析失败，回退到正则解析", exc_info=True)
    rows = []
    for item in parser.rows:
        row = {key: str(item.get(key, "")).strip() for key in ("source", "title", "link", "time", "label")}
        if row["source"] and row["title"] and row["time"]:
            rows.append(row)
    if rows:
        return rows
    return _parse_monitor_page_html_regex(text)


def parse_total_pages(text):
    match = re.search(r"第\s*\d+\s*/\s*(\d+)\s*页", text)
    return int(match.group(1)) if match else None


def fetch_monitor_rows(date_str, raw_dir, http_get=None):
    http_get = get_http_get(http_get)
    rows = []
    total_pages = None

    def fetch_page(page_no):
        url = MONITOR_URL if page_no == 1 else f"{MONITOR_URL}?page={page_no}"
        response = http_get_with_retry(http_get, url, headers=REQUEST_HEADERS)
        return response.text

    def process_page(page_no, html):
        nonlocal total_pages
        (raw_dir / f"vip001_page_{page_no}.html").write_text(html, encoding="utf-8")
        if total_pages is None:
            total_pages = parse_total_pages(html)
        page_rows = parse_monitor_page_html(html)
        if not page_rows:
            return True
        same_day_rows = [row for row in page_rows if clean_time(row["time"]).startswith(date_str) and platform_for_source(row.get("source"))]
        rows.extend(same_day_rows)
        dates = [clean_time(row["time"])[:10] for row in page_rows if clean_time(row["time"])]
        if dates and max(dates) < date_str:
            return True
        if total_pages is not None and page_no >= total_pages:
            return True
        if not same_day_rows and dates and min(dates) < date_str:
            return True
        if total_pages is None and "下一页" not in html:
            return True
        logger.info("已抓取 %s 第 %s 页，累计 %s 条", date_str, page_no, len(rows))
        return False

    with ThreadPoolExecutor(max_workers=MONITOR_FETCH_WORKERS) as executor:
        pending = {}
        next_page = 1
        page = 1
        while page <= MAX_MONITOR_PAGES:
            limit = MAX_MONITOR_PAGES if total_pages is None else min(MAX_MONITOR_PAGES, total_pages)
            window = 1 if page == 1 else MONITOR_FETCH_WORKERS
            while len(pending) < window and next_page <= limit:
                pending[next_page] = executor.submit(fetch_page, next_page)
                next_page += 1
            if page not in pending:
                break
            html = pending.pop(page).result()
            stop = process_page(page, html)
            page += 1
            if stop:
                for future in pending.values():
                    future.cancel()
                break
    if not rows:
        raise ValueError(f"{date_str} 无可用实时热搜数据")
    snapshot_path = raw_dir / "monitor_rows.json"
    snapshot_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows


def fetch_weibo_archive(date_str, raw_dir, http_get=None):
    http_get = get_http_get(http_get)
    url = ARCHIVE_URL_TEMPLATE.format(date=date_str)
    try:
        response = http_get_with_retry(http_get, url, headers=REQUEST_HEADERS)
        text = response.text
        (raw_dir / "weibo_archive.md").write_text(text, encoding="utf-8")
        archive = parse_weibo_archive_text(text)
        return archive if not archive.empty else empty_archive_frame()
    except Exception as exc:
        (raw_dir / "weibo_archive_error.txt").write_text(str(exc), encoding="utf-8")
        return empty_archive_frame()


def fetch_weibo_realtime(date_str, raw_dir, http_get=None, now=None, write_snapshot=True):
    http_get = get_http_get(http_get)
    headers = {
        **REQUEST_HEADERS,
        "Referer": "https://weibo.com/",
        "Accept": "application/json, text/plain, */*",
        "X-Requested-With": "XMLHttpRequest",
    }
    response = http_get_with_retry(http_get, WEIBO_REALTIME_URL, headers=headers)
    payload = response.json()
    if write_snapshot:
        (raw_dir / "fallback_weibo.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    ts = format_beijing_time(now)
    rows = []
    for item in (payload.get("data") or {}).get("realtime") or []:
        word = str(item.get("word") or "").strip()
        if not word:
            continue
        rank = item.get("realpos")
        rows.append(
            {
                "source": "微",
                "title": word,
                "link": f"https://s.weibo.com/weibo?q={quote(word, safe='')}",
                "time": f"时间：{ts}",
                "label": str(item.get("label_name") or "").strip(),
                "origin": FALLBACK_WEIBO_SOURCE,
                "heat": int(item.get("num") or 0),
                "rank": int(rank) if isinstance(rank, (int, float)) and rank else None,
            }
        )
    return rows


def fetch_douyin_realtime(date_str, raw_dir, http_get=None, now=None, write_snapshot=True):
    http_get = get_http_get(http_get)
    response = http_get_with_retry(http_get, DOUYIN_REALTIME_URL, headers=REQUEST_HEADERS)
    payload = response.json()
    if write_snapshot:
        (raw_dir / "fallback_douyin.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    ts = format_beijing_time(now)
    rows = []
    for item in payload.get("word_list") or []:
        word = str(item.get("word") or "").strip()
        if not word:
            continue
        label_code = item.get("label")
        label = DOUYIN_LABEL_MAP.get(label_code, "") if isinstance(label_code, int) else str(label_code or "")
        rows.append(
            {
                "source": "抖",
                "title": word,
                "link": f"https://www.douyin.com/search/{quote(word, safe='')}?type=general",
                "time": f"时间：{ts}",
                "label": label,
                "origin": FALLBACK_DOUYIN_SOURCE,
                "heat": int(item.get("hot_value") or 0),
                "rank": None,
            }
        )
    return rows


def fetch_baidu_realtime(date_str, raw_dir, http_get=None, now=None, write_snapshot=True):
    http_get = get_http_get(http_get)
    response = http_get_with_retry(http_get, BAIDU_REALTIME_URL, headers=REQUEST_HEADERS)
    payload = response.json()
    if write_snapshot:
        (raw_dir / "fallback_baidu.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    ts = format_beijing_time(now)
    cards = (payload.get("data") or {}).get("cards") or []
    items = []
    if cards:
        content = cards[0].get("content") or []
        if content and isinstance(content[0], dict) and "content" in content[0]:
            items = content[0].get("content") or []
        else:
            items = content
    rows = []
    for idx, item in enumerate(items):
        word = str(item.get("word") or item.get("query") or "").strip()
        if not word:
            continue
        raw_score = item.get("hotScore")
        try:
            heat = int(float(raw_score)) if raw_score not in (None, "") else 0
        except (TypeError, ValueError):
            heat = 0
        raw_index = item.get("index")
        rank = int(raw_index) + 1 if isinstance(raw_index, int) else idx + 1
        rows.append(
            {
                "source": "百",
                "title": word,
                "link": str(item.get("url") or item.get("appUrl") or f"https://www.baidu.com/s?wd={quote(word, safe='')}"),
                "time": f"时间：{ts}",
                "label": str(item.get("newHotName") or "").strip(),
                "origin": FALLBACK_BAIDU_SOURCE,
                "heat": heat,
                "rank": rank,
            }
        )
    return rows


def fetch_toutiao_realtime(date_str, raw_dir, http_get=None, now=None, write_snapshot=True):
    http_get = get_http_get(http_get)
    response = http_get_with_retry(http_get, TOUTIAO_REALTIME_URL, headers=REQUEST_HEADERS)
    payload = response.json()
    if write_snapshot:
        (raw_dir / "fallback_toutiao.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    ts = format_beijing_time(now)
    rows = []
    for idx, item in enumerate(payload.get("data") or []):
        title = str(item.get("Title") or "").strip()
        if not title:
            continue
        label_raw = str(item.get("Label") or "").strip()
        label = TOUTIAO_LABEL_MAP.get(label_raw.lower(), "" if label_raw.lower() in {"", "none"} else label_raw)
        try:
            heat = int(float(item.get("HotValue") or 0))
        except (TypeError, ValueError):
            heat = 0
        rows.append(
            {
                "source": "头",
                "title": title,
                "link": str(item.get("Url") or f"https://www.toutiao.com/search/?keyword={quote(title, safe='')}"),
                "time": f"时间：{ts}",
                "label": label,
                "origin": FALLBACK_TOUTIAO_SOURCE,
                "heat": heat,
                "rank": idx + 1,
            }
        )
    return rows


def fetch_bilibili_realtime(date_str, raw_dir, http_get=None, now=None, write_snapshot=True):
    http_get = get_http_get(http_get)
    response = http_get_with_retry(http_get, BILIBILI_REALTIME_URL, headers=REQUEST_HEADERS)
    payload = response.json()
    if write_snapshot:
        (raw_dir / "fallback_bilibili.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    ts = format_beijing_time(now)
    rows = []
    for idx, item in enumerate(payload.get("list") or []):
        word = str(item.get("keyword") or item.get("show_name") or "").strip()
        if not word:
            continue
        try:
            heat = int(float(item.get("heat_score") or 0))
        except (TypeError, ValueError):
            heat = 0
        raw_pos = item.get("pos")
        rank = int(raw_pos) if isinstance(raw_pos, int) and raw_pos else idx + 1
        rows.append(
            {
                "source": "B",
                "title": word,
                "link": f"https://search.bilibili.com/all?keyword={quote(word, safe='')}",
                "time": f"时间：{ts}",
                "label": "",
                "origin": FALLBACK_BILIBILI_SOURCE,
                "heat": heat,
                "rank": rank,
            }
        )
    return rows


REALTIME_FETCHERS = (
    ("微博", fetch_weibo_realtime),
    ("抖音", fetch_douyin_realtime),
    ("百度", fetch_baidu_realtime),
    ("头条", fetch_toutiao_realtime),
    ("B站", fetch_bilibili_realtime),
)


def fetch_all_realtime(date_str, raw_dir, http_get=None, now=None, write_snapshot=True):
    rows = []
    errors = []
    with ThreadPoolExecutor(max_workers=len(REALTIME_FETCHERS)) as executor:
        futures = [
            executor.submit(fetcher, date_str, raw_dir, http_get=http_get, now=now, write_snapshot=write_snapshot)
            for _, fetcher in REALTIME_FETCHERS
        ]
        for (name, _), future in zip(REALTIME_FETCHERS, futures):
            try:
                rows.extend(future.result())
            except Exception as exc:
                errors.append(f"{name}实时接口失败：{exc}")
    return rows, "；".join(errors)


def fetch_realtime_fallbacks(date_str, raw_dir, http_get=None, now=None):
    now = now or datetime.now(BEIJING_TZ)
    if date_str != now.astimezone(BEIJING_TZ).strftime("%Y-%m-%d"):
        raise ValueError("降级实时接口仅适用于当天数据")
    rows, errors = fetch_all_realtime(date_str, raw_dir, http_get=http_get, now=now, write_snapshot=True)
    platforms = {platform_for_source(row.get("source")) for row in rows}
    platforms.discard(None)
    if len(platforms) < 2:
        raise ValueError(f"降级实时接口未返回足够的平台数据（{errors or '无数据'}）")
    (raw_dir / "fallback_rows.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows


def fetch_monitor_with_fallback(date_str, raw_dir, http_get=None, now=None):
    try:
        return fetch_monitor_rows(date_str, raw_dir, http_get=http_get)
    except Exception as primary_exc:
        logger.warning("主数据源抓取失败，尝试降级实时接口：%s", primary_exc)
    try:
        return fetch_realtime_fallbacks(date_str, raw_dir, http_get=http_get, now=now)
    except Exception as fallback_exc:
        raise RuntimeError(f"主数据源抓取失败（{primary_exc}），降级实时接口也失败（{fallback_exc}）") from fallback_exc


def archive_from_fallback_rows(rows):
    records = []
    for row in rows:
        if row.get("source") != "微" or not row.get("heat"):
            continue
        title = str(row.get("title") or "").strip()
        if not title:
            continue
        records.append(
            {
                "标题": title,
                "微博分类": "实时热搜",
                "最高热度": int(row.get("heat") or 0),
                "可解析榜单排名": row.get("rank"),
                "链接": safe_link(row.get("link", "")),
            }
        )
    if not records:
        return empty_archive_frame()
    df = pd.DataFrame(records, columns=ARCHIVE_COLUMNS)
    return df.drop_duplicates("标题", keep="first").reset_index(drop=True)


def enrich(monitor, archive):
    archive = archive if archive is not None and not archive.empty else empty_archive_frame()
    result = monitor.merge(
        archive[["标题", "微博分类", "最高热度", "可解析榜单排名"]],
        on="标题",
        how="left",
    )
    result["微博分类"] = result["微博分类"].fillna("")
    result["最高热度"] = result["最高热度"].fillna(0).astype(int)
    result["可解析榜单排名"] = result["可解析榜单排名"].astype("Int64")
    result.insert(0, "序号", range(1, len(result) + 1))
    return result


def keyword_counts_from_titles(titles, n=50):
    jieba.setLogLevel(logging.ERROR)
    counter = Counter()
    for title in titles:
        for word in jieba.lcut(str(title or "")):
            word = word.strip().replace("#", "")
            if len(word) >= 2 and word not in STOPWORDS and not re.fullmatch(r"[\W_\d]+", word):
                counter[word] += 1
    return counter.most_common(n)


def keyword_counts(df, n=50):
    return keyword_counts_from_titles(df["标题"], n)


def setup_fonts():
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


def find_cjk_font():
    candidates = [
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
        Path("C:/Windows/Fonts/simsun.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/System/Library/Fonts/PingFang.ttc"),
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    return None


def make_charts(df, output_dir):
    setup_fonts()
    chart_dir = output_dir / "charts"
    chart_dir.mkdir(parents=True, exist_ok=True)
    platforms = ordered_platforms(df["平台"].unique())
    colors = [PLATFORM_HEX.get(platform, "#" + INK) for platform in platforms]

    counts = df["平台"].value_counts().reindex(platforms, fill_value=0)
    fig, ax = plt.subplots(figsize=(8, 4.5), facecolor=PAPER)
    ax.set_facecolor(PAPER)
    bars = ax.bar(counts.index, counts.values, color=colors, width=0.55)
    ax.bar_label(bars, fontsize=14, padding=5, color="#" + INK)
    ax.set_title("全天去重热搜数量", loc="left", fontsize=18, fontweight="bold")
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.tick_params(axis="y", left=False, labelleft=False)
    ax.grid(False)
    fig.tight_layout()
    fig.savefig(chart_dir / "platform_counts.png", dpi=180, bbox_inches="tight", facecolor=PAPER)
    plt.close(fig)

    hourly = (
        df.pivot_table(index="小时", columns="平台", values="标题", aggfunc="count", fill_value=0)
        .reindex(range(24), fill_value=0)
    )
    fig, ax = plt.subplots(figsize=(11, 4.8), facecolor=PAPER)
    ax.set_facecolor(PAPER)
    for platform in platforms:
        if platform in hourly:
            ax.plot(
                hourly.index,
                hourly[platform],
                marker="o",
                linewidth=2.5,
                markersize=4,
                label=platform,
                color=PLATFORM_HEX.get(platform, "#" + INK),
            )
    ax.set_title("新热搜被记录的小时分布", loc="left", fontsize=18, fontweight="bold")
    ax.set_xticks(range(0, 24, 2))
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", alpha=0.18)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(chart_dir / "hourly_trend.png", dpi=180, bbox_inches="tight", facecolor=PAPER)
    plt.close(fig)

    cats = pd.crosstab(df["主题分类"], df["平台"]).reindex(columns=platforms, fill_value=0)
    if not cats.empty:
        cats = cats.assign(_total=cats.sum(axis=1)).sort_values("_total", ascending=False).drop(columns="_total")
    fig, ax = plt.subplots(figsize=(10, 5.8), facecolor=PAPER)
    ax.set_facecolor(PAPER)
    cats.plot.barh(ax=ax, color=colors, width=0.75)
    ax.set_title("主题分类分布", loc="left", fontsize=18, fontweight="bold")
    ax.set_xlabel("话题数")
    ax.set_ylabel("")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(chart_dir / "categories.png", dpi=180, bbox_inches="tight", facecolor=PAPER)
    plt.close(fig)

    words = dict(keyword_counts(df, 120)) or {"热点": 1}
    wc = WordCloud(
        font_path=find_cjk_font(),
        width=1400,
        height=700,
        background_color=PAPER,
        colormap="Dark2",
        max_words=100,
        prefer_horizontal=0.9,
    ).generate_from_frequencies(words)
    wc.to_file(str(chart_dir / "wordcloud.png"))
    return hourly, cats


def style_excel(path, tables):
    wb = load_workbook(path)
    thin = Side(style="thin", color="DDE2E5")
    for ws in wb.worksheets:
        ws.freeze_panes = "A2"
        ws.sheet_view.showGridLines = False
        ws.row_dimensions[1].height = 28
        for cell in ws[1]:
            cell.font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor=INK)
            cell.alignment = Alignment(horizontal="center", vertical="center")
            if cell.value == "占比":
                for r in range(2, ws.max_row + 1):
                    ws.cell(r, cell.column).number_format = "0.0%"
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.font = Font(name="Microsoft YaHei", size=10, color=INK)
                cell.alignment = Alignment(vertical="center")
                cell.border = Border(bottom=thin)
        for col in range(1, ws.max_column + 1):
            values = [str(ws.cell(r, col).value or "") for r in range(1, min(ws.max_row, 80) + 1)]
            width = min(max(max(map(len, values)) + 2, 10), 42)
            ws.column_dimensions[get_column_letter(col)].width = width
        ws.auto_filter.ref = ws.dimensions
    for sheet, ref in tables.items():
        ws = wb[sheet]
        tab = Table(displayName="T" + re.sub(r"\W", "", sheet), ref=ref)
        tab.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True, showFirstColumn=False)
        ws.add_table(tab)

    ws = wb["平台汇总"]
    doughnut = DoughnutChart()
    doughnut.title = "平台话题数量占比"
    doughnut.add_data(Reference(ws, min_col=2, min_row=1, max_row=ws.max_row), titles_from_data=True)
    doughnut.set_categories(Reference(ws, min_col=1, min_row=2, max_row=ws.max_row))
    doughnut.height, doughnut.width = 7, 10
    ws.add_chart(doughnut, f"{get_column_letter(ws.max_column + 1)}2")

    ws = wb["小时分布"]
    line = LineChart()
    line.title = "小时分布"
    line.add_data(Reference(ws, min_col=2, max_col=ws.max_column, min_row=1, max_row=25), titles_from_data=True)
    line.set_categories(Reference(ws, min_col=1, min_row=2, max_row=25))
    line.height, line.width = 8, 16
    ws.add_chart(line, f"{get_column_letter(ws.max_column + 1)}2")

    ws = wb["主题分析"]
    bar = BarChart()
    bar.type = "bar"
    bar.title = "主题分类"
    bar.add_data(Reference(ws, min_col=2, max_col=ws.max_column, min_row=1, max_row=ws.max_row), titles_from_data=True)
    bar.set_categories(Reference(ws, min_col=1, min_row=2, max_row=ws.max_row))
    bar.height, bar.width = 9, 15
    ws.add_chart(bar, f"{get_column_letter(ws.max_column + 1)}2")
    wb.save(path)


def build_sources_table(date_str, archive_available, sources=None):
    archive_note = "小时级历史归档，用于热度与分类补充" if archive_available else "未获取到当日微博补充源，本次报告仅保留主源字段"
    rows = [
        ["统计日期", date_str, "北京时间（Asia/Shanghai）"],
        ["统计口径", "全天去重", "当天公开历史源出现过至少一次的唯一标题"],
        ["主数据源", MONITOR_URL, "公开页面声明每2分钟同步；本次抽取监测页出现的全部热搜平台"],
        ["微博补充源", ARCHIVE_REPO_URL_TEMPLATE.format(date=date_str), archive_note],
    ]
    if sources:
        rows.append(["实际抓取来源", " / ".join(sources), "逐条来源见“全天去重榜单”的“主数据源”列"])
    if any("降级" in source for source in sources or []):
        rows.append(["降级说明", "主监测页不可用时启用平台实时接口", "降级数据为抓取时刻实时快照，不代表全天记录流"])
    rows.append(["覆盖限制", "非平台官方完整日志", "受公开源抓取成功率、去重逻辑和页面保留策略影响"])
    return pd.DataFrame(rows, columns=["项目", "内容", "说明"])


def make_excel(df, archive, hourly, cats, output_dir, date_str, archive_available, sources=None):
    path = output_dir / f"{date_str}_全网热搜全天汇总.xlsx"
    platforms = ordered_platforms(df["平台"].unique())
    summary = (
        df.groupby("平台")
        .agg(全天去重话题数=("标题", "count"), 有标签话题数=("标签", lambda x: (x != "无").sum()), 最早记录=("记录时间", "min"), 最晚记录=("记录时间", "max"))
        .reset_index()
    )
    summary["占比"] = summary["全天去重话题数"] / summary["全天去重话题数"].sum()
    hourly_out = hourly.reindex(columns=platforms, fill_value=0).reset_index()
    cats_out = cats.reindex(columns=platforms, fill_value=0).reset_index()
    tags = pd.crosstab(df["标签"], df["平台"]).reindex(columns=platforms, fill_value=0).reset_index()
    source_table = build_sources_table(date_str, archive_available, sources)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="全天去重榜单", index=False)
        summary.to_excel(writer, sheet_name="平台汇总", index=False)
        hourly_out.to_excel(writer, sheet_name="小时分布", index=False)
        cats_out.to_excel(writer, sheet_name="主题分析", index=False)
        tags.to_excel(writer, sheet_name="标签分析", index=False)
        archive.to_excel(writer, sheet_name="微博补充数据", index=False)
        source_table.to_excel(writer, sheet_name="来源说明", index=False)
    tables = {
        "全天去重榜单": f"A1:{get_column_letter(len(df.columns))}{len(df)+1}",
        "平台汇总": f"A1:{get_column_letter(len(summary.columns))}{len(summary)+1}",
        "主题分析": f"A1:{get_column_letter(len(cats_out.columns))}{len(cats_out)+1}",
        "标签分析": f"A1:{get_column_letter(len(tags.columns))}{len(tags)+1}",
        "微博补充数据": f"A1:{get_column_letter(len(archive.columns))}{len(archive)+1}",
        "来源说明": f"A1:C{len(source_table)+1}",
    }
    style_excel(path, tables)
    return path


def set_cell_fill(cell, color):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), color)
    tc_pr.append(shd)


def set_doc_fonts(doc):
    styles = doc.styles
    styles["Normal"].font.name = "Microsoft YaHei"
    styles["Normal"]._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    styles["Normal"].font.size = Pt(9)
    for name, size, color in [("Title", 28, INK), ("Heading 1", 18, INK), ("Heading 2", 13, INK)]:
        styles[name].font.name = "Microsoft YaHei"
        styles[name]._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
        styles[name].font.size = Pt(size)
        styles[name].font.color.rgb = RGBColor.from_string(color)


def add_kpi_table(doc, items):
    table = doc.add_table(rows=1, cols=len(items))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    for cell, (value, label, color) in zip(table.rows[0].cells, items):
        set_cell_fill(cell, color)
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(str(value) + "\n")
        run.bold, run.font.size, run.font.color.rgb = True, Pt(22), RGBColor(255, 255, 255)
        run = p.add_run(label)
        run.font.size, run.font.color.rgb = Pt(9), RGBColor(255, 255, 255)
    return table


def build_word_notes(date_str, archive_count, sources=None, platforms=None):
    archive_line = (
        f"微博补充源为小时级历史归档，本次匹配到 {archive_count} 条去重话题并补充热度/分类信息。"
        if archive_count
        else "微博补充源本次未获取到可用数据，因此报告中的微博热度和补充分类字段可能为空。"
    )
    platform_text = "、".join(platforms or [])
    notes = [
        f"主数据源为公开全网热搜监测页；本报告抽取 {date_str} 的多平台公开监测数据" + (f"（{platform_text}）。" if platform_text else "。"),
        "全天去重指当天公开历史源中出现过至少一次的唯一标题，不代表平台官方完整日志。",
        "主数据源呈现的是新记录流，不提供所有话题的持续在榜时长和实时名次。",
        archive_line,
        "主题分类由关键词规则生成，仅用于结构观察，不构成平台官方分类。",
    ]
    if any("降级" in source for source in sources or []):
        notes.insert(0, "本次主监测页抓取失败，已启用平台实时热搜接口作为降级数据源；降级数据仅代表抓取时刻的实时快照，不代表全天记录流。")
    return notes


def make_word(df, archive, output_dir, date_str, sources=None):
    path = output_dir / f"{date_str}_全网热搜分析报告.docx"
    platforms = ordered_platforms(df["平台"].unique())
    platform_counts = {platform: int((df["平台"] == platform).sum()) for platform in platforms}
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Cm(1.8)
    section.bottom_margin = Cm(1.8)
    section.left_margin = Cm(1.8)
    section.right_margin = Cm(1.8)
    set_doc_fonts(doc)

    title = doc.add_paragraph(style="Title")
    title.add_run("全网热搜\n观察日报")
    sub = doc.add_paragraph(f"{date_str}｜全天去重汇总｜多平台公开历史数据源")
    sub.runs[0].font.color.rgb = RGBColor.from_string(MUTED)
    sub.runs[0].font.size = Pt(11)

    kpi_items = [(len(df), "多平台去重总数", INK)]
    for platform in platforms:
        color = PLATFORM_HEX.get(platform, "#" + INK).lstrip("#")
        kpi_items.append((platform_counts[platform], f"{platform}去重话题", color))
    add_kpi_table(doc, kpi_items)

    doc.add_heading("执行摘要", level=1)
    peak = df.groupby(["小时", "平台"]).size().reset_index(name="数量").sort_values("数量", ascending=False).iloc[0]
    top_cat = df["主题分类"].value_counts().idxmax()
    counts_text = "、".join(f"{platform} {platform_counts[platform]} 条" for platform in platforms)
    doc.add_paragraph(
        f"公开历史监测数据共识别 {len(df)} 条多平台全天去重热搜，其中{counts_text}。"
        f"新话题记录最密集的单个平台小时为 {int(peak['小时']):02d}:00，出现 {int(peak['数量'])} 条；"
        f"规则分类中数量最多的是“{top_cat}”。微博小时级补充归档另提供 {len(archive)} 条去重话题，用于交叉验证与热度补充。"
    )
    doc.add_picture(str(output_dir / "charts" / "platform_counts.png"), width=Inches(5.8))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER

    doc.add_heading("时间与主题结构", level=1)
    doc.add_picture(str(output_dir / "charts" / "hourly_trend.png"), width=Inches(6.7))
    doc.add_picture(str(output_dir / "charts" / "categories.png"), width=Inches(6.7))
    doc.add_heading("高频热词", level=1)
    doc.add_picture(str(output_dir / "charts" / "wordcloud.png"), width=Inches(6.7))

    doc.add_heading("代表性热点", level=1)
    for platform in platforms:
        doc.add_heading(platform, level=2)
        subset = df[df["平台"] == platform].copy()
        if platform == "微博":
            subset = subset.sort_values(["最高热度", "记录时间"], ascending=[False, False])
        else:
            subset = subset.sort_values("记录时间", ascending=False)
        for _, row in subset.head(12).iterrows():
            p = doc.add_paragraph(style=None)
            p.add_run(row["标题"]).bold = True
            p.add_run(f"  · {row['主题分类']} · {row['记录时间'][11:16]}")
            p.runs[-1].font.color.rgb = RGBColor.from_string(MUTED)

    doc.add_heading("数据口径与限制", level=1)
    for note in build_word_notes(date_str, len(archive), sources=sources, platforms=platforms):
        doc.add_paragraph(note, style="List Bullet")

    new_section = doc.add_section()
    new_section.orientation = WD_ORIENT.LANDSCAPE
    new_section.page_width, new_section.page_height = section.page_height, section.page_width
    doc.add_heading("附录：全天去重完整榜单", level=1)
    table = doc.add_table(rows=1, cols=6)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"
    headers = ["序号", "平台", "记录时间", "主题分类", "标签", "标题"]
    for cell, header in zip(table.rows[0].cells, headers):
        cell.text = header
        set_cell_fill(cell, INK)
        for run in cell.paragraphs[0].runs:
            run.font.color.rgb = RGBColor(255, 255, 255)
            run.bold = True
    for _, row in df.sort_values(["平台", "记录时间"]).iterrows():
        cells = table.add_row().cells
        values = [row["序号"], row["平台"], row["记录时间"], row["主题分类"], row["标签"], row["标题"]]
        for cell, value in zip(cells, values):
            cell.text = str(value)
    doc.save(path)
    return path


def json_for_script(obj):
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def build_html(date_str, payload):
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    stamp = date_str.replace("-", " / ")
    return (
        template.replace("__DATE__", html_escape(date_str))
        .replace("__STAMP__", html_escape(stamp))
        .replace("__PAGE_LIMIT__", str(HTML_PAGE_LIMIT))
        .replace("__DATA__", payload)
    )


def make_html(df, archive, output_dir, date_str):
    path = output_dir / f"{date_str}_全网热搜可视化大屏.html"
    records = df.astype(object).where(pd.notna(df), "").to_dict("records")
    keywords = keyword_counts(df, 35)
    platforms = ordered_platforms(df["平台"].unique())
    platform_stats = [
        {
            "name": platform,
            "count": int((df["平台"] == platform).sum()),
            "color": PLATFORM_META.get(platform, {}).get("hex", "#18212B"),
        }
        for platform in platforms
    ]
    tops = {}
    for platform in platforms:
        subset = df[df["平台"] == platform].copy()
        if platform == "微博":
            subset = subset.sort_values(["最高热度", "记录时间"], ascending=[False, False])
        else:
            subset = subset.sort_values("记录时间", ascending=False)
        subset = subset.head(10)
        tops[platform] = subset.astype(object).where(pd.notna(subset), "").to_dict("records")
    top_weibo = archive.sort_values("最高热度", ascending=False).head(10).fillna("").to_dict("records")
    top_douyin = tops.get("抖音", [])
    payload = json_for_script(
        {
            "records": records,
            "keywords": keywords,
            "platforms": platform_stats,
            "tops": tops,
            "topWeibo": top_weibo,
            "topDouyin": top_douyin,
        }
    )
    path.write_text(build_html(date_str, payload), encoding="utf-8")
    return path


def write_source_note(output_dir, date_str, archive_available, sources=None):
    archive_line = ARCHIVE_REPO_URL_TEMPLATE.format(date=date_str) if archive_available else "当日微博补充源未获取成功"
    lines = [
        f"统计日期：{date_str}（北京时间）",
        f"主数据源：{MONITOR_URL}",
        f"微博补充源：{archive_line}",
    ]
    if sources:
        lines.append(f"实际抓取来源：{' / '.join(sources)}")
    if any("降级" in source for source in sources or []):
        lines.append("降级说明：主监测页不可用时启用平台实时接口，降级数据为抓取时刻实时快照，不代表全天记录流。")
    lines.append("口径：当天公开历史源出现过至少一次的唯一标题；非平台官方完整日志。")
    path = output_dir / "数据来源与口径.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def validate(df, files, date_str):
    if df.empty:
        raise ValueError("生成结果为空")
    platforms = set(df["平台"])
    if len(platforms) < 2:
        raise ValueError(f"平台数据不完整：{sorted(platforms)}")
    if not df["记录时间"].astype(str).str.startswith(date_str).all():
        raise ValueError("存在不属于目标日期的记录")
    if df.duplicated(["平台", "标题"]).any():
        raise ValueError("存在重复的平台+标题记录")
    for path in files:
        if not path.exists() or path.stat().st_size <= 1000:
            raise ValueError(f"交付物缺失或过小：{path}")
    workbook = load_workbook(files[0], read_only=True)
    workbook.close()
    Document(files[1])


class PipelineBusyError(RuntimeError):
    pass


def _pid_alive(pid):
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong()
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return exit_code.value == 259
                return False
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


@contextmanager
def pipeline_lock(root, stale_seconds=1800):
    lock_dir = Path(root) / "logs"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / ".pipeline.lock"
    acquired = False
    for _ in range(2):
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age = time.time() - lock_path.stat().st_mtime
                raw = lock_path.read_text(encoding="ascii", errors="ignore").strip()
                holder = int(raw) if raw.isdigit() else 0
            except FileNotFoundError:
                continue
            except Exception:
                age, holder = 0, 0
            if holder == os.getpid() or (holder and _pid_alive(holder)):
                raise PipelineBusyError("已有抓取任务正在运行，请稍后再试")
            if holder == 0 and age <= stale_seconds:
                raise PipelineBusyError("已有抓取任务正在运行，请稍后再试")
            try:
                lock_path.unlink()
            except FileNotFoundError:
                pass
            continue
        else:
            try:
                os.write(fd, str(os.getpid()).encode("ascii"))
            finally:
                os.close(fd)
            acquired = True
            break
    if not acquired:
        raise PipelineBusyError("已有抓取任务正在运行，请稍后再试")
    try:
        yield
    finally:
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass


def run_pipeline(root=ROOT, date_str=None, fetch_monitor=None, fetch_archive=None):
    date_str = date_str or get_run_date()
    with pipeline_lock(root):
        return _run_pipeline(root, date_str, fetch_monitor, fetch_archive)


def _run_pipeline(root, date_str, fetch_monitor, fetch_archive):
    with tempfile.TemporaryDirectory(prefix=f"hotsearch_{date_str}_") as temp_dir:
        work_root = Path(temp_dir)
        work_output_dir = work_root / "output"
        raw_dir = work_root / "raw"
        work_output_dir.mkdir(parents=True, exist_ok=True)
        raw_dir.mkdir(parents=True, exist_ok=True)

        if fetch_monitor is None:
            monitor_rows = fetch_monitor_with_fallback(date_str, raw_dir)
        else:
            monitor_rows = fetch_monitor(date_str, raw_dir)
        monitor = normalize_monitor_rows(monitor_rows, date_str)
        if monitor.empty:
            raise ValueError(f"{date_str} 无可用实时热搜数据")

        if fetch_archive is None:
            archive = fetch_weibo_archive(date_str, raw_dir)
        else:
            archive = fetch_archive(date_str, raw_dir)
        if archive is None or archive.empty:
            archive = empty_archive_frame()
        fallback_archive = archive_from_fallback_rows(monitor_rows)
        if not fallback_archive.empty:
            archive = pd.concat([archive, fallback_archive], ignore_index=True).drop_duplicates("标题", keep="first")

        df = enrich(monitor, archive)
        sources = sorted(str(source) for source in df["主数据源"].dropna().unique())
        hourly, cats = make_charts(df, work_output_dir)
        archive_available = not archive.empty
        excel = make_excel(df, archive, hourly, cats, work_output_dir, date_str, archive_available, sources=sources)
        word = make_word(df, archive, work_output_dir, date_str, sources=sources)
        html = make_html(df, archive, work_output_dir, date_str)
        note = write_source_note(work_output_dir, date_str, archive_available, sources=sources)
        validate(df, [excel, word, html], date_str)

        platform_counts = {platform: int((df["平台"] == platform).sum()) for platform in ordered_platforms(df["平台"].unique())}
        summary = {
            "date": date_str,
            "rows": len(df),
            "weibo": platform_counts.get("微博", 0),
            "douyin": platform_counts.get("抖音", 0),
            "platforms": platform_counts,
            "archive_weibo": len(archive),
            "sources": sources,
            "generated_at": format_beijing_time(),
            "html": html.name,
        }
        try:
            from backend.db import save_daily_topics, save_report_files, save_report_summary

            db_path = Path(root) / "data" / "hotsearch.db"
            save_report_summary(summary, db_path=db_path)
            save_daily_topics(df, date_str, db_path=db_path)
            save_report_files(date_str, [excel, word, html, note], db_path=db_path)
        except Exception:
            logger.warning("写入 SQLite 失败", exc_info=True)
    return summary


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    try:
        summary = run_pipeline(date_str=parse_run_date_arg())
    except SystemExit:
        raise
    except Exception as exc:
        print(f"生成失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
