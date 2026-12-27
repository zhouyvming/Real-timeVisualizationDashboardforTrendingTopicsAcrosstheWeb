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

export const PLATFORM_COLORS = {
  微博: { cls: "red", hex: "#ff4d6d" },
  抖音: { cls: "teal", hex: "#00e5ff" },
  百度: { cls: "blue", hex: "#4f9dff" },
  头条: { cls: "orange", hex: "#ff9f43" },
  B站: { cls: "pink", hex: "#ff7ab8" },
};

export const platformColor = (name) => PLATFORM_COLORS[name] || { cls: "muted", hex: "#8b9bb4" };
