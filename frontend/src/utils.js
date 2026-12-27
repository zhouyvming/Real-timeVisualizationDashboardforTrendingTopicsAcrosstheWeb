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
