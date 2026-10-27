"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { api } from "../../../../lib/api";

type Report = {
  display_name: string;
  query_set_version: number;
  queries: Array<{ text: string; cluster: string }>;
};

export default function RetestPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [report, setReport] = useState<Report | null>(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Report>(`/api/reports/${params.id}`)
      .then(setReport)
      .catch((err) => setError(err.message));
  }, [params.id]);

  async function start() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const created = await api<{ id: string }>(`/api/reports/${params.id}/retests`, { method: "POST" });
      router.push(`/detect/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "再测没有创建");
      setBusy(false);
    }
  }

  if (!report) return error ? <p className="hint">{error}</p> : <p className="loading">正在读取问题集</p>;

  const clusters = new Map<string, string[]>();
  for (const query of report.queries) {
    const bucket = clusters.get(query.cluster) || [];
    bucket.push(query.text);
    clusters.set(query.cluster, bucket);
  }

  return (
    <div className="page-narrow" style={{ width: "min(820px, 90vw)", margin: "0 auto" }}>
      <p className="kicker rise rise-1">Retest</p>
      <h1 className="rise rise-2">沿用同一套问题再测</h1>
      <p className="lede rise rise-3">
        {report.display_name} 将使用版本 {report.query_set_version} 的 {report.queries.length} 个问题
        再次向五个平台采样。问题不重新设计，这样差值才有意义。
      </p>

      <div className="grid rise rise-4" style={{ marginTop: 32 }}>
        <div className="metric">
          <b>{report.queries.length}</b>
          <span>复用问题数</span>
          <em className="frac">不重新设计</em>
        </div>
        <div className="metric">
          <b style={{ color: "var(--brand)" }}>v{report.query_set_version}</b>
          <span>问题集版本</span>
          <em className="frac">与基线一致</em>
        </div>
        <div className="metric">
          <b>5</b>
          <span>采样平台</span>
          <em className="frac">{report.queries.length * 5} 条计划答案</em>
        </div>
      </div>

      <div className="panel rise rise-5">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <div>
            <p className="panel-title">问题集</p>
            <p className="panel-note" style={{ marginBottom: 0 }}>
              {clusters.size} 个问题簇，共 {report.queries.length} 条。展开可逐条核对。
            </p>
          </div>
          <button className="ghost sm" onClick={() => setOpen((value) => !value)}>
            {open ? "收起" : "展开核对"}
          </button>
        </div>

        {open && (
          <div style={{ marginTop: 20, display: "flex", flexDirection: "column", gap: 18 }}>
            {Array.from(clusters.entries()).map(([cluster, queries]) => (
              <div key={cluster}>
                <div
                  className="mono"
                  style={{
                    fontSize: 10.5,
                    letterSpacing: "0.16em",
                    textTransform: "uppercase",
                    color: "var(--brand)",
                    marginBottom: 8,
                  }}
                >
                  {cluster} · {queries.length}
                </div>
                <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 6 }}>
                  {queries.map((query) => (
                    <li
                      key={query}
                      style={{
                        fontSize: 13.5,
                        lineHeight: 1.6,
                        color: "var(--ink-2)",
                        paddingLeft: 14,
                        position: "relative",
                      }}
                    >
                      <span
                        aria-hidden="true"
                        style={{
                          position: "absolute",
                          left: 0,
                          top: 10,
                          width: 5,
                          height: 1,
                          background: "var(--ink-4)",
                        }}
                      />
                      {query}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}

        <div className="row" style={{ marginTop: 24 }}>
          <button onClick={start} disabled={busy}>
            {busy ? "正在创建" : "确认再测"}
          </button>
          <Link className="button ghost" href={`/reports/${params.id}`}>
            返回报告
          </Link>
        </div>
        {error && <p className="hint">{error}</p>}
      </div>

      <p className="muted" style={{ fontSize: 12.5, marginTop: 24, lineHeight: 1.7 }}>
        再测单独冻结并结算 1 次配额。再测失败不会改写基线报告。
        对比报告不再作为新的基线，若想再评估请继续用最初那份基线。
      </p>
    </div>
  );
}
