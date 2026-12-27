import { useEffect, useMemo, useRef, useState } from "react";
import { apiGet, apiPost } from "./api.js";
import { fmt, platformColor } from "./utils.js";
import {
  Panel,
  WorldMap,
  PlatformRankPanel,
  CrossPlatformTop,
  LineChart,
  DonutChart,
  CategoryBars,
  WordCloud,
  RealtimeTable,
  SchedulePanel,
  HistoryPanel,
  LogsPanel,
} from "./components.jsx";

export default function App() {
  const [realtime, setRealtime] = useState(null);
  const [status, setStatus] = useState(null);
  const [history, setHistory] = useState([]);
  const [logs, setLogs] = useState({ live: [], file: [] });
  const [search, setSearch] = useState("");
  const [platform, setPlatform] = useState("");
  const [scheduleEvery, setScheduleEvery] = useState(10);
  const [scheduleMsg, setScheduleMsg] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [connectionError, setConnectionError] = useState("");
  const [clock, setClock] = useState(() => new Date());
  const runnerTimer = useRef(null);
  const scheduleEdited = useRef(false);

  async function fetchRealtime() {
    try {
      const data = await apiGet("/api/realtime");
      setRealtime(data);
      setConnectionError("");
    } catch (e) {
      setConnectionError(e.message);
    }
  }

  async function fetchStatus() {
    try {
      setStatus(await apiGet("/api/status"));
    } catch (e) {
      /* keep previous status */
    }
  }

  async function fetchHistory() {
    try {
      const data = await apiGet("/api/history");
      setHistory(data.items || []);
    } catch (e) {
      /* ignore */
    }
  }

  async function fetchLogs() {
    try {
      setLogs(await apiGet("/api/logs"));
    } catch (e) {
      /* ignore */
    }
  }

  useEffect(() => {
    fetchRealtime();
    fetchStatus();
    fetchHistory();
    fetchLogs();
    const t1 = setInterval(fetchRealtime, 8000);
    const t2 = setInterval(() => {
      fetchStatus();
      fetchLogs();
    }, 15000);
    const t3 = setInterval(() => setClock(new Date()), 1000);
    return () => {
      clearInterval(t1);
      clearInterval(t2);
      clearInterval(t3);
      if (runnerTimer.current) {
        clearInterval(runnerTimer.current);
        runnerTimer.current = null;
      }
    };
  }, []);

  useEffect(() => {
    const aa = status && status.auto_archive;
    if (aa && aa.interval_minutes && !scheduleEdited.current) {
      setScheduleEvery(aa.interval_minutes);
    }
  }, [status]);

  function startRunnerPolling() {
    if (runnerTimer.current) return;
    runnerTimer.current = setInterval(async () => {
      let latest = null;
      try {
        latest = await apiGet("/api/status");
        setStatus(latest);
      } catch (e) {
        /* ignore */
      }
      fetchLogs();
      if (latest && latest.runner && !latest.runner.running) {
        clearInterval(runnerTimer.current);
        runnerTimer.current = null;
        fetchHistory();
        fetchLogs();
      }
    }, 2000);
  }

  useEffect(() => {
    if (status && status.runner && status.runner.running) startRunnerPolling();
  }, [status]);

  const items = (realtime && realtime.items) || [];
  const stats = (realtime && realtime.stats) || {};
  const platformStats =
    stats.platforms && stats.platforms.length
      ? stats.platforms
      : [
          { name: "微博", count: stats.weibo || 0, share: 0 },
          { name: "抖音", count: stats.douyin || 0, share: 0 },
        ].filter((p) => p.count);
  const platformNames = platformStats.map((p) => p.name);
  const tops = (realtime && realtime.tops) || {};
  const filteredItems = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items
      .filter(
        (it) =>
          (!platform || it.platform === platform) &&
          (!q ||
            String(it.title || "")
              .toLowerCase()
              .includes(q) ||
            String(it.category || "")
              .toLowerCase()
              .includes(q)),
      )
      .sort((a, b) => b.heat - a.heat);
  }, [items, search, platform]);

  const latest = status && status.latest;
  const htmlFile = latest && latest.files ? latest.files.find((f) => f.ext === "html") : null;
  const archivedRows = latest && latest.summary && latest.summary.rows != null ? latest.summary.rows : null;
  const badgeState = connectionError
    ? "off"
    : realtime && realtime.error
      ? items.length
        ? "warn"
        : "off"
      : realtime && realtime.updated_at
        ? "on"
        : "off";
  const badgeText = connectionError
    ? "服务连接失败"
    : realtime && realtime.error
      ? items.length
        ? "部分数据源异常"
        : "数据源异常"
      : realtime && realtime.updated_at
        ? "实时连接"
        : "连接中";
  const autoArchive = status && status.auto_archive;
  const archiveInterval = (autoArchive && autoArchive.interval_minutes) || 10;
  const archiveHint =
    autoArchive && autoArchive.enabled ? `运行期每 ${archiveInterval} 分钟自动更新` : "运行期自动更新已暂停";
  const alertText = connectionError
    ? `无法连接后端服务：${connectionError}`
    : realtime && realtime.error
      ? `提示：${realtime.error}`
      : "";
  const clockText = clock.toLocaleTimeString("zh-CN", { hour12: false });
  const dateText = clock.toLocaleDateString("zh-CN", { year: "numeric", month: "2-digit", day: "2-digit", weekday: "short" });

  async function handleRefresh() {
    setRefreshing(true);
    try {
      const data = await apiPost("/api/realtime/refresh");
      if (data.snapshot) setRealtime(data.snapshot);
      setConnectionError("");
    } catch (e) {
      setConnectionError(e.message);
    }
    setRefreshing(false);
  }

  async function handleRun() {
    try {
      await apiPost("/api/run");
      await fetchStatus();
      startRunnerPolling();
    } catch (e) {
      setScheduleMsg(e.message);
    }
  }

  async function handleSchedule(action) {
    setScheduleMsg("处理中…");
    try {
      if (action === "install") {
        const every = Number(scheduleEvery);
        if (!every || every < 1 || every > 1440) {
          setScheduleMsg("请输入 1 到 1440 之间的分钟数");
          return;
        }
        await apiPost("/api/auto-archive", { enabled: true, minutes: every });
        setScheduleMsg(`已设置：项目运行期间每 ${every} 分钟自动更新`);
      } else if (action === "toggle") {
        const next = !(autoArchive && autoArchive.enabled);
        await apiPost("/api/auto-archive", { enabled: next });
        setScheduleMsg(next ? "已恢复运行期自动更新" : "已暂停运行期自动更新");
      }
      await fetchStatus();
    } catch (e) {
      setScheduleMsg(e.message);
    }
  }

  return (
    <div className="app-shell">
      <div className="bg-fx" aria-hidden="true" />
      <header className="hud-header">
        <div className="hud-brand">
          <div className="brand-mark">
            <span />
          </div>
          <div>
            <h1>
              全网热点 <em>实时态势感知</em>
            </h1>
          </div>
        </div>
        <div className="hud-meta">
          <div className="hud-chip">
            <span className={`live-dot ${badgeState}`} />
            {badgeText}
          </div>
          <div className="hud-chip clock" title="当前设备时间">
            <span className="chip-label">当前时间</span>
            <b>{clockText}</b>
            <small>{dateText}</small>
          </div>
          <div className="hud-chip" title="最近一次实时数据采集时间">
            <span className="chip-label">数据更新</span>
            {realtime && realtime.updated_at ? realtime.updated_at.slice(11) : "--:--:--"}
          </div>
          <button className="hud-btn" onClick={handleRefresh} disabled={refreshing}>
            {refreshing ? "刷新中…" : "立即刷新"}
          </button>
          <a
            className={`hud-btn primary ${htmlFile ? "" : "disabled"}`}
            href={htmlFile ? htmlFile.url : "#"}
            target="_blank"
            rel="noopener noreferrer"
          >
            今日报告
          </a>
        </div>
      </header>
      {alertText ? <div className="hud-alert">{alertText}</div> : null}

      <section className="stage">
        <div className="col side">
          <Panel title="平台实时概览" en="PLATFORM OVERVIEW" className="kpi-panel">
            <div className="kpi-grid">
              <div className="metric cyan">
                <span>实时话题</span>
                <b>{fmt(stats.total)}</b>
                <small>多平台去重</small>
              </div>
              {platformStats.map((p) => (
                <div className={`metric ${platformColor(p.name).cls}`} key={p.name}>
                  <span>{p.name}</span>
                  <b>{fmt(p.count)}</b>
                  <small>占比 {((p.share || 0) * 100).toFixed(1)}%</small>
                </div>
              ))}
              <div className="metric amber">
                <span>已归档</span>
                <b>{archivedRows != null ? fmt(archivedRows) : "—"}</b>
                <small>{latest ? latest.date : "暂无报告"}</small>
              </div>
            </div>
          </Panel>
          <Panel title="平台实时榜" en="PLATFORM TOP 10" className="rank-panel grow">
            <PlatformRankPanel platforms={platformStats} tops={tops} />
          </Panel>
          <Panel title="热度衰减曲线" en="HEAT DECAY CURVE" className="chart-panel">
            <LineChart items={items} platforms={platformStats} />
          </Panel>
        </div>

        <div className="col center">
          <Panel
            title="全球热点态势"
            en="GLOBAL HOTSPOT RADAR"
            className="map-panel"
            extra={<span className="panel-tag cyan">GLOBAL · LIVE</span>}
          >
            <WorldMap stats={stats} />
          </Panel>
          <Panel title="主题热度分布" en="CATEGORY MATRIX" className="chart-panel">
            <CategoryBars categories={stats.categories} platforms={platformStats} />
          </Panel>
        </div>

        <div className="col side">
          <Panel title="平台声量占比" en="PLATFORM SHARE" className="chart-panel">
            <DonutChart stats={stats} />
          </Panel>
          <Panel
            title="全平台精选 TOP 10"
            en="CROSS-PLATFORM PICKS"
            className="rank-panel grow"
            extra={<span className="panel-tag cyan">ALL</span>}
          >
            <div className="rank-list">
              <CrossPlatformTop platforms={platformStats} tops={tops} />
            </div>
          </Panel>
          <Panel title="热词脉冲" en="KEYWORD PULSE" className="word-panel">
            <div className="words">
              <WordCloud keywords={stats.keywords} />
            </div>
          </Panel>
        </div>
      </section>

      <section className="lower">
        <Panel
          title="实时热榜明细"
          en="LIVE FEED"
          className="table-panel"
          extra={
            <div className="tools">
              <input
                id="search"
                placeholder="搜索标题或主题…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              <select id="platformFilter" value={platform} onChange={(e) => setPlatform(e.target.value)}>
                <option value="">全部平台</option>
                {platformNames.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
              <span id="tableCount" className="count">
                {filteredItems.length} 条
              </span>
            </div>
          }
        >
          <div className="tablewrap">
            <table>
              <thead>
                <tr>
                  <th>平台</th>
                  <th>排名</th>
                  <th>主题</th>
                  <th>标签</th>
                  <th>标题</th>
                  <th style={{ textAlign: "right" }}>热度</th>
                </tr>
              </thead>
              <tbody id="realtimeBody">
                <RealtimeTable items={filteredItems} />
              </tbody>
            </table>
          </div>
        </Panel>

        <div className="lower-right">
          <SchedulePanel
            autoArchive={autoArchive}
            runner={status && status.runner}
            scheduleEvery={scheduleEvery}
            setScheduleEvery={(v) => {
              scheduleEdited.current = true;
              setScheduleEvery(v);
            }}
            scheduleMsg={scheduleMsg}
            onInstall={() => handleSchedule("install")}
            onToggle={() => handleSchedule("toggle")}
            onRun={handleRun}
          />
          <Panel title="历史交付物" en="ARCHIVE" className="history-panel">
            <div className="history-list">
              <HistoryPanel history={history} />
            </div>
          </Panel>
          <Panel title="运行日志" en="SYSTEM LOG" className="logs-panel">
            <LogsPanel logs={logs} />
          </Panel>
        </div>
      </section>

      <footer className="hud-foot">
        <span>数据源：微博 / 抖音 / 百度 / 头条 / B站 公开实时热搜接口 · SQLite 存储 data/hotsearch.db · {archiveHint}</span>
        <span>实时热榜每 {realtime ? realtime.interval || 60 : 60} 秒采集 · 仅项目运行期间生效 · 仅供观察参考</span>
      </footer>
    </div>
  );
}
