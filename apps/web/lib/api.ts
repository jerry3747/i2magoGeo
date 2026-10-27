export class ApiError extends Error {
  code: string;
  constructor(message: string, code: string) {
    super(message);
    this.code = code;
  }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, { ...options, headers, credentials: "include" });
  const text = await response.text();
  const data = text ? JSON.parse(text) : {};
  if (!response.ok) {
    throw new ApiError(data?.error?.message || "请求失败", data?.error?.code || "error");
  }
  return data as T;
}

export async function fingerprint() {
  const canvas = document.createElement("canvas");
  canvas.width = 80;
  canvas.height = 24;
  const context = canvas.getContext("2d");
  if (context) {
    context.fillStyle = "#1b1914";
    context.font = "14px serif";
    context.fillText("i2mago", 4, 16);
  }
  const gl = document.createElement("canvas").getContext("webgl");
  const webgl = gl ? String(gl.getParameter(gl.RENDERER)) : "none";
  return {
    language: navigator.language,
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "unknown",
    screen: `${window.screen.width}x${window.screen.height}`,
    canvas: await digest(canvas.toDataURL()),
    webgl,
  };
}

async function digest(value: string) {
  const bytes = new TextEncoder().encode(value);
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(hash))
    .map((item) => item.toString(16).padStart(2, "0"))
    .join("");
}

export function percent(box?: { num: number; den: number } | null) {
  if (!box || !box.den) return "—";
  return `${((box.num / box.den) * 100).toFixed(1)}%`;
}

export function points(value?: number | null) {
  if (value === null || value === undefined) return "—";
  const text = value.toFixed(1);
  return value > 0 ? `+${text}` : text;
}
