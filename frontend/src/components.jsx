import { heat, safeUrl, parseIntervalMinutes, fmt } from "./utils.js";
import { WORLD_OUTLINE, WORLD_DOTS, CITIES } from "./worldMap.js";

export function Panel({ title, en, className = "", extra, children }) {
  return (
    <section className={`panel ${className}`}>
      <div className="panel-head">
        <div className="panel-title">
          <span className="title-mark" />
          <h2>{title}</h2>
          {en ? <small>{en}</small> : null}
        </div>
        {extra}
      </div>
      <div className="panel-body">{children}</div>
    </section>
  );
}

const LABEL_POS = {
  "北京": { dx: -8, dy: -10, anchor: "end" },
  "首尔": { dx: 8, dy: -8, anchor: "start" },
  "东京": { dx: 8, dy: 4, anchor: "start" },
  "上海": { dx: 7, dy: 15, anchor: "start" },
  "香港": { dx: -7, dy: 15, anchor: "end" },
  "新加坡": { dx: 7, dy: 14, anchor: "start" },
  "悉尼": { dx: 8, dy: 11, anchor: "start" },
  "孟买": { dx: 8, dy: 3, anchor: "start" },
  "莫斯科": { dx: 8, dy: -6, anchor: "start" },
  "迪拜": { dx: 8, dy: 3, anchor: "start" },
  "开罗": { dx: 8, dy: 13, anchor: "start" },
  "伦敦": { dx: -8, dy: -8, anchor: "end" },
  "巴黎": { dx: 8, dy: 13, anchor: "start" },
  "纽约": { dx: 8, dy: -6, anchor: "start" },
  "洛杉矶": { dx: -8, dy: -6, anchor: "end" },
  "圣保罗": { dx: 8, dy: 11, anchor: "start" },
};

export function WorldMap({ stats }) {
  const hub = CITIES.find((c) => c.hub) || CITIES[0];
  const arcs = CITIES.filter((c) => !c.hub).map((c, i) => {
    const mx = (hub.x + c.x) / 2;
    const my = (hub.y + c.y) / 2 - Math.min(92, Math.abs(c.x - hub.x) * 0.28 + 18);
    return {
      ...c,
      d: `M${hub.x},${hub.y} Q${mx.toFixed(1)},${my.toFixed(1)} ${c.x},${c.y}`,
      delay: (i * 0.33).toFixed(2),
    };
  });
  return (
    <div className="worldmap-wrap">
      <svg className="worldmap" viewBox="0 0 1000 500" preserveAspectRatio="xMidYMid meet" role="img" aria-label="全球热点态势地图">
        <defs>
          <radialGradient id="mapGlow" cx="55%" cy="42%" r="65%">
            <stop offset="0%" stopColor="#0b4f86" stopOpacity="0.5" />
            <stop offset="60%" stopColor="#062244" stopOpacity="0.25" />
            <stop offset="100%" stopColor="#020817" stopOpacity="0" />
          </radialGradient>
          <linearGradient id="arcGrad" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#00e5ff" stopOpacity="0.95" />
            <stop offset="55%" stopColor="#5b8cff" stopOpacity="0.75" />
            <stop offset="100%" stopColor="#ff4d6d" stopOpacity="0.9" />
          </linearGradient>
        </defs>
        <rect width="1000" height="500" fill="url(#mapGlow)" />
        <path d={WORLD_OUTLINE} className="map-outline" />
        {WORLD_DOTS.map(([x, y], i) => (
          <circle key={`d-${i}`} cx={x} cy={y} r="1.5" className="map-dot" style={{ animationDelay: `${(i % 14) * 0.22}s` }} />
        ))}
        {arcs.map((a) => (
          <path key={a.en} d={a.d} className="map-arc" style={{ animationDelay: `${a.delay}s` }} />
        ))}
        <circle cx={hub.x} cy={hub.y} r="20" className="radar-ping" />
        <circle cx={hub.x} cy={hub.y} r="44" className="radar-ring" />
        {CITIES.map((c) => {
          const pos = LABEL_POS[c.name] || { dx: c.hub ? 10 : 8, dy: c.hub ? -11 : -7, anchor: "start" };
          return (
            <g key={c.en} className={`city-node ${c.hub ? "hub" : ""}`}>
              <circle cx={c.x} cy={c.y} r={c.hub ? 15 : 9} className="city-ring" />
              <circle cx={c.x} cy={c.y} r={c.hub ? 4.4 : 2.8} className="city-core" />
              <text x={c.x + pos.dx} y={c.y + pos.dy} textAnchor={pos.anchor} className="city-label">
                {c.name}
              </text>
            </g>
          );
        })}
      </svg>
      <div className="map-overlay tl">
        <span className="blink-dot" /> LIVE · 全球监测节点 {CITIES.length}
      </div>
      <div className="map-overlay tr">LAT 39.9°N / LON 116.4°E</div>
      <div className="map-overlay bl">
        实时话题 {fmt(stats.total)} · 微博 {fmt(stats.weibo)} / 抖音 {fmt(stats.douyin)}
      </div>
      <div className="map-overlay br">SYNC &lt; 60s</div>
    </div>
  );
}

