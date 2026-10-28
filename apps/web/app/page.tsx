"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, fingerprint } from "../lib/api";
import { CaptchaField } from "../components/CaptchaField";

const PENDING = "i2mago.pending";

const FALLBACK_PLATFORMS = ["DeepSeek", "Kimi", "豆包", "元宝", "千问"];

const STEPS = [
  { n: "01", t: "识别意图", d: "区分品牌与品类检测，确定统计口径" },
  { n: "02", t: "建立认知", d: "解析官网语料，提取禁用词与品类锚点" },
  { n: "03", t: "构建关键词", d: "按四维语义构建真实用户提问，横向扩展增加覆盖面" },
  { n: "04", t: "多平台采样", d: "各引擎独立检索作答，信源与原文双轨留档" },
  { n: "05", t: "生成报告", d: "量化目标实体在生成式答案中的提及覆盖率，诊断 AI 认知可见性落差，并逆向定位内容供给缺口。" },
];

/** 首屏右侧的柱状可视化：环形柱缓慢呼吸，代表各平台的采样强度。 */
function Radar({ labels }: { labels: string[] }) {
  const bars = [0.42, 0.66, 0.31, 0.55, 0.78, 0.38, 0.62, 0.48, 0.71, 0.35, 0.58, 0.44];
  return (
    <div className="radar" aria-hidden="true">
      <div className="radar-ring" />
      <div className="radar-ring r2" />
      <div className="radar-ring r3" />
      <div className="radar-core" />
      <div className="radar-bars">
        {bars.map((height, index) => (
          <span
            key={index}
            className="radar-bar"
            style={{
              ["--h" as string]: `${height * 100}%`,
              ["--delay" as string]: `${index * 0.18}s`,
            }}
          />
        ))}
      </div>
      <div className="radar-scan" />
      <div className="radar-labels">
        {labels.slice(0, 4).map((name, index) => (
          <span key={name} style={{ ["--delay" as string]: `${index * 0.9}s` }}>
            {name}
          </span>
        ))}
      </div>
    </div>
  );
}

