"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../lib/api";

type Item = { id: string; title: string; draft_type: string; status: string; updated_at: string; report_id?: string };

type ReportRow = {
  task_id: string;
  report_id: string | null;
  created_at: string;
  input_text: string;
  display_name: string;
  detected_type: string;
  template: string;
  status: string;
  core_metric: number | null;
};

const TYPE_LABEL: Record<string, string> = {
  plan: "内容规划",
  faq: "FAQ",
  compare: "选购对比",
  scenario: "场景问答",
  module: "官网模块",
};

function time(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function ContentPage() {
  const [items, setItems] = useState<Item[]>([]);
  const [reports, setReports] = useState<ReportRow[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loadDrafts = useCallback(async () => {
    const data = await api<{ items: Item[] }>("/api/drafts");
    setItems(data.items);
    return data.items;
  }, []);

  useEffect(() => {
    Promise.all([loadDrafts(), api<{ items: ReportRow[] }>("/api/reports")])
      .then(([, reportData]) => setReports(reportData.items.filter((row) => row.report_id)))
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [loadDrafts]);

  // 排队后轮询：规划由后台 worker 生成，通常二三十秒，最多等两分钟。
  useEffect(() => {
    if (!pending) return;
    let tries = 0;
    const tick = async () => {
      tries += 1;
      try {
        const rows = await loadDrafts();
        const hit = rows.find((row) => row.report_id === pending);
        if (hit) {
          setPending("");
          setNotice("内容规划已生成，点标题查看");
          return;
        }
      } catch {
        /* 轮询失败不打断，下一轮再试 */
      }
      if (tries >= 24) {
        setPending("");
        setNotice("生成时间较长，稍后刷新列表看看");
        return;
      }
      timer.current = setTimeout(tick, 5000);
    };
    timer.current = setTimeout(tick, 4000);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [pending, loadDrafts]);

  async function generate(report: ReportRow) {
    if (!report.report_id) return;
    setPending(report.report_id);
    setError("");
    setNotice("");
    try {
      await api(`/api/reports/${report.report_id}/drafts`, { method: "POST" });
      setNotice("已提交，正在按这份报告的数据生成内容规划…");
    } catch (err) {
      setPending("");
      setError(err instanceof Error ? err.message : "提交失败");
    }
  }

  const draftByReport = new Map(items.filter((item) => item.report_id).map((item) => [item.report_id as string, item]));

  return (
    <>
      <div className="list-head rise rise-1">
        <div>
          <p className="kicker">规划</p>
          <h1 style={{ marginBottom: 8 }}>内容规划</h1>
          <p className="lede" style={{ marginBottom: 0 }}>
            选一份报告，系统把它的缺口、占位品牌与真实问题交给模型，产出「发什么、发在哪、要拉动哪个指标」的清单。
          </p>
        </div>
        <Link className="button ghost" href="/reports">
          历史报告
        </Link>
      </div>

      {error && <p className="hint">{error}</p>}
      {notice && <p className="hint ok">{notice}</p>}
      {loading && <div className="loading">正在读取报告</div>}

      {!loading && (
        <section className="rise rise-2">
          <h2>选择一份报告</h2>
          {reports.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>检测对象</th>
                    <th>类型</th>
                    <th className="num">核心指标</th>
                    <th>内容规划</th>
                    <th style={{ width: 110 }}></th>
                  </tr>
                </thead>
                <tbody>
                  {reports.map((report) => {
                    const draft = draftByReport.get(report.report_id as string);
                    const busy = pending === report.report_id;
                    return (
                      <tr key={report.task_id}>
                        <td className="mono" style={{ fontSize: 12.5, color: "var(--ink-3)", whiteSpace: "nowrap" }}>
                          {time(report.created_at)}
                        </td>
                        <td>
                          <span style={{ fontWeight: 550 }}>{report.input_text || report.display_name}</span>
                        </td>
                        <td>
                          <span className="badge">{report.detected_type === "brand" ? "品牌" : "品类"}</span>
                        </td>
                        <td className="num" style={{ fontSize: 12.5 }}>
                          {report.core_metric === null ? "—" : `${(report.core_metric * 100).toFixed(1)}%`}
                        </td>
                        <td>
                          {draft ? (
                            <Link className="list-link" href={`/content/${draft.id}`}>
                              已有规划
                            </Link>
                          ) : (
                            <span style={{ color: "var(--ink-4)", fontSize: 12.5 }}>未生成</span>
                          )}
                        </td>
                        <td>
                          {draft ? (
                            <Link className="button ghost sm" href={`/content/${draft.id}`}>
                              查看
                            </Link>
                          ) : (
                            <button className="sm" onClick={() => generate(report)} disabled={busy || !!pending}>
                              {busy ? "生成中" : "生成内容规划"}
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty">
              <span className="empty-mark">0</span>
              <strong>还没有可用的报告</strong>
              <span style={{ fontSize: 13.5, maxWidth: "44ch" }}>
                先在首页跑一次检测，报告生成后就能在这里选它做内容规划。
              </span>
              <Link className="button ghost sm" href="/" style={{ marginTop: 8 }}>
                去首页开始
              </Link>
            </div>
          )}
        </section>
      )}

      {!!items.length && (
        <section className="rise rise-3" style={{ marginTop: 34 }}>
          <h2>已生成的内容规划</h2>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>标题</th>
                  <th>类型</th>
                  <th>状态</th>
                  <th className="num">更新时间</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <Link className="list-link" href={`/content/${item.id}`}>
                        {item.title}
                      </Link>
                    </td>
                    <td>
                      <span className="badge">{TYPE_LABEL[item.draft_type] || item.draft_type}</span>
                    </td>
                    <td>
                      <span className={item.status === "exported" ? "badge brand" : "badge"}>
                        {item.status === "exported" ? "已导出" : "草稿"}
                      </span>
                    </td>
                    <td className="num" style={{ color: "var(--ink-3)", fontSize: 12.5 }}>
                      {time(item.updated_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}
