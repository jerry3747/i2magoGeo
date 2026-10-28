"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api } from "../../../lib/api";

type PlanItem = {
  platform: string;
  format: string;
  title: string;
  angle: string;
  keywords: string[];
  metric: string;
  priority: string;
};

type PlanGap = {
  dimension: string;
  metric: string;
  current: number;
  target: number;
  diagnosis: string;
  items: PlanItem[];
};

type Plan = {
  summary: string;
  gaps: PlanGap[];
  notes: string[];
};

type Draft = {
  id: string;
  title: string;
  body: string;
  evidence: { plan?: Plan } | Array<{ text: string }> | null;
  cluster: string;
  report_id?: string;
  draft_type?: string;
  status?: string;
};

const PRIORITY_COLOR: Record<string, string> = {
  高: "var(--warn)",
  中: "var(--ink-2)",
  低: "var(--ink-4)",
};

function planOf(evidence: Draft["evidence"]): Plan | null {
  if (!evidence || Array.isArray(evidence)) return null;
  const plan = (evidence as { plan?: Plan }).plan;
  return plan && Array.isArray(plan.gaps) && plan.gaps.length ? plan : null;
}

export default function DraftPage() {
  const params = useParams<{ id: string }>();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Draft>(`/api/drafts/${params.id}`)
      .then((data) => {
        setDraft(data);
        setTitle(data.title);
        setBody(data.body);
      })
      .catch((err) => setError(err.message));
  }, [params.id]);

  async function save() {
    setBusy(true);
    setError("");
    try {
      await api(`/api/drafts/${params.id}`, { method: "PATCH", body: JSON.stringify({ title, body }) });
      setMessage("已保存");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  }

  async function download() {
    const response = await fetch(`/api/drafts/${params.id}/export`, {
      method: "POST",
      credentials: "include",
    });
    const text = await response.text();
    const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "i2mago-content-plan.md";
    link.click();
    URL.revokeObjectURL(url);
    setMessage("已导出 Markdown");
  }

  if (error && !draft) return <p className="hint">{error}</p>;
  if (!draft) return <p className="loading">正在读取内容规划</p>;

  const plan = planOf(draft.evidence);
  const totalItems = plan ? plan.gaps.reduce((sum, gap) => sum + gap.items.length, 0) : 0;

  return (
    <>
      <div className="list-head rise rise-1">
        <div>
          <p className="kicker">{plan ? "Content plan" : "Draft"}</p>
          <h1 style={{ fontSize: "clamp(26px, 3vw, 38px)", marginBottom: 10 }}>
            {plan ? draft.title : "编辑草稿"}
          </h1>
          {plan && (
            <p className="lede" style={{ marginBottom: 0, maxWidth: "68ch" }}>
              按缺口排的内容生产计划：每个维度缺什么内容、用什么形式发在哪个平台、要拉动哪个指标。
            </p>
          )}
        </div>
        <div className="row">
          <button className="ghost sm" onClick={download}>
            导出 Markdown
          </button>
          {draft.report_id && (
            <Link className="button ghost sm" href={`/reports/${draft.report_id}`}>
              回到报告
            </Link>
          )}
          <Link className="button ghost sm" href="/content">
            返回列表
          </Link>
        </div>
      </div>

      {plan ? (
        <div className="reveal rise rise-2" style={{ display: "grid", gap: 20 }}>
          {plan.summary && (
            <div className="panel" style={{ marginTop: 0, padding: "18px 20px" }}>
              <p style={{ margin: 0, fontSize: 14, lineHeight: 1.75, color: "var(--ink-2)" }}>
                {plan.summary}
              </p>
              <p className="mono" style={{ margin: "10px 0 0", fontSize: 11.5, color: "var(--ink-4)" }}>
                {plan.gaps.length} 个缺口 · {totalItems} 条内容
              </p>
            </div>
          )}

          {plan.gaps.map((gap, index) => (
            <section key={`${gap.dimension}-${index}`}>
              <div
                style={{
                  display: "flex",
                  alignItems: "baseline",
                  gap: 12,
                  flexWrap: "wrap",
                  marginBottom: 8,
                }}
              >
                <span className="mono" style={{ fontSize: 11, color: "var(--brand)", letterSpacing: "0.16em" }}>
                  {String(index + 1).padStart(2, "0")}
                </span>
                <h2 style={{ margin: 0, fontSize: 19 }}>{gap.dimension}</h2>
                <span className="badge">
                  {gap.metric} {gap.current}% → {gap.target}%
                </span>
              </div>
              {gap.diagnosis && (
                <p style={{ margin: "0 0 12px", fontSize: 13, color: "var(--ink-3)", maxWidth: "78ch", lineHeight: 1.7 }}>
                  {gap.diagnosis}
                </p>
              )}

              <div style={{ display: "grid", gap: 10 }}>
                {gap.items.map((item, key) => (
                  <article
                    key={`${item.platform}-${key}`}
                    className="panel"
                    style={{ marginTop: 0, padding: "16px 18px" }}
                  >
                    <div className="row" style={{ gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
                      <span className="badge brand">{item.platform}</span>
                      <span className="badge">{item.format}</span>
                      {item.priority && (
                        <span
                          className="mono"
                          style={{ fontSize: 11, color: PRIORITY_COLOR[item.priority] || "var(--ink-4)" }}
                        >
                          优先级 {item.priority}
                        </span>
                      )}
                    </div>
                    <p style={{ margin: "0 0 8px", fontSize: 15, fontWeight: 550, color: "var(--ink)", lineHeight: 1.5 }}>
                      {item.title}
                    </p>
                    {item.angle && (
                      <p style={{ margin: "0 0 8px", fontSize: 13, color: "var(--ink-2)", lineHeight: 1.7 }}>
                        {item.angle}
                      </p>
                    )}
                    <div
                      style={{
                        display: "flex",
                        gap: "6px 18px",
                        flexWrap: "wrap",
                        fontSize: 12,
                        color: "var(--ink-3)",
                      }}
                    >
                      {item.metric && (
                        <span>
                          <span style={{ color: "var(--ink-4)" }}>目标指标 </span>
                          {item.metric}
                        </span>
                      )}
                      {!!item.keywords.length && (
                        <span>
                          <span style={{ color: "var(--ink-4)" }}>关键词 </span>
                          {item.keywords.join("、")}
                        </span>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            </section>
          ))}

          {!!plan.notes?.length && (
            <section>
              <h2 style={{ fontSize: 17 }}>执行提醒</h2>
              <ul style={{ margin: 0, paddingLeft: 20, color: "var(--ink-2)", fontSize: 13.5, lineHeight: 1.9 }}>
                {plan.notes.map((note, index) => (
                  <li key={index}>{note}</li>
                ))}
              </ul>
            </section>
          )}

          {message && <p className="hint ok">{message}</p>}
        </div>
      ) : (
        <div className="split rise rise-2">
          <div className="editor">
            <input
              value={title}
              onChange={(event) => {
                setTitle(event.target.value);
                setMessage("");
              }}
              aria-label="草稿标题"
              placeholder="草稿标题"
            />
            <textarea
              value={body}
              onChange={(event) => {
                setBody(event.target.value);
                setMessage("");
              }}
              aria-label="草稿正文"
              placeholder="草稿正文"
            />
            <div className="row" style={{ justifyContent: "space-between" }}>
              <div className="row">
                <button onClick={save} disabled={busy}>
                  {busy ? "保存中" : "保存"}
                </button>
                <button className="ghost" onClick={download}>
                  导出 Markdown
                </button>
              </div>
              <span className="mono" style={{ fontSize: 12, color: "var(--ink-4)" }}>
                {body.replace(/\s/g, "").length} 字
                {title !== draft.title || body !== draft.body ? " · 未保存" : ""}
              </span>
            </div>
            {error && <p className="hint">{error}</p>}
            {message && <p className="hint ok">{message}</p>}
          </div>

          <aside className="side-panel">
            <h4>问题簇</h4>
            <p style={{ margin: "0 0 4px", fontSize: 13.5, color: "var(--ink)", fontWeight: 550 }}>
              {draft.cluster || "—"}
            </p>
          </aside>
        </div>
      )}
    </>
  );
}
