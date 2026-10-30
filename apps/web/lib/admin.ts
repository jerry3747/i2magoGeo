/** 后台页面共用的小工具。 */

export const STATUS: Record<string, { text: string; cls: string }> = {
  queued: { text: "排队中", cls: "live" },
  running_intent: { text: "识别意图", cls: "live" },
  running_cognition: { text: "建立认知", cls: "live" },
  running_queries: { text: "构建关键词", cls: "live" },
  running_sampling: { text: "采样中", cls: "live" },
  running_stats: { text: "统计中", cls: "live" },
  running_report: { text: "成报中", cls: "live" },
  awaiting_confirmation: { text: "待确认", cls: "warn" },
  completed: { text: "已完成", cls: "brand" },
  partial: { text: "部分完成", cls: "warn" },
  failed: { text: "失败", cls: "danger" },
  cancelled: { text: "已取消", cls: "" },
};

export const PLATFORM: Record<string, string> = {
  deepseek: "DeepSeek",
  kimi: "Kimi",
  doubao: "豆包",
  yuanbao: "元宝",
  qwen: "千问",
  internal: "内部推理",
};

export function statusOf(status: string) {
  return STATUS[status] || { text: status, cls: "" };
}

/** 成本显示：历史无采集与未配价必须和「真的 0 元」区分开。 */
export function money(amount: number | null | undefined, method: string) {
  if (method === "unknown") return "—";
  if (method === "unpriced") return "未计价";
  return `¥${Number(amount || 0).toFixed(4)}`;
}

export function time(value: string | null | undefined) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function duration(seconds: number | null | undefined) {
  if (!seconds && seconds !== 0) return "—";
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes}m${String(seconds % 60).padStart(2, "0")}s`;
}
