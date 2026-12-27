import logging
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import jieba


WEIBO_REALTIME_URL = "https://weibo.com/ajax/side/hotSearch"
DOUYIN_REALTIME_URL = "https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/"
BAIDU_REALTIME_URL = "https://top.baidu.com/api/board?platform=pc&tab=realtime"
TOUTIAO_REALTIME_URL = "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc"
BILIBILI_REALTIME_URL = "https://s.search.bilibili.com/main/hotword"
DOUYIN_LABEL_MAP = {1: "新", 2: "热", 3: "热", 4: "爆", 5: "暖"}
TOUTIAO_LABEL_MAP = {"hot": "热", "new": "新", "boom": "爆", "warm": "暖", "fei": "沸"}
PLATFORM_ORDER = ["微博", "抖音", "百度", "头条", "B站"]
SOURCE_TO_PLATFORM = {"微": "微博", "抖": "抖音", "百": "百度", "头": "头条", "B": "B站"}
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}
RETRY_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 1.5
BEIJING_TZ = timezone(timedelta(hours=8))
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    )
}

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


def platform_for_source(source):
    return SOURCE_TO_PLATFORM.get(str(source or "").strip())


def ordered_platforms(names):
    present = {str(name) for name in names if str(name)}
    ordered = [name for name in PLATFORM_ORDER if name in present]
    ordered.extend(sorted(name for name in present if name not in PLATFORM_ORDER))
    return ordered


def format_beijing_time(now=None):
    return (now or datetime.now(BEIJING_TZ)).astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")


def category_for(title):
    scores = {k: sum(1 for w in words if w.lower() in title.lower()) for k, words in CATEGORY_RULES.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "其他热点"


def safe_link(value):
    link = str(value or "").strip()
    return link if re.match(r"^https?://", link, re.I) else ""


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
            logging.getLogger(__name__).warning("请求 %s 返回 %s，准备重试", url, status)
            sleep(backoff * (2**attempt))
            continue
        response.raise_for_status()
        return response
    raise RuntimeError(f"请求失败: {url}")


def fetch_weibo_realtime(http_get=None, now=None):
    http_get = get_http_get(http_get)
    headers = {
        **REQUEST_HEADERS,
        "Referer": "https://weibo.com/",
        "Accept": "application/json, text/plain, */*",
        "X-Requested-With": "XMLHttpRequest",
    }
    response = http_get_with_retry(http_get, WEIBO_REALTIME_URL, headers=headers)
    payload = response.json()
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
                "heat": int(item.get("num") or 0),
                "rank": int(rank) if isinstance(rank, (int, float)) and rank else None,
            }
        )
    return rows


def fetch_douyin_realtime(http_get=None, now=None):
    http_get = get_http_get(http_get)
    response = http_get_with_retry(http_get, DOUYIN_REALTIME_URL, headers=REQUEST_HEADERS)
    payload = response.json()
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
                "heat": int(item.get("hot_value") or 0),
                "rank": None,
            }
        )
    return rows


def fetch_baidu_realtime(http_get=None, now=None):
    http_get = get_http_get(http_get)
    response = http_get_with_retry(http_get, BAIDU_REALTIME_URL, headers=REQUEST_HEADERS)
    payload = response.json()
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
                "heat": heat,
                "rank": rank,
            }
        )
    return rows


def fetch_toutiao_realtime(http_get=None, now=None):
    http_get = get_http_get(http_get)
    response = http_get_with_retry(http_get, TOUTIAO_REALTIME_URL, headers=REQUEST_HEADERS)
    payload = response.json()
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
                "heat": heat,
                "rank": idx + 1,
            }
        )
    return rows


def fetch_bilibili_realtime(http_get=None, now=None):
    http_get = get_http_get(http_get)
    response = http_get_with_retry(http_get, BILIBILI_REALTIME_URL, headers=REQUEST_HEADERS)
    payload = response.json()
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


def fetch_all_realtime(http_get=None, now=None):
    rows = []
    errors = []
    with ThreadPoolExecutor(max_workers=len(REALTIME_FETCHERS)) as executor:
        futures = [executor.submit(fetcher, http_get=http_get, now=now) for _, fetcher in REALTIME_FETCHERS]
        for (name, _), future in zip(REALTIME_FETCHERS, futures):
            try:
                rows.extend(future.result())
            except Exception as exc:
                errors.append(f"{name}实时接口失败：{exc}")
    return rows, "；".join(errors)


def keyword_counts_from_titles(titles, n=50):
    jieba.setLogLevel(logging.ERROR)
    counter = Counter()
    for title in titles:
        for word in jieba.lcut(str(title or "")):
            word = word.strip().replace("#", "")
            if len(word) >= 2 and word not in STOPWORDS and not re.fullmatch(r"[\W_\d]+", word):
                counter[word] += 1
    return counter.most_common(n)
