export const fmt = (n) => Number(n || 0).toLocaleString("zh-CN");

export const heat = (n) => {
  n = Number(n || 0);
  if (n >= 1e8) return (n / 1e8).toFixed(1) + "亿";
  if (n >= 1e4) return (n / 1e4).toFixed(1) + "万";
  return fmt(n);
};

export const safeUrl = (u) => {
  const s = String(u || "").trim();
  return /^https?:\/\//i.test(s) ? s : "#";
};

export const parseIntervalMinutes = (sc) => {
  const text = String((sc && sc.repeat) || "");
  const h = text.match(/(\d+)\s*小时/) || text.match(/(\d+)\s*hour/i);
  const m = text.match(/(\d+)\s*分钟/) || text.match(/(\d+)\s*minute/i);
  if (h || m) return (h ? Number(h[1]) * 60 : 0) + (m ? Number(m[1]) : 0);
  return 0;
};