export function RankList({ items }) {
  if (!items || !items.length) return <div className="empty">暂无实时数据</div>;
  const max = Math.max(1, ...items.map((x) => x.heat || 0));
  return items.map((it, i) => (
    <div className="rank-item" key={`${it.platform}-${it.title}-${i}`}>
      <span className={`rank-no ${i < 3 ? "top" : ""}`}>{String(i + 1).padStart(2, "0")}</span>
      <div className="rank-main">
        <a href={safeUrl(it.link)} target="_blank" rel="noopener noreferrer" title={`${it.category} · ${it.title}`}>
          {it.title}
        </a>
        <div className="rank-bar">
          <i style={{ width: `${Math.max(6, ((it.heat || 0) * 100) / max)}%` }} />
        </div>
      </div>
      <div className="rank-heat">
        <b>{heat(it.heat)}</b>
        <small>HEAT</small>
      </div>
    </div>
  ));
}

export function LineChart({ items }) {
  const list = items || [];
  const top = (platform) =>
    list
      .filter((i) => i.platform === platform)
      .sort((a, b) => b.heat - a.heat)
      .slice(0, 10);
  const weibo = top("微博");
  const douyin = top("抖音");
  if (!weibo.length && !douyin.length) return <div className="empty">暂无数据</div>;
  const W = 420;
  const H = 176;
  const PL = 38;
  const PR = 12;
  const PT = 14;
  const PB = 24;
  const max = Math.max(1, ...weibo.map((x) => x.heat), ...douyin.map((x) => x.heat));
  const px = (i) => PL + (i * (W - PL - PR)) / 9;
  const py = (v) => PT + (1 - v / max) * (H - PT - PB);
  const line = (arr) => arr.map((it, i) => `${i ? "L" : "M"}${px(i).toFixed(1)},${py(it.heat).toFixed(1)}`).join(" ");
  const area = (arr) =>
    arr.length
      ? `${line(arr)} L${px(arr.length - 1).toFixed(1)},${H - PB} L${px(0).toFixed(1)},${H - PB} Z`
      : "";
  const grid = [0, 0.25, 0.5, 0.75, 1];
  return (
    <div className="line-chart">
      <div className="chart-legend">
        <span>
          <i className="legend-dot red" />
          微博
        </span>
        <span>
          <i className="legend-dot teal" />
          抖音
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none">
        <defs>
          <linearGradient id="areaRed" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#ff4d6d" stopOpacity="0.34" />
            <stop offset="100%" stopColor="#ff4d6d" stopOpacity="0" />
          </linearGradient>
          <linearGradient id="areaTeal" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#00e5ff" stopOpacity="0.32" />
            <stop offset="100%" stopColor="#00e5ff" stopOpacity="0" />
          </linearGradient>
        </defs>
        {grid.map((g) => {
          const y = py(max * g);
          return (
            <g key={g}>
              <line x1={PL} x2={W - PR} y1={y} y2={y} className="grid-line" />
              <text x={PL - 6} y={y + 3} textAnchor="end" className="axis-text">
                {heat(max * g)}
              </text>
            </g>
          );
        })}
        {[0, 2, 4, 6, 8, 9].map((i) => (
          <text key={i} x={px(i)} y={H - 7} textAnchor="middle" className="axis-text">
            #{i + 1}
          </text>
        ))}
        {weibo.length ? (
          <>
            <path d={area(weibo)} fill="url(#areaRed)" />
            <path d={line(weibo)} className="line-path red" />
            {weibo.map((it, i) => (
              <circle key={i} cx={px(i)} cy={py(it.heat)} r="2.6" className="line-point red" />
            ))}
          </>
        ) : null}
        {douyin.length ? (
          <>
            <path d={area(douyin)} fill="url(#areaTeal)" />
            <path d={line(douyin)} className="line-path teal" />
            {douyin.map((it, i) => (
              <circle key={i} cx={px(i)} cy={py(it.heat)} r="2.6" className="line-point teal" />
            ))}
          </>
        ) : null}
      </svg>
    </div>
  );
}

