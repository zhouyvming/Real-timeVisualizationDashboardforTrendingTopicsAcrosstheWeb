import json
import re
import shutil
import sys
from collections import Counter
from datetime import datetime
from html import unescape
from pathlib import Path

import jieba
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
WEIBO_COLOR = "E94B5F"
DOUYIN_COLOR = "00B8A9"
INK = "18212B"
MUTED = "67727E"
PAPER = "#F6F4EF"
HTML_PAGE_LIMIT = 20
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    )
}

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


def get_run_date():
    return datetime.now().strftime("%Y-%m-%d")


def parse_run_date_arg(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    usage = "用法: python generate_deliverables.py [YYYY-MM-DD]"
    if not args:
        return None
    if len(args) != 1:
        raise SystemExit(usage)
    date_str = args[0]
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError as exc:
        raise SystemExit(usage) from exc
    return date_str


def build_runtime_paths(root, date_str):
    output_root = root / "output"
    return {
        "root": root,
        "date": date_str,
        "output_dir": output_root / date_str,
        "work_output_dir": output_root / f".{date_str}.tmp",
        "raw_dir": root / "data" / "raw" / date_str,
    }


def prepare_daily_dirs(runtime):
    work_output_dir = runtime["work_output_dir"]
    raw_dir = runtime["raw_dir"]
    if work_output_dir.exists():
        shutil.rmtree(work_output_dir)
    work_output_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)


def publish_daily_output(runtime):
    output_dir = runtime["output_dir"]
    work_output_dir = runtime["work_output_dir"]
    backup_dir = output_dir.parent / f".{runtime['date']}.backup"

    if backup_dir.exists():
        shutil.rmtree(backup_dir)
    if output_dir.exists():
        shutil.move(str(output_dir), str(backup_dir))

    try:
        shutil.move(str(work_output_dir), str(output_dir))
    except Exception:
        if backup_dir.exists() and not output_dir.exists():
            shutil.move(str(backup_dir), str(output_dir))
        raise
    else:
        if backup_dir.exists():
            shutil.rmtree(backup_dir)