export default function HomePage() {
  const router = useRouter();
  const [text, setText] = useState("");
  const [hint, setHint] = useState("");
  const [open, setOpen] = useState(false);
  const [account, setAccount] = useState<{ quota_remaining: number } | null>(null);
  const [captcha, setCaptcha] = useState({ captcha_id: "", captcha_answer: "" });
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [platforms, setPlatforms] = useState<string[]>(FALLBACK_PLATFORMS);
  const [queryTarget, setQueryTarget] = useState(40);

  useEffect(() => {
    const saved = sessionStorage.getItem(PENDING);
    if (saved) {
      setText(saved);
      sessionStorage.removeItem(PENDING);
    }
    fetch("/api/account", { credentials: "include" })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => setAccount(data));
    // 启用的平台和问题数由后端配置决定（.env 的 ENABLED_PLATFORMS / QUERY_TARGET）
    fetch("/api/meta")
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (!data) return;
        if (Array.isArray(data.platforms) && data.platforms.length) {
          setPlatforms(data.platforms.map((item: { label: string }) => item.label));
        }
        if (data.query_target) setQueryTarget(data.query_target);
      })
      .catch(() => undefined);
  }, []);

  function judge(value: string) {
    const trimmed = value.trim();
    if (!trimmed) return "请输入官网链接或品类名称";
    if (!/[0-9A-Za-z\u4e00-\u9fff]/.test(trimmed)) return "请输入有效的官网链接或品类名称";
    if (trimmed.length > 200) return "请缩短到 200 个字符以内";
    if (/^www\./i.test(trimmed)) return "如需品牌检测，请加上 https://";
    return "";
  }

  async function submit() {
    const message = judge(text);
    setHint(message);
    if (!text.trim() || message === "请输入官网链接或品类名称" || message === "请输入有效的官网链接或品类名称" || message === "请缩短到 200 个字符以内") {
      return;
    }
    const me = await fetch("/api/account", { credentials: "include" });
    if (!me.ok) {
      sessionStorage.setItem(PENDING, text.trim());
      router.push("/login?next=/");
      return;
    }
    setAccount(await me.json());
    setOpen(true);
    setError("");
  }

  async function confirm() {
    if (submitting) return;
    if (!captcha.captcha_id || !captcha.captcha_answer.trim()) {
      setError("请先填写验证码");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      const signals = await fingerprint();
      const kind = text.trim().toLowerCase().startsWith("http://") || text.trim().toLowerCase().startsWith("https://") ? "brand" : "category";
      const created = await api<{ id: string }>("/api/detections", {
        method: "POST",
        headers: { "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({
          input_text: text.trim(),
          client_type: kind,
          captcha_id: captcha.captcha_id,
          captcha_answer: captcha.captcha_answer,
          fingerprint: signals,
          company: "",
        }),
      });
      router.push(`/detect/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "检测没有创建");
    } finally {
      setSubmitting(false);
    }
  }

  const trimmed = text.trim();
  const isLink = trimmed.toLowerCase().startsWith("http://") || trimmed.toLowerCase().startsWith("https://");
  const kind = isLink ? "品牌检测" : "品类检测";
  const quota = account?.quota_remaining ?? null;
  const blocked = quota === 0;

  return (
    <>
      <section className="hero">
        <div className="hero-grid">
          <div>
            <p className="kicker rise rise-1">Generative Engine Diagnostic</p>
            <h1 className="hero-title rise rise-2">
              量化品牌在 <span style={{ whiteSpace: "nowrap" }}>AI 答案中的<span className="glow">可见性</span>。</span>
            </h1>
            <p className="hero-sub rise rise-3">
              输入官网链接，做品牌检测；输入产品或品类名称，做品类检测。
              系统按检测类型构建不带品牌名的泛类问法，向 {platforms.join("、")} 逐一取样，
              输出目标提及率、Top1–Top3 推荐位次与可执行的优化建议。
            </p>

            <div className="entry rise rise-4">
              <div className="field">
                <input
                  id="query"
                  value={text}
                  placeholder="https://example.com 或 轻便钛合金水杯"
                  aria-label="官网链接或品类名称"
                  onChange={(event) => {
                    setText(event.target.value);
                    setHint(judge(event.target.value));
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !open) submit();
                  }}
                />
              </div>
              <button onClick={submit} disabled={submitting}>
                开始检测
              </button>
            </div>

            <div className="entry-kind rise rise-5">
              <span className={trimmed && isLink ? "on" : undefined}>
                <i />
                官网链接 → 品牌检测
              </span>
              <span className={trimmed && !isLink ? "on" : undefined}>
                <i />
                品类名称 → 品类检测
              </span>
            </div>

            {hint && <p className="hint rise">{hint}</p>}
          </div>

          <div className="hero-visual rise rise-4">
            <Radar labels={platforms} />
          </div>
        </div>

        {open && (
          <section className="panel rise" style={{ maxWidth: 800 }}>
            <p className="panel-title">确认这次检测</p>
            <p className="panel-note">
              默认 {queryTarget} 个问题、{platforms.length} 个平台，合计 {queryTarget * platforms.length} 次采样。问题里不会出现你的品牌名。
            </p>

            <div className="grid" style={{ marginBottom: 20 }}>
              <div className="metric compact">
                <b>{kind}</b>
                <span>初判类型</span>
                <em className="frac">{isLink ? "依据：链接协议" : "依据：非链接文本"}</em>
              </div>
              <div className="metric compact">
                <b>
                  {queryTarget} × {platforms.length}
                </b>
                <span>问题 × 平台</span>
                <em className="frac">计划 {queryTarget * platforms.length} 条答案</em>
              </div>
              <div className="metric">
                <b style={{ color: blocked ? "var(--warn)" : undefined }}>{quota ?? "—"}</b>
                <span>今日剩余次数</span>
                <em className="frac">{blocked ? "配额已用尽" : "本次冻结 1 次"}</em>
              </div>
            </div>

            <p className="panel-note" style={{ marginBottom: 0 }}>
              检测对象：<span className="mono" style={{ color: "var(--ink)" }}>{trimmed}</span>
            </p>

            <CaptchaField onChange={setCaptcha} />

            <div className="row" style={{ marginTop: 20 }}>
              <button onClick={confirm} disabled={submitting || blocked}>
                {submitting ? "正在提交" : blocked ? "配额不足" : "确认检测"}
              </button>
              <button className="ghost" onClick={() => setOpen(false)}>
                返回修改
              </button>
            </div>
            {blocked && <p className="hint">今日配额已用尽，明天再来或换一个账号。</p>}
            {error && <p className="hint">{error}</p>}
          </section>
        )}
      </section>

      <section className="reveal" style={{ marginTop: 96 }}>
        <h2>取样范围</h2>
        <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))" }}>
          {platforms.map((name) => (
            <div className="metric compact" key={name}>
              <b>{name}</b>
              <span>官方搜索 + 官方对话</span>
              <em className="frac">独立采样</em>
            </div>
          ))}
        </div>
      </section>

      <section className="reveal" style={{ marginTop: 72 }}>
        <h2>检测流程</h2>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
            gap: 1,
            border: "1px solid var(--line-2)",
            borderRadius: "var(--r-lg)",
            overflow: "hidden",
            background: "var(--line)",
          }}
        >
          {STEPS.map((step) => (
            <div
              key={step.n}
              style={{
                padding: "22px 20px",
                background: "var(--bg-1)",
              }}
            >
              <div
                className="mono"
                style={{
                  fontSize: 11,
                  letterSpacing: "0.16em",
                  color: "var(--brand)",
                  marginBottom: 12,
                }}
              >
                {step.n}
              </div>
              <div style={{ fontSize: 14.5, fontWeight: 550, marginBottom: 5 }}>{step.t}</div>
              <div style={{ fontSize: 12.5, color: "var(--ink-3)", lineHeight: 1.55 }}>{step.d}</div>
            </div>
          ))}
        </div>
      </section>

      <footer className="foot">
        <span>i2magoGeo · 生成式引擎诊断</span>
        <div className="foot-links">
          <a href="https://www.i2mago.com/" target="_blank" rel="noopener noreferrer">
            i2mago
          </a>
          <span>GEO = Generative Engine Optimization</span>
        </div>
      </footer>
    </>
  );
}