export function DonutChart({ stats }) {
  const weibo = stats.weibo || 0;
  const douyin = stats.douyin || 0;
  const total = weibo + douyin;
  const r = 52;
  const c = 2 * Math.PI * r;
  const weiboLen = total ? (weibo / total) * c : 0;
  const douyinLen = total ? (douyin / total) * c : 0;
  const pct = (v) => (total ? ((v * 100) / total).toFixed(1) : "0.0");
  return (
    <div className="donut-wrap">
      <div className="donut-box">
        <svg viewBox="0 0 160 160">
          <circle cx="80" cy="80" r={r} className="donut-track" />
          {total ? (
            <>
              <circle
                cx="80"
                cy="80"
                r={r}
                className="donut-seg weibo"
                strokeDasharray={`${weiboLen} ${c - weiboLen}`}
                strokeDashoffset="0"
              />
              <circle
                cx="80"
                cy="80"
                r={r}
                className="donut-seg douyin"
                strokeDasharray={`${douyinLen} ${c - douyinLen}`}
                strokeDashoffset={-weiboLen}
              />
            </>
          ) : null}
        </svg>
        <div className="donut-center">
          <b>{fmt(total)}</b>
          <small>实时话题</small>
        </div>
      </div>
      <div className="donut-legend">
        <div className="donut-row">
          <span>
            <i className="legend-dot red" />
            微博
          </span>
          <b>{fmt(weibo)}</b>
          <em>{pct(weibo)}%</em>
        </div>
        <div className="donut-row">
          <span>
            <i className="legend-dot teal" />
            抖音
          </span>
          <b>{fmt(douyin)}</b>
          <em>{pct(douyin)}%</em>
        </div>
        <div className="donut-row muted">
          <span>主题类别</span>
          <b>{fmt((stats.categories || []).length)}</b>
          <em>类</em>
        </div>
      </div>
    </div>
  );
}

export function CategoryBars({ categories }) {
  const cats = categories || [];
  if (!cats.length) return <div className="empty">暂无数据</div>;
  const max = Math.max(1, ...cats.map((c) => c.weibo + c.douyin));
  return (
    <div className="cat-bars">
      {cats.map((c) => {
        const total = c.weibo + c.douyin;
        const wp = total ? (c.weibo * 100) / total : 0;
        return (
          <div className="cat-row" key={c.name}>
            <span className="cat-name">{c.name}</span>
            <div className="cat-track">
              <div
                className="cat-fill"
                style={{
                  width: `${Math.max(4, (total * 100) / max)}%`,
                  background: `linear-gradient(90deg,#ff4d6d 0 ${wp}%,#00e5ff ${wp}% 100%)`,
                }}
              />
            </div>
            <b className="cat-val">{total}</b>
          </div>
        );
      })}
    </div>
  );
}

export function WordCloud({ keywords }) {
  const list = keywords || [];
  if (!list.length) return <div className="empty">暂无数据</div>;
  const max = Math.max(1, ...list.map((x) => x[1] || 1));
  return list.map(([word, count], i) => (
    <span
      className={`word ${i % 5 === 0 ? "hot" : ""}`}
      key={word}
      style={{ fontSize: `${11 + (count * 13) / max}px`, opacity: 0.68 + (count * 0.32) / max }}
    >
      {word}
      <b>{count}</b>
    </span>
  ));
}

export function RealtimeTable({ items }) {
  if (!items || !items.length) {
    return (
      <tr>
        <td colSpan="6" className="empty">
          暂无匹配数据
        </td>
      </tr>
    );
  }
  return items.slice(0, 300).map((it, i) => (
    <tr key={`${it.platform}-${it.title}-${i}`}>
      <td>
        <span className={`pill ${it.platform === "微博" ? "red" : "teal"}`}>{it.platform}</span>
      </td>
      <td className="rank-cell">{it.rank ? String(it.rank).padStart(2, "0") : "—"}</td>
      <td>{it.category}</td>
      <td>{it.label}</td>
      <td>
        <a href={safeUrl(it.link)} target="_blank" rel="noopener noreferrer">
          {it.title}
        </a>
      </td>
      <td className="num">{heat(it.heat)}</td>
    </tr>
  ));
}

