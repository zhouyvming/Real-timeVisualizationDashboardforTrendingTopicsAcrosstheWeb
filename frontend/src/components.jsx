import { useEffect, useState } from "react";
import { heat, safeUrl, fmt, platformColor } from "./utils.js";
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
        实时话题 {fmt(stats.total)} · {stats.platforms && stats.platforms.length ? stats.platforms.map((p) => `${p.name} ${fmt(p.count)}`).join(" / ") : `微博 ${fmt(stats.weibo)} / 抖音 ${fmt(stats.douyin)}`}
      </div>
      <div className="map-overlay br">SYNC &lt; 60s</div>
    </div>
  );
}

export function PlatformRankPanel({ platforms, tops }) {
  const names = (platforms && platforms.length ? platforms.map((p) => (typeof p === "string" ? p : p.name)) : Object.keys(tops || {}));
  const [active, setActive] = useState(names.includes("微博") ? "微博" : names[0] || "");
  useEffect(() => {
    if (!names.includes(active)) setActive(names.includes("微博") ? "微博" : names[0] || "");
  }, [names.join("|")]);
  return (
    <>
      <div className="platform-tabs">
        {names.map((name) => (
          <button
            key={name}
            className={name === active ? "active" : ""}
            style={name === active ? { borderColor: platformColor(name).hex, color: platformColor(name).hex } : undefined}
            onClick={() => setActive(name)}
          >
            {name}
          </button>
        ))}
      </div>
      <div className="rank-list">
        <RankList items={((tops && tops[active]) || []).slice(0, 10)} />
      </div>
    </>
  );
}

export function CrossPlatformTop({ platforms, tops }) {
  const names = platforms && platforms.length
    ? platforms.map((p) => (typeof p === "string" ? p : p.name))
    : Object.keys(tops || {});
  const items = [];
  names.forEach((name) => {
    ((tops && tops[name]) || []).slice(0, 2).forEach((it) => {
      items.push({ ...it, platform: it.platform || name });
    });
  });
  if (!items.length) return <div className="empty">暂无实时数据</div>;
  return items.map((it, i) => {
    const color = platformColor(it.platform);
    return (
      <div className="rank-item" key={`${it.platform}-${it.title}-${i}`}>
        <span className={`rank-no ${i < 3 ? "top" : ""}`}>{String(i + 1).padStart(2, "0")}</span>
        <div className="rank-main">
          <a href={safeUrl(it.link)} target="_blank" rel="noopener noreferrer" title={it.title}>
            {it.title}
          </a>
          <div className="rank-meta">
            <span className={`pill ${color.cls}`}>{it.platform}</span>
          </div>
        </div>
        <div className="rank-heat">
          <b style={{ color: color.hex }}>{heat(it.heat)}</b>
          <small>HEAT</small>
        </div>
      </div>
    );
  });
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
          <i style={{ width: `${Math.max(6, ((it.heat || 0) * 100) / max)}%`, background: `linear-gradient(90deg, ${platformColor(it.platform).hex}, #ffd27a)` }} />
        </div>
      </div>
      <div className="rank-heat">
        <b style={{ color: platformColor(it.platform).hex }}>{heat(it.heat)}</b>
        <small>HEAT</small>
      </div>
    </div>
  ));
}