def category_for(title):
    scores = {k: sum(1 for w in words if w.lower() in title.lower()) for k, words in CATEGORY_RULES.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "其他热点"


def clean_time(value):
    text = str(value).strip()
    match = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", text)
    return match.group(1) if match else text[-19:]


def empty_archive_frame():
    return pd.DataFrame(columns=ARCHIVE_COLUMNS)


def normalize_monitor_rows(rows, date_str):
    normalized = []
    for row in rows:
        ts = clean_time(row.get("time", ""))
        source = row.get("source")
        if not ts.startswith(date_str) or source not in {"微", "抖"}:
            continue
        platform = "微博" if source == "微" else "抖音"
        normalized.append(
            {
                "平台": platform,
                "标题": str(row.get("title", "")).strip(),
                "记录时间": ts,
                "小时": int(ts[11:13]),
                "标签": (row.get("label") or "无").strip() or "无",
                "链接": row.get("link", ""),
                "主题分类": category_for(str(row.get("title", ""))),
                "主数据源": MONITOR_SOURCE_NAME,
            }
        )
    if not normalized:
        return pd.DataFrame(columns=MONITOR_COLUMNS)
    df = pd.DataFrame(normalized).drop_duplicates(["平台", "标题"]).sort_values(["平台", "记录时间"])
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


def parse_monitor_page_html(text):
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


def fetch_monitor_rows(date_str, raw_dir, http_get=None):
    http_get = get_http_get(http_get)
    rows = []
    page = 1
    while True:
        url = MONITOR_URL if page == 1 else f"{MONITOR_URL}?page={page}"
        response = http_get(url, timeout=30, headers=REQUEST_HEADERS)
        response.raise_for_status()
        html = response.text
        (raw_dir / f"vip001_page_{page}.html").write_text(html, encoding="utf-8")
        page_rows = parse_monitor_page_html(html)
        if not page_rows:
            break
        same_day_rows = [row for row in page_rows if clean_time(row["time"]).startswith(date_str) and row["source"] in {"微", "抖"}]
        rows.extend(same_day_rows)
        timestamps = [clean_time(row["time"])[:10] for row in page_rows if clean_time(row["time"])]
        if timestamps and max(timestamps) < date_str:
            break
        if same_day_rows and "下一页" not in html:
            break
        if not same_day_rows and timestamps and min(timestamps) < date_str:
            break
        page += 1
        if page > 200:
            break
    if not rows:
        raise ValueError(f"{date_str} 无可用微博/抖音实时数据")
    snapshot_path = raw_dir / "monitor_rows.json"
    snapshot_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows


def fetch_weibo_archive(date_str, raw_dir, http_get=None):
    http_get = get_http_get(http_get)
    url = ARCHIVE_URL_TEMPLATE.format(date=date_str)
    try:
        response = http_get(url, timeout=30, headers=REQUEST_HEADERS)
        response.raise_for_status()
        text = response.text
        (raw_dir / "weibo_archive.md").write_text(text, encoding="utf-8")
        archive = parse_weibo_archive_text(text)
        return archive if not archive.empty else empty_archive_frame()
    except Exception as exc:
        (raw_dir / "weibo_archive_error.txt").write_text(str(exc), encoding="utf-8")
        return empty_archive_frame()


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


def keyword_counts(df, n=50):
    counter = Counter()
    for title in df["标题"]:
        for word in jieba.lcut(title):
            word = word.strip().replace("#", "")
            if len(word) >= 2 and word not in STOPWORDS and not re.fullmatch(r"\d+", word):
                counter[word] += 1
    return counter.most_common(n)


def setup_fonts():
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


def make_charts(df, output_dir):
    setup_fonts()
    chart_dir = output_dir / "charts"
    chart_dir.mkdir(parents=True, exist_ok=True)

    counts = df["平台"].value_counts().reindex(["微博", "抖音"], fill_value=0)
    fig, ax = plt.subplots(figsize=(8, 4.5), facecolor=PAPER)
    ax.set_facecolor(PAPER)
    bars = ax.bar(counts.index, counts.values, color=["#" + WEIBO_COLOR, "#" + DOUYIN_COLOR], width=0.55)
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
    for platform, color in [("微博", WEIBO_COLOR), ("抖音", DOUYIN_COLOR)]:
        if platform in hourly:
            ax.plot(hourly.index, hourly[platform], marker="o", linewidth=2.5, markersize=4, label=platform, color="#" + color)
    ax.set_title("新热搜被记录的小时分布", loc="left", fontsize=18, fontweight="bold")
    ax.set_xticks(range(0, 24, 2))
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", alpha=0.18)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(chart_dir / "hourly_trend.png", dpi=180, bbox_inches="tight", facecolor=PAPER)
    plt.close(fig)

    cats = pd.crosstab(df["主题分类"], df["平台"]).reindex(columns=["微博", "抖音"], fill_value=0)
    if not cats.empty:
        cats = cats.sort_values(["微博", "抖音"], ascending=False)
    fig, ax = plt.subplots(figsize=(10, 5.8), facecolor=PAPER)
    ax.set_facecolor(PAPER)
    cats.plot.barh(ax=ax, color=["#" + WEIBO_COLOR, "#" + DOUYIN_COLOR], width=0.75)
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
        font_path="C:/Windows/Fonts/msyh.ttc",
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
    doughnut.add_data(Reference(ws, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    doughnut.set_categories(Reference(ws, min_col=1, min_row=2, max_row=3))
    doughnut.height, doughnut.width = 7, 10
    ws.add_chart(doughnut, "F2")

    ws = wb["小时分布"]
    line = LineChart()
    line.title = "小时分布"
    line.add_data(Reference(ws, min_col=2, max_col=3, min_row=1, max_row=25), titles_from_data=True)
    line.set_categories(Reference(ws, min_col=1, min_row=2, max_row=25))
    line.height, line.width = 8, 16
    ws.add_chart(line, "E2")

    ws = wb["主题分析"]
    bar = BarChart()
    bar.type = "bar"
    bar.title = "主题分类"
    bar.add_data(Reference(ws, min_col=2, max_col=3, min_row=1, max_row=ws.max_row), titles_from_data=True)
    bar.set_categories(Reference(ws, min_col=1, min_row=2, max_row=ws.max_row))
    bar.height, bar.width = 9, 15
    ws.add_chart(bar, "E2")
    wb.save(path)


def build_sources_table(date_str, archive_available):
    archive_note = "小时级历史归档，用于热度与分类补充" if archive_available else "未获取到当日微博补充源，本次报告仅保留主源字段"
    return pd.DataFrame(
        [
            ["统计日期", date_str, "北京时间（Asia/Shanghai）"],
            ["统计口径", "全天去重", "当天公开历史源出现过至少一次的唯一标题"],
            ["主数据源", MONITOR_URL, "公开页面声明每2分钟同步；本次抽取微博与抖音"],
            ["微博补充源", ARCHIVE_REPO_URL_TEMPLATE.format(date=date_str), archive_note],
            ["覆盖限制", "非平台官方完整日志", "受公开源抓取成功率、去重逻辑和页面保留策略影响"],
        ],
        columns=["项目", "内容", "说明"],
    )


def make_excel(df, archive, hourly, cats, output_dir, date_str, archive_available):
    path = output_dir / f"{date_str}_微博抖音热搜全天汇总.xlsx"
    summary = (
        df.groupby("平台")
        .agg(全天去重话题数=("标题", "count"), 有标签话题数=("标签", lambda x: (x != "无").sum()), 最早记录=("记录时间", "min"), 最晚记录=("记录时间", "max"))
        .reset_index()
    )
    summary["占比"] = summary["全天去重话题数"] / summary["全天去重话题数"].sum()
    hourly_out = hourly.reindex(columns=["微博", "抖音"], fill_value=0).reset_index()
    cats_out = cats.reindex(columns=["微博", "抖音"], fill_value=0).reset_index()
    tags = pd.crosstab(df["标签"], df["平台"]).reindex(columns=["微博", "抖音"], fill_value=0).reset_index()
    sources = build_sources_table(date_str, archive_available)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="全天去重榜单", index=False)
        summary.to_excel(writer, sheet_name="平台汇总", index=False)
        hourly_out.to_excel(writer, sheet_name="小时分布", index=False)
        cats_out.to_excel(writer, sheet_name="主题分析", index=False)
        tags.to_excel(writer, sheet_name="标签分析", index=False)
        archive.to_excel(writer, sheet_name="微博补充数据", index=False)
        sources.to_excel(writer, sheet_name="来源说明", index=False)
    tables = {
        "全天去重榜单": f"A1:{get_column_letter(len(df.columns))}{len(df)+1}",
        "平台汇总": f"A1:E{len(summary)+1}",
        "主题分析": f"A1:C{len(cats_out)+1}",
        "标签分析": f"A1:C{len(tags)+1}",
        "微博补充数据": f"A1:E{len(archive)+1}",
        "来源说明": f"A1:C{len(sources)+1}",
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


def build_word_notes(date_str, archive_count):
    archive_line = (
        f"微博补充源为小时级历史归档，本次匹配到 {archive_count} 条去重话题并补充热度/分类信息。"
        if archive_count
        else "微博补充源本次未获取到可用数据，因此报告中的微博热度和补充分类字段可能为空。"
    )
    return [
        f"主数据源为公开全网热搜监测页；页面声明每 2 分钟同步微博、百度、抖音。本报告仅抽取 {date_str} 的微博和抖音。",
        "全天去重指当天公开历史源中出现过至少一次的唯一标题，不代表平台官方完整日志。",
        "主数据源呈现的是新记录流，不提供所有话题的持续在榜时长和实时名次。",
        archive_line,
        "主题分类由关键词规则生成，仅用于结构观察，不构成平台官方分类。",
    ]


def make_word(df, archive, output_dir, date_str):
    path = output_dir / f"{date_str}_微博抖音热搜分析报告.docx"
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Cm(1.8)
    section.bottom_margin = Cm(1.8)
    section.left_margin = Cm(1.8)
    section.right_margin = Cm(1.8)
    set_doc_fonts(doc)

    title = doc.add_paragraph(style="Title")
    title.add_run("微博 × 抖音\n热搜观察日报")
    sub = doc.add_paragraph(f"{date_str}｜全天去重汇总｜公开历史数据源")
    sub.runs[0].font.color.rgb = RGBColor.from_string(MUTED)
    sub.runs[0].font.size = Pt(11)

    weibo_count = int((df["平台"] == "微博").sum())
    douyin_count = int((df["平台"] == "抖音").sum())
    add_kpi_table(doc, [(len(df), "双平台去重总数", INK), (weibo_count, "微博去重话题", WEIBO_COLOR), (douyin_count, "抖音去重话题", DOUYIN_COLOR)])

    doc.add_heading("执行摘要", level=1)
    peak = df.groupby(["小时", "平台"]).size().reset_index(name="数量").sort_values("数量", ascending=False).iloc[0]
    top_cat = df["主题分类"].value_counts().idxmax()
    doc.add_paragraph(
        f"公开历史监测数据共识别 {len(df)} 条双平台全天去重热搜，其中微博 {weibo_count} 条、抖音 {douyin_count} 条。"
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
    for platform in ["微博", "抖音"]:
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
    for note in build_word_notes(date_str, len(archive)):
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


def build_html(date_str, payload):
    stamp = date_str.replace("-", " / ")
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{date_str} 微博抖音热搜大屏</title>
<style>
@font-face{{font-family:dash;src:local("Microsoft YaHei")}}*{{box-sizing:border-box}}body{{margin:0;background:#f6f4ef;color:#18212b;font-family:dash,"Microsoft YaHei",sans-serif}}body:before{{content:"";position:fixed;inset:0;pointer-events:none;background-image:radial-gradient(#18212b10 1px,transparent 1px);background-size:18px 18px}}
.wrap{{max-width:1500px;margin:auto;padding:42px 34px 80px}}.hero{{display:grid;grid-template-columns:1.55fr .45fr;gap:24px;align-items:end;border-bottom:2px solid #18212b;padding-bottom:24px}}.eyebrow{{font-size:12px;letter-spacing:.22em;color:#67727e;font-weight:700}}.hero h1{{font-family:Georgia,"Microsoft YaHei",serif;font-size:clamp(42px,6.2vw,86px);line-height:1;margin:14px 0 8px;letter-spacing:-.07em;white-space:nowrap}}.hero p{{color:#67727e}}.stamp{{text-align:right;font:700 18px Georgia;border:1px solid #18212b;padding:18px;background:#fff9;transform:rotate(-2deg)}}
.kpis{{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:24px 0}}.kpi{{background:#fff;border:1px solid #dfe3e4;border-radius:18px;padding:20px;box-shadow:0 14px 35px #18212b0b}}.kpi b{{display:block;font:700 36px Georgia}}.kpi span{{color:#67727e;font-size:13px}}.red{{border-top:5px solid #e94b5f}}.cyan{{border-top:5px solid #00b8a9}}.ink{{border-top:5px solid #18212b}}
.grid{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));grid-template-areas:"trend trend words" "categories weibo douyin";gap:18px;align-items:stretch}}.grid>div,.grid>aside{{display:contents}}.trend-panel{{grid-area:trend}}.categories-panel{{grid-area:categories;display:flex;flex-direction:column}}.words-panel{{grid-area:words}}.weibo-panel{{grid-area:weibo}}.douyin-panel{{grid-area:douyin}}.panel{{background:#ffffffd9;border:1px solid #dfe3e4;border-radius:20px;padding:22px;box-shadow:0 18px 45px #18212b0b;margin:0}}.panel h2{{font:700 20px Georgia,"Microsoft YaHei";margin:0 0 6px}}.sub{{font-size:12px;color:#67727e;margin-bottom:18px}}.chart{{width:100%;height:310px}}.legend{{display:flex;gap:16px;font-size:12px;color:#67727e}}.dot{{width:9px;height:9px;border-radius:50%;display:inline-block;margin-right:5px}}#categories{{display:grid;grid-auto-rows:minmax(52px,1fr);flex:1}}.barrow{{display:grid;grid-template-columns:76px 1fr 38px;gap:10px;align-items:center;margin:0;padding:10px 0;border-bottom:1px solid #e9ebea;font-size:12px}}.barrow:last-child{{border-bottom:0}}.barrow b{{line-height:1.35}}.barrow span{{font:700 13px Georgia;text-align:right;color:#67727e}}.track{{height:18px;background:#eef0ef;border-radius:20px;overflow:hidden;box-shadow:inset 0 1px 2px #18212b12}}.fill{{height:100%;border-radius:20px;background:#18212b}}
.words{{display:flex;flex-wrap:wrap;gap:9px}}.word{{padding:7px 11px;border-radius:999px;background:#f1efe9;border:1px solid #dedbd3;font-size:calc(11px + var(--n)*.35px)}}.hotlist{{display:grid;gap:9px}}.hot{{display:grid;grid-template-columns:28px 1fr auto;gap:10px;padding:10px;border-bottom:1px solid #eee}}.hot b{{font-family:Georgia;color:#e94b5f}}.hot small{{color:#67727e}}.hot a{{color:#18212b;text-decoration:none;font-weight:600;text-underline-offset:3px}}.hot a:hover{{color:#e94b5f;text-decoration:underline}}.douyin-panel .hot a:hover{{color:#00a99c}}
.full{{margin-top:18px}}.tools{{display:flex;gap:10px;flex-wrap:wrap;margin:15px 0}}.tools input,.tools select{{border:1px solid #ccd2d4;background:#fff;border-radius:10px;padding:10px 12px;font:inherit}}.tools input{{flex:1;min-width:220px}}.full table{{border-collapse:collapse;width:100%;table-layout:fixed;font-size:14px}}.full th{{position:sticky;top:0;background:#18212b;color:#fff;text-align:left;padding:12px 8px}}.full td{{padding:12px 8px;border-bottom:1px solid #e9ebea;line-height:1.5;vertical-align:middle}}.full th:nth-child(1),.full td:nth-child(1){{width:72px}}.full th:nth-child(2),.full td:nth-child(2){{width:86px}}.full th:nth-child(3),.full td:nth-child(3){{width:108px}}.full th:nth-child(4),.full td:nth-child(4){{width:82px}}.full th:nth-child(5),.full td:nth-child(5){{width:auto}}.full td:nth-child(-n+4){{white-space:nowrap}}.full td a{{font-weight:600;text-underline-offset:3px}}tr:hover td{{background:#fff}}.pill{{padding:4px 8px;border-radius:20px;background:#eef0ef;font-size:13px}}.foot{{margin-top:25px;color:#67727e;font-size:11px;line-height:1.8}}.tabs button,.pager button{{border:1px solid #ccd2d4;background:#fff;padding:8px 13px;border-radius:99px;cursor:pointer}}.tabs button.active{{background:#18212b;color:#fff}}.pager{{display:flex;align-items:center;justify-content:flex-end;gap:10px;margin-top:14px;color:#67727e;font-size:13px}}.pager button:disabled{{opacity:.35;cursor:not-allowed}}
@media(max-width:1100px){{.grid{{grid-template-columns:repeat(2,minmax(0,1fr));grid-template-areas:"trend trend" "categories words" "weibo douyin"}}}}@media(max-width:700px){{.hero,.grid{{grid-template-columns:1fr}}.grid{{grid-template-areas:"trend" "words" "categories" "weibo" "douyin"}}.stamp{{text-align:left}}.kpis{{grid-template-columns:repeat(2,1fr)}}.wrap{{padding:24px 14px}}.tablewrap{{overflow:auto}}}}
</style></head><body><main class="wrap">
<header class="hero"><div><div class="eyebrow">SOCIAL PULSE / DAILY BRIEF</div><h1>热搜观察日报</h1><p>微博 × 抖音 · 全天去重 · 公开历史数据</p></div><div class="stamp">{stamp}<br><small>ASIA · SHANGHAI</small></div></header>
<section class="kpis" id="kpis"></section>
<section class="grid"><div>
<div class="panel trend-panel"><h2>新话题记录节奏</h2><div class="sub">按公开监测源首次记录小时统计</div><div class="legend"><span><i class="dot" style="background:#e94b5f"></i>微博</span><span><i class="dot" style="background:#00b8a9"></i>抖音</span></div><svg id="trend" class="chart"></svg></div>
<div class="panel categories-panel"><h2>主题结构</h2><div class="sub">基于关键词规则的观察分类</div><div id="categories"></div></div></div>
<aside><div class="panel words-panel"><h2>热词脉冲</h2><div class="sub">双平台标题高频分词</div><div class="words" id="words"></div></div>
<div class="panel weibo-panel"><h2>微博热度 TOP 10</h2><div class="sub">小时级历史归档中的最高热度</div><div class="hotlist" id="hotlist"></div></div>
<div class="panel douyin-panel"><h2>抖音最新记录 TOP 10</h2><div class="sub">按当天最后记录时间排序，公开源未提供热度值</div><div class="hotlist" id="douyinHotlist"></div></div></aside></section>
<section class="panel full"><h2>全天去重完整榜单</h2><div class="sub">每页展示 20 条，可搜索、筛选并查看原始跳转链接</div><div class="tools"><input id="q" placeholder="搜索标题…"><select id="platform"><option value="">全部平台</option><option>微博</option><option>抖音</option></select><select id="cat"><option value="">全部主题</option></select><div class="tabs"><button class="active" data-p="">全部</button><button data-p="微博">微博</button><button data-p="抖音">抖音</button></div></div><div class="tablewrap"><table><thead><tr><th>平台</th><th>记录时间</th><th>主题</th><th>标签</th><th>标题</th></tr></thead><tbody id="tbody"></tbody></table></div><div class="pager"><span id="pageInfo"></span><button id="prev">上一页</button><button id="next">下一页</button></div></section>
<div class="foot">数据说明：主数据源为公开“全网热搜”监测页，页面声明每 2 分钟同步微博、百度、抖音；本报告抽取 {date_str} 的微博与抖音新记录流并按标题去重。微博热度补充来自公开小时级历史归档。以上均非平台官方完整日志，可能受公开源抓取成功率和保留策略影响。</div>
</main><script>const DATA=__DATA__;
const R=DATA.records,fmt=n=>n.toLocaleString("zh-CN"),wc=R.filter(x=>x["平台"]==="微博").length,dc=R.length-wc;
document.querySelector("#kpis").innerHTML=[[R.length,"双平台去重总数","ink"],[wc,"微博去重话题","red"],[dc,"抖音去重话题","cyan"],[new Set(R.map(x=>x["主题分类"])).size,"观察主题类别","ink"]].map(x=>`<div class="kpi ${{x[2]}}"><b>${{fmt(x[0])}}</b><span>${{x[1]}}</span></div>`).join("");
const hours=[...Array(24).keys()], series=p=>hours.map(h=>R.filter(x=>x["平台"]===p&&x["小时"]===h).length), W=series("微博"),D=series("抖音"),mx=Math.max(1,...W,...D),svg=document.querySelector("#trend"),SW=900,SH=280,pad=35;
svg.setAttribute("viewBox",`0 0 ${{SW}} ${{SH}}`);const xy=(v,i)=>[pad+i*(SW-pad*2)/23,SH-pad-v*(SH-pad*2)/mx],path=(a,c)=>`<path d="${{a.map((v,i)=>`${{i?"L":"M"}}${{xy(v,i).join(",")}}`).join(" ")}}" fill="none" stroke="${{c}}" stroke-width="4" stroke-linecap="round"/>`;
svg.innerHTML=[0,.25,.5,.75,1].map(v=>`<line x1="${{pad}}" x2="${{SW-pad}}" y1="${{SH-pad-v*(SH-pad*2)}}" y2="${{SH-pad-v*(SH-pad*2)}}" stroke="#18212b18"/>`).join("")+path(W,"#e94b5f")+path(D,"#00b8a9")+hours.filter(h=>h%2===0).map(h=>`<text x="${{xy(0,h)[0]}}" y="${{SH-10}}" text-anchor="middle" fill="#67727e" font-size="11">${{h}}</text>`).join("");
const cats=[...new Set(R.map(x=>x["主题分类"]))].map(c=>[c,R.filter(x=>x["主题分类"]===c&&x["平台"]==="微博").length,R.filter(x=>x["主题分类"]===c&&x["平台"]==="抖音").length]).sort((a,b)=>b[1]+b[2]-a[1]-a[2]),cm=Math.max(1,...cats.map(x=>x[1]+x[2]));
document.querySelector("#categories").innerHTML=cats.map(x=>`<div class="barrow"><b>${{x[0]}}</b><div class="track"><div class="fill" style="width:${{(x[1]+x[2])*100/cm}}%;background:linear-gradient(90deg,#e94b5f ${{(x[1]+x[2])?x[1]*100/(x[1]+x[2]):0}}%,#00b8a9 0)"></div></div><span>${{x[1]+x[2]}}</span></div>`).join("");
const wm=Math.max(1,...DATA.keywords.map(x=>x[1]||1));document.querySelector("#words").innerHTML=DATA.keywords.map(x=>`<span class="word" style="--n:${{x[1]*10/wm}}">${{x[0]}} <b>${{x[1]}}</b></span>`).join("");
document.querySelector("#hotlist").innerHTML=DATA.topWeibo.map((x,i)=>`<div class="hot"><b>${{i+1}}</b><a href="${{x["链接"]}}" target="_blank" rel="noopener noreferrer">${{x["标题"]}}</a><small>${{fmt(x["最高热度"])}}</small></div>`).join("");
document.querySelector("#douyinHotlist").innerHTML=DATA.topDouyin.map((x,i)=>`<div class="hot"><b style="color:#00b8a9">${{i+1}}</b><a href="${{x["链接"]}}" target="_blank" rel="noopener noreferrer">${{x["标题"]}}</a><small>${{x["记录时间"].slice(11,16)}}</small></div>`).join("");
const catSel=document.querySelector("#cat");[...new Set(R.map(x=>x["主题分类"]))].sort().forEach(x=>catSel.insertAdjacentHTML("beforeend",`<option>${{x}}</option>`));let tab="",page=1;const pageSize={HTML_PAGE_LIMIT};
function render(){{const q=document.querySelector("#q").value.trim(),p=document.querySelector("#platform").value||tab,c=catSel.value;const f=R.filter(x=>(!q||x["标题"].includes(q))&&(!p||x["平台"]===p)&&(!c||x["主题分类"]===c)),pages=Math.max(1,Math.ceil(f.length/pageSize));page=Math.min(page,pages);const show=f.slice((page-1)*pageSize,page*pageSize);document.querySelector("#tbody").innerHTML=show.map(x=>`<tr><td><span class="pill">${{x["平台"]}}</span></td><td>${{x["记录时间"].slice(11,16)}}</td><td>${{x["主题分类"]}}</td><td>${{x["标签"]}}</td><td><a href="${{x["链接"]}}" target="_blank" style="color:#18212b">${{x["标题"]}}</a></td></tr>`).join("");document.querySelector("#pageInfo").textContent=`第 ${{page}} / ${{pages}} 页 · 共 ${{f.length}} 条`;document.querySelector("#prev").disabled=page<=1;document.querySelector("#next").disabled=page>=pages}}
document.querySelectorAll("input,select").forEach(x=>x.addEventListener("input",()=>{{page=1;render()}}));document.querySelectorAll(".tabs button").forEach(b=>b.onclick=()=>{{document.querySelectorAll(".tabs button").forEach(x=>x.classList.remove("active"));b.classList.add("active");tab=b.dataset.p;document.querySelector("#platform").value="";page=1;render()}});document.querySelector("#prev").onclick=()=>{{page--;render()}};document.querySelector("#next").onclick=()=>{{page++;render()}};render();</script></body></html>""".replace("__DATA__", payload)


def make_html(df, archive, output_dir, date_str):
    path = output_dir / f"{date_str}_微博抖音热搜可视化大屏.html"
    records = df.astype(object).where(pd.notna(df), "").to_dict("records")
    keywords = keyword_counts(df, 35)
    top_weibo = archive.sort_values("最高热度", ascending=False).head(10).fillna("").to_dict("records")
    top_douyin_df = df[df["平台"] == "抖音"].sort_values("记录时间", ascending=False).head(10)
    top_douyin = top_douyin_df.astype(object).where(pd.notna(top_douyin_df), "").to_dict("records")
    payload = json.dumps({"records": records, "keywords": keywords, "topWeibo": top_weibo, "topDouyin": top_douyin}, ensure_ascii=False)
    path.write_text(build_html(date_str, payload), encoding="utf-8")
    return path


def write_source_note(output_dir, date_str, archive_available):
    archive_line = ARCHIVE_REPO_URL_TEMPLATE.format(date=date_str) if archive_available else "当日微博补充源未获取成功"
    (output_dir / "数据来源与口径.txt").write_text(
        f"统计日期：{date_str}（北京时间）\n"
        f"主数据源：{MONITOR_URL}\n"
        f"微博补充源：{archive_line}\n"
        "口径：当天公开历史源出现过至少一次的唯一标题；非平台官方完整日志。\n",
        encoding="utf-8",
    )


def validate(df, files, date_str):
    assert not df.empty, "生成结果为空"
    assert set(df["平台"]) == {"微博", "抖音"}
    assert all(df["记录时间"].str.startswith(date_str))
    assert not df.duplicated(["平台", "标题"]).any()
    for path in files:
        assert path.exists() and path.stat().st_size > 1000, path
    workbook = load_workbook(files[0], read_only=True)
    workbook.close()
    Document(files[1])


def run_pipeline(root=ROOT, date_str=None, fetch_monitor=fetch_monitor_rows, fetch_archive=fetch_weibo_archive):
    date_str = date_str or get_run_date()
    runtime = build_runtime_paths(root, date_str)
    prepare_daily_dirs(runtime)
    work_output_dir = runtime["work_output_dir"]

    try:
        monitor_rows = fetch_monitor(date_str, runtime["raw_dir"])
        monitor = normalize_monitor_rows(monitor_rows, date_str)
        if monitor.empty:
            raise ValueError(f"{date_str} 无可用微博/抖音实时数据")

        archive = fetch_archive(date_str, runtime["raw_dir"])
        if archive is None or archive.empty:
            archive = empty_archive_frame()

        df = enrich(monitor, archive)
        hourly, cats = make_charts(df, work_output_dir)
        archive_available = not archive.empty
        excel = make_excel(df, archive, hourly, cats, work_output_dir, date_str, archive_available)
        word = make_word(df, archive, work_output_dir, date_str)
        html = make_html(df, archive, work_output_dir, date_str)
        write_source_note(work_output_dir, date_str, archive_available)
        validate(df, [excel, word, html], date_str)
        publish_daily_output(runtime)
    finally:
        if work_output_dir.exists():
            shutil.rmtree(work_output_dir)

    final_html = runtime["output_dir"] / html.name
    summary = {
        "date": date_str,
        "rows": len(df),
        "weibo": int((df["平台"] == "微博").sum()),
        "douyin": int((df["平台"] == "抖音").sum()),
        "archive_weibo": len(archive),
        "output_dir": str(runtime["output_dir"]),
        "raw_dir": str(runtime["raw_dir"]),
        "html": str(final_html),
    }
    return summary


def main():
    print(json.dumps(run_pipeline(date_str=parse_run_date_arg()), ensure_ascii=False))


if __name__ == "__main__":
    main()