export function SchedulePanel({
  schedule,
  runner,
  scheduleEvery,
  setScheduleEvery,
  scheduleMsg,
  onInstall,
  onUninstall,
  onRun,
}) {
  const sc = schedule || {};
  const installed = !!sc.installed;
  const interval = parseIntervalMinutes(sc);
  const running = !!(runner && runner.running);
  let runText = "";
  let runClass = "run-status";
  if (running) {
    runText = `运行中，开始于 ${runner.last_run_at || "—"}`;
    runClass += " running";
  } else if (runner && runner.last_error) {
    runText = `上次失败：${runner.last_error}`;
    runClass += " error";
  } else if (runner && runner.last_success_at) {
    runText = `上次成功：${runner.last_success_at}`;
    runClass += " ok";
  }
  return (
    <Panel title="每日自动归档" en="AUTO ARCHIVE" className="schedule-panel">
      <div className="schedule-box">
        <div className="sched-item">
          <small>定时状态</small>
          <b className={`sched-state ${installed ? "on" : "off"}`}>
            {installed ? "已启用" : sc.supported === false ? "不支持" : "未启用"}
          </b>
        </div>
        <div className="sched-item">
          <small>执行周期</small>
          <b>{installed ? (interval ? `每 ${interval} 分钟` : sc.schedule || "—") : "—"}</b>
        </div>
        <div className="sched-item">
          <small>下次运行</small>
          <b>{installed ? sc.next_run || "—" : sc.message || "未安装"}</b>
        </div>
        <div className="sched-item">
          <small>上次运行</small>
          <b>{installed ? sc.last_run || "—" : "—"}</b>
        </div>
        <div className="sched-item">
          <small>上次结果</small>
          <b>{installed ? sc.last_result || "—" : "—"}</b>
        </div>
        <div className="sched-item">
          <small>计划任务</small>
          <b>{sc.task_name || "—"}</b>
        </div>
      </div>
      <div className="schedule-form">
        <label className="inline-label">
          每
          <input
            type="number"
            min="1"
            max="1440"
            step="5"
            value={scheduleEvery}
            onChange={(e) => setScheduleEvery(e.target.value)}
          />
          分钟自动更新
        </label>
        <button className="hud-btn cyan" onClick={onInstall}>
          保存定时
        </button>
        <button className="hud-btn" onClick={onUninstall}>
          取消定时
        </button>
        <button className="hud-btn primary" disabled={running} onClick={onRun}>
          {running ? "正在生成…" : "立即生成今日报告"}
        </button>
        <span className={runClass}>{runText}</span>
      </div>
      {scheduleMsg ? <div className="schedule-msg">{scheduleMsg}</div> : null}
    </Panel>
  );
}

export function HistoryPanel({ history }) {
  const items = (history || []).slice(0, 16);
  if (!items.length) return <div className="empty">暂无历史报告</div>;
  return items.map((entry) => {
    const summary = entry.summary || {};
    const fileBtns = (entry.files || [])
      .filter((f) => ["html", "xlsx", "docx"].includes(f.ext))
      .map((f) => {
        const label = f.ext === "html" ? "大屏" : f.ext === "xlsx" ? "Excel" : "Word";
        return (
          <a key={f.name} className={`file-btn ${f.ext}`} href={f.url} target="_blank" rel="noopener noreferrer">
            {label}
          </a>
        );
      });
    const meta =
      summary.rows != null
        ? `去重 ${summary.rows} 条 · 微博 ${summary.weibo ?? "—"} / 抖音 ${summary.douyin ?? "—"}`
        : "历史交付物";
    return (
      <div className="history-item" key={entry.date}>
        <div>
          <b>{entry.date}</b>
          <small>{meta}</small>
        </div>
        <div className="file-btns">{fileBtns}</div>
      </div>
    );
  });
}

export function LogsPanel({ logs }) {
  const lines = [...((logs && logs.live) || []), ...(((logs && logs.scheduler) || []).slice(-60))];
  return <pre className="logs">{lines.length ? lines.join("\n") : "暂无日志"}</pre>;
}
