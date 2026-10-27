"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api } from "../../../lib/api";

type Draft = {
  id: string;
  title: string;
  body: string;
  evidence: Array<{ text: string }>;
  cluster: string;
  report_id?: string;
  draft_type?: string;
  status?: string;
};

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
    link.download = "i2mago-draft.md";
    link.click();
    URL.revokeObjectURL(url);
    setMessage("已导出 Markdown");
  }

  if (error && !draft) return <p className="hint">{error}</p>;
  if (!draft) return <p className="loading">正在读取草稿</p>;

  const dirty = title !== draft.title || body !== draft.body;
  const units = body.replace(/\s/g, "").length;

  return (
    <>
      <div className="list-head rise rise-1">
        <div>
          <p className="kicker">Draft</p>
          <h1 style={{ fontSize: "clamp(26px, 3vw, 38px)", marginBottom: 8 }}>编辑草稿</h1>
        </div>
        <div className="row">
          <Link className="button ghost sm" href="/content">
            返回列表
          </Link>
        </div>
      </div>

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
              {units} 字{dirty ? " · 未保存" : ""}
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

          <div className="divider" />

          <h4>证据（{draft.evidence?.length || 0}）</h4>
          {draft.evidence?.length ? (
            <ul>
              {draft.evidence.map((item, index) => (
                <li key={`${index}-${item.text.slice(0, 12)}`}>{item.text}</li>
              ))}
            </ul>
          ) : (
            <p style={{ margin: 0, fontSize: 13, color: "var(--warn)" }}>
              待补充 — 这一段没有可引用的已核实事实，保存时不会自动补全。
            </p>
          )}
        </aside>
      </div>
    </>
  );
}
