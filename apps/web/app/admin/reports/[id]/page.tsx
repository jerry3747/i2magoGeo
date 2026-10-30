"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api } from "../../../../lib/api";
import { AdminShell } from "../../../../components/AdminShell";
import { time } from "../../../../lib/admin";

type Report = {
  id: string;
  task_id: string;
  template: string;
  detected_type: string;
  display_name: string;
  input_text: string;
  finished_at: string | null;
  summary: Record<string, unknown> & {
    target?: { name?: string };
    sample?: { valid?: number; planned?: number };
    cost?: { amount?: number; method?: string; by_role?: Record<string, number> };
    v2?: {
      metrics: Record<string, number>;
      overview: Record<string, number>;
      platforms: Array<{ name: string; visibility: number; answers: number; sources: number }>;
      competitors: Array<{ brand: string; visibility: number; top3: number }>;
      narrative?: Record<string, unknown>;
    };
  };
  queries: Array<{ text: string; cluster: string }>;
};

function pct(value?: number) {
  if (value === undefined || value === null) return "—";
  return `${Number(value).toFixed(1)}%`;
}

export default function AdminReport() {
  const params = useParams<{ id: string }>();
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Report>(`/api/admin/reports/${params.id}`)
      .then(setReport)
      .catch((err) => setError(err.message));
  }, [params.id]);

  const v2 = report?.summary.v2;
  const narrative = (v2?.narrative || {}) as {
    overview?: string;
    competition?: { status?: string; focus?: string[] };
    platform?: { eco?: string; advice?: string };
    source?: { strength?: string; opportunity?: string };
    diagnosis?: { challenge?: string; opportunity?: string };
    strategy?: Record<string, string>;
  };

  return (
    <AdminShell>
      {error && <p className="hint">{error}</p>}
      {!report && !error && <div className="loading">正在读取报告</div>}

      {report && (
        <>
          <section className="rise rise-3">
            <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start" }}>
              <div>
                <h2 style={{ marginBottom: 6 }}>
                  {report.summary.target?.name || report.display_name} · {report.detected_type === "brand" ? "品牌" : "品类"}报告
                </h2>
                <p className="muted" style={{ margin: 0, fontSize: 12.5 }}>
                  报告 {report.id.slice(0, 8)} · 任务 {report.task_id.slice(0, 8)} · 完成于 {time(report.finished_at)}
                </p>
              </div>
              <div className="row">
                <Link className="button ghost sm" href={`/reports/${report.id}`}>
                  用户视图
                </Link>
                <Link className="button ghost sm" href={`/admin/tasks/${report.task_id}`}>
                  任务详情
                </Link>
              </div>
            </div>
          </section>

          <section className="rise rise-3" style={{ marginTop: 22 }}>
            <h2>核心指标</h2>
            <div className="grid grid-metrics">
              <div className="metric">
                <b>{pct(v2?.metrics.visibility)}</b>
                <span>可见度</span>
              </div>
              <div className="metric">
                <b>{pct(v2?.metrics.top3)}</b>
                <span>Top3 占比</span>
              </div>
              <div className="metric">
                <b>{report.summary.sample?.valid ?? "—"}</b>
                <span>有效答案</span>
                <em className="frac">计划 {report.summary.sample?.planned ?? "—"}</em>
              </div>
              <div className="metric">
                <b>{report.summary.cost?.amount ? `¥${report.summary.cost.amount.toFixed(3)}` : "—"}</b>
                <span>本次成本</span>
              </div>
            </div>
          </section>

          {narrative.overview && (
            <section className="rise rise-4" style={{ marginTop: 22 }}>
              <h2>洞察</h2>
              <div className="panel" style={{ marginTop: 0 }}>
                <p style={{ margin: 0, fontSize: 13, lineHeight: 1.85, color: "var(--ink-2)" }}>{narrative.overview}</p>
                {narrative.competition?.status && (
                  <p style={{ margin: "12px 0 0", fontSize: 13, lineHeight: 1.8, color: "var(--ink-2)" }}>
                    <strong style={{ color: "var(--ink)" }}>竞争现状　</strong>
                    {narrative.competition.status}
                  </p>
                )}
                {!!narrative.competition?.focus?.length && (
                  <ul style={{ margin: "10px 0 0", paddingLeft: 18, fontSize: 12.5, color: "var(--ink-3)", lineHeight: 1.9 }}>
                    {narrative.competition.focus.map((item, index) => (
                      <li key={index}>{item}</li>
                    ))}
                  </ul>
                )}
              </div>
            </section>
          )}

          {!!v2?.platforms?.length && (
            <section className="rise rise-5" style={{ marginTop: 22 }}>
              <h2>平台表现</h2>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>平台</th>
                      <th className="num">答案数</th>
                      <th className="num">可见度</th>
                      <th className="num">信源站点</th>
                    </tr>
                  </thead>
                  <tbody>
                    {v2.platforms.map((row) => (
                      <tr key={row.name}>
                        <td>{row.name}</td>
                        <td className="num">{row.answers}</td>
                        <td className="num">{pct(row.visibility)}</td>
                        <td className="num">{row.sources}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {!!v2?.competitors?.length && (
            <section className="rise rise-5" style={{ marginTop: 22 }}>
              <h2>竞品前五</h2>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>品牌</th>
                      <th className="num">可见度</th>
                      <th className="num">Top3</th>
                    </tr>
                  </thead>
                  <tbody>
                    {v2.competitors.slice(0, 5).map((row) => (
                      <tr key={row.brand}>
                        <td>{row.brand}</td>
                        <td className="num">{pct(row.visibility)}</td>
                        <td className="num">{pct(row.top3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {!!report.queries.length && (
            <section className="rise rise-6" style={{ marginTop: 22 }}>
              <h2>问题集（{report.queries.length}）</h2>
              <div className="panel" style={{ marginTop: 0, fontSize: 12.5, lineHeight: 2, color: "var(--ink-3)" }}>
                {report.queries.map((item, index) => (
                  <div key={index}>
                    <span className="badge" style={{ marginRight: 8, fontSize: 10.5 }}>
                      {item.cluster}
                    </span>
                    {item.text}
                  </div>
                ))}
              </div>
            </section>
          )}
        </>
      )}
    </AdminShell>
  );
}
