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

/**
 * 稳定摘要，64 位十六进制。
 *
 * crypto.subtle 只在安全上下文（https 或 localhost）里存在。用局域网地址
 * http://192.168.x.x 打开页面时它是 undefined，登录会直接抛
 * 「Cannot read properties of undefined (reading 'digest')」。
 * 这种情况退回家用哈希，同一个输入仍然得到同一个值，设备指纹照常稳定。
 */
async function digest(value: string) {
  if (globalThis.crypto?.subtle) {
    const bytes = new TextEncoder().encode(value);
    const hash = await crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(hash))
      .map((item) => item.toString(16).padStart(2, "0"))
      .join("");
  }
  return fallbackDigest(value);
}

function fallbackDigest(value: string) {
  const parts: string[] = [];
  for (let seed = 0; seed < 8; seed += 1) {
    let hash = (0x811c9dc5 ^ Math.imul(seed + 1, 0x9e3779b9)) >>> 0;
    for (let index = 0; index < value.length; index += 1) {
      hash ^= value.charCodeAt(index);
      hash = Math.imul(hash, 0x01000193) >>> 0;
    }
    parts.push(hash.toString(16).padStart(8, "0"));
  }
  return parts.join("");
}

/** randomUUID 同样只在安全上下文可用，局域网用 http 访问时要兜底。 */
export function uuid(): string {
  // 类型声明里 randomUUID 总是存在，实际运行时不安全上下文可能没有，用运行时判断。
  const bag = globalThis.crypto as { randomUUID?: () => string } | undefined;
  if (bag && typeof bag.randomUUID === "function") return bag.randomUUID();
  const hex = "0123456789abcdef";
  let out = "";
  for (let index = 0; index < 36; index += 1) {
    if (index === 8 || index === 13 || index === 18 || index === 23) out += "-";
    else if (index === 14) out += "4";
    else out += hex[Math.floor(Math.random() * 16)];
  }
  return out;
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