export function LineChart({ items, platforms }) {
  const list = items || [];
  const names = platforms && platforms.length
    ? platforms.map((p) => (typeof p === "string" ? p : p.name))
    : Array.from(new Set(list.map((i) => i.platform)));
  const series = names
    .map((name) => ({
      name,
      color: platformColor(name).hex,
      data: list.filter((i) => i.platform === name).sort((a, b) => b.heat - a.heat).slice(0, 10),
    }))
    .filter((s) => s.data.length);
  if (!series.length) return <div className="empty">暂无数据</div>;
  const W = 420;
  const H = 176;
  const PL = 38;
  const PR = 12;
  const PT = 14;
  const PB = 24;
  const max = Math.max(1, ...series.flatMap((s) => s.data.map((x) => x.heat)));
  const px = (i) => PL + (i * (W - PL - PR)) / 9;
  const py = (v) => PT + (1 - v / max) * (H - PT - PB);
  const line = (arr) => arr.map((it, i) => `${i ? "L" : "M"}${px(i).toFixed(1)},${py(it.heat).toFixed(1)}`).join(" ");
  const area = (arr) => `${line(arr)} L${px(arr.length - 1).toFixed(1)},${H - PB} L${px(0).toFixed(1)},${H - PB} Z`;
  const grid = [0, 0.25, 0.5, 0.75, 1];
  return (
    <div className="line-chart">
      <div className="chart-legend">
        {series.map((s) => (
          <span key={s.name}>
            <i className="legend-dot" style={{ background: s.color, boxShadow: `0 0 8px ${s.color}` }} />
            {s.name}
          </span>
        ))}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none">
        <defs>
          {series.map((s, idx) => (
            <linearGradient key={s.name} id={`lineArea${idx}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={s.color} stopOpacity="0.3" />
              <stop offset="100%" stopColor={s.color} stopOpacity="0" />
            </linearGradient>
          ))}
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
        {series.map((s, idx) => (
          <g key={s.name}>
            <path d={area(s.data)} fill={`url(#lineArea${idx})`} />
            <path
              d={line(s.data)}
              fill="none"
              stroke={s.color}
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              style={{ filter: `drop-shadow(0 0 4px ${s.color})` }}
            />
            {s.data.map((it, i) => (
              <circle key={i} cx={px(i)} cy={py(it.heat)} r="2.4" fill={s.color} style={{ filter: `drop-shadow(0 0 4px ${s.color})` }} />
            ))}
          </g>
        ))}
      </svg>
    </div>
  );
}

export function DonutChart({ stats }) {
  let entries = (stats.platforms || []).map((p) => ({ name: p.name, count: p.count || 0 }));
  if (!entries.length) {
    entries = [
      { name: "微博", count: stats.weibo || 0 },
      { name: "抖音", count: stats.douyin || 0 },
    ].filter((e) => e.count);
  }
  const total = entries.reduce((sum, e) => sum + e.count, 0);
  const r = 52;
  const c = 2 * Math.PI * r;
  let acc = 0;
  const segs = entries.map((e) => {
    const len = total ? (e.count / total) * c : 0;
    const seg = { ...e, len, offset: -acc, color: platformColor(e.name).hex };
    acc += len;
    return seg;
  });
  return (
    <div className="donut-wrap">
      <div className="donut-box">
        <svg viewBox="0 0 160 160">
          <circle cx="80" cy="80" r={r} className="donut-track" />
          {segs.map((s) => (
            <circle
              key={s.name}
              cx="80"
              cy="80"
              r={r}
              fill="none"
              stroke={s.color}
              strokeWidth="14"
              strokeDasharray={`${s.len} ${c - s.len}`}
              strokeDashoffset={s.offset}
              style={{ filter: `drop-shadow(0 0 5px ${s.color})` }}
            />
          ))}
        </svg>
        <div className="donut-center">
          <b>{fmt(total)}</b>
          <small>实时话题</small>
        </div>
      </div>
      <div className="donut-legend">
        {segs.map((s) => (
          <div className="donut-row" key={s.name}>
            <span>
              <i className="legend-dot" style={{ background: s.color, boxShadow: `0 0 8px ${s.color}` }} />
              {s.name}
            </span>
            <b>{fmt(s.count)}</b>
            <em>{total ? ((s.count * 100) / total).toFixed(1) : "0.0"}%</em>
          </div>
        ))}
        <div className="donut-row muted">
          <span>主题类别</span>
          <b>{fmt((stats.categories || []).length)}</b>
          <em>类</em>
        </div>
      </div>
    </div>
  );
}

export function CategoryBars({ categories, platforms }) {
  const cats = categories || [];
  if (!cats.length) return <div className="empty">暂无数据</div>;
  const names = platforms && platforms.length
    ? platforms.map((p) => (typeof p === "string" ? p : p.name))
    : Array.from(new Set(cats.flatMap((c) => Object.keys(c.counts || {}))));
  const totals = cats.map((c) => (c.total != null ? c.total : names.reduce((s, n) => s + ((c.counts && c.counts[n]) || 0), 0)));
  const max = Math.max(1, ...totals);
  return (
    <div className="cat-bars">
      {cats.map((c, idx) => {
        const total = totals[idx];
        const counts = c.counts || {};
        return (
          <div className="cat-row" key={c.name}>
            <span className="cat-name">{c.name}</span>
            <div className="cat-track">
              <div className="cat-fill" style={{ width: `${Math.max(4, (total * 100) / max)}%` }}>
                {names.map((name) => {
                  const value = counts[name] || 0;
                  if (!value) return null;
                  return <i key={name} title={`${name} ${value}`} style={{ width: `${(value * 100) / total}%`, background: platformColor(name).hex }} />;
                })}
              </div>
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
        <span className={`pill ${platformColor(it.platform).cls}`}>{it.platform}</span>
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
  autoArchive,
  runner,
  scheduleEvery,
  setScheduleEvery,
  scheduleMsg,
  onInstall,
  onToggle,
  onRun,
}) {
  const aa = autoArchive || {};
  const enabled = !!aa.enabled;
  const interval = aa.interval_minutes || 0;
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
    <Panel title="运行期自动更新" en="IN-PROCESS AUTO UPDATE" className="schedule-panel">
      <div className="schedule-box">
        <div className="sched-item">
          <small>自动更新</small>
          <b className={`sched-state ${enabled ? "on" : "off"}`}>{enabled ? "运行期已启用" : "已暂停"}</b>
        </div>
        <div className="sched-item">
          <small>执行周期</small>
          <b>{enabled && interval ? `每 ${interval} 分钟` : "—"}</b>
        </div>
        <div className="sched-item">
          <small>下次运行</small>
          <b>{enabled ? aa.next_run_at || "计算中…" : "—"}</b>
        </div>
        <div className="sched-item">
          <small>上次触发</small>
          <b>{aa.last_trigger_at || "—"}</b>
        </div>
        <div className="sched-item">
          <small>上次生成</small>
          <b>{(runner && runner.last_success_at) || "—"}</b>
        </div>
        <div className="sched-item">
          <small>生效范围</small>
          <b>仅项目运行期间</b>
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
          保存间隔
        </button>
        <button className="hud-btn" onClick={onToggle}>
          {enabled ? "暂停自动更新" : "恢复自动更新"}
        </button>
        <button className="hud-btn primary" disabled={running} onClick={onRun}>
          {running ? "正在生成…" : "立即生成今日报告"}
        </button>
        <span className={runClass}>{runText}</span>
      </div>
      <div className="schedule-msg">
        {scheduleMsg || "仅在本项目运行期间自动抓取；停止 npm run dev / 后端服务后不会在系统后台继续更新。"}
      </div>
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
    const platformCounts = summary.platforms || {};
    const platformText = Object.keys(platformCounts).length
      ? Object.entries(platformCounts).map(([name, count]) => `${name} ${count}`).join(" / ")
      : `微博 ${summary.weibo ?? "—"} / 抖音 ${summary.douyin ?? "—"}`;
    const meta = summary.rows != null ? `去重 ${summary.rows} 条 · ${platformText}` : "历史交付物";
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
  const fileLines = (logs && logs.file) || [];
  const lines = fileLines.length ? fileLines.slice(-80) : (logs && logs.live) || [];
  return <pre className="logs">{lines.length ? lines.join("\n") : "暂无日志"}</pre>;
}
