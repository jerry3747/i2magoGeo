"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api } from "../../../../lib/api";
import { AdminShell } from "../../../../components/AdminShell";
import { money, statusOf, time } from "../../../../lib/admin";

type Detail = {
  task: {
    id: string;
    status: string;
    kind: string;
    error_code: string | null;
    error_detail: string | null;
    created_at: string;
    finished_at: string | null;
    cost_amount: number;
    cost_method: string;
  };
  user: { id: string; email: string };
  subject: { input_text: string; display_name: string; detected_type: string; official_url: string | null };
  cognition: { category: string; industry: string; region: string; main_business: string; banned: string[]; evidence: number };
  query_count: number;
  report_id: string | null;
  samples_by_provider: Array<{ provider: string; ok: number; failed: number; tokens: number; cost: number }>;
  cost: {
    amount?: number;
    method?: string;
    by_provider?: Record<string, number>;
    by_role?: Record<string, number>;
    tokens?: { prompt: number; completion: number };
  };
  usage_events: Array<{
    id: string;
    provider: string;
    model: string;
    kind: string;
    role: string;
    prompt_tokens: number;
    completion_tokens: number;
    requests: number;
    amount: number;
    method: string;
    created_at: string;
  }>;
};

type SampleRow = {
  id: string;
  question: string;
  cluster: string;
  provider: string;
  status: string;
  error_code: string;
  rounds: number;
  search_queries: string[];
  chat_calls: number;
  search_calls: number;
  tokens: number;
  cost_amount: number;
  cost_method: string;
  mention_count: number;
  answer_preview: string;
};

type SampleDetail = {
  id: string;
  answer_text: string;
  citations: Array<{ title: string; url: string }>;
  search_queries: string[];
  mentions: Array<{ brand_name: string; is_target: boolean; rank: number | null; category_hit: boolean | null }>;
  usage: { model?: string; chat?: { calls?: number; prompt_tokens?: number; completion_tokens?: number } };
  cost_amount: number;
  cost_method: string;
};

const PLATFORM: Record<string, string> = {
  deepseek: "DeepSeek",
  kimi: "Kimi",
  doubao: "豆包",
  yuanbao: "元宝",
  qwen: "千问",
  internal: "内部推理",
};

const ROLE: Record<string, string> = {
  sample: "采样",
  intent: "意图识别",
  cognition: "建立认知",
  queries: "构建关键词",
  stats: "统计抽取",
  report: "成报",
  draft: "内容规划",
  internal: "其它",
};

export default function AdminTaskDetail() {
  const params = useParams<{ id: string }>();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [samples, setSamples] = useState<SampleRow[]>([]);
  const [provider, setProvider] = useState("");
  const [error, setError] = useState("");
  const [openId, setOpenId] = useState("");
  const [open, setOpen] = useState<SampleDetail | null>(null);

  const load = useCallback(() => {
    api<Detail>(`/api/admin/tasks/${params.id}`)
      .then((payload) => {
        setDetail(payload);
        setError("");
      })
      .catch((err) => setError(err.message));
  }, [params.id]);

  const loadSamples = useCallback(() => {
    const query = new URLSearchParams({ page_size: "100" });
    if (provider) query.set("provider", provider);
    api<{ items: SampleRow[] }>(`/api/admin/tasks/${params.id}/samples?${query.toString()}`)
      .then((payload) => setSamples(payload.items))
      .catch((err) => setError(err.message));
  }, [params.id, provider]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    loadSamples();
  }, [loadSamples]);

  async function expand(row: SampleRow) {
    if (openId === row.id) {
      setOpenId("");
      setOpen(null);
      return;
    }
    setOpenId(row.id);
    setOpen(null);
    try {
      const payload = await api<SampleDetail>(`/api/admin/samples/${row.id}`);
      setOpen(payload);
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取样本失败");
    }
  }

  return (
    <AdminShell>
      {error && <p className="hint">{error}</p>}
      {!detail && !error && <div className="loading">正在读取任务</div>}

      {detail && (
        <>
          <section className="rise rise-3">
            <h2>任务</h2>
            <div className="panel" style={{ marginTop: 0 }}>
              <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start", gap: 20 }}>
                <div>
                  <p style={{ margin: 0, fontSize: 18, fontWeight: 600 }}>{detail.subject.input_text}</p>
                  <p className="mono" style={{ margin: "6px 0 0", fontSize: 12, color: "var(--ink-4)" }}>
                    {detail.task.id}
                  </p>
                </div>
                <div className="row" style={{ gap: 10 }}>
                  {detail.report_id && (
                    <Link className="button ghost sm" href={`/admin/reports/${detail.report_id}`}>
                      查看报告
                    </Link>
                  )}
                  <Link className="button ghost sm" href={`/detect/${detail.task.id}`}>
                    进度页
                  </Link>
                </div>
              </div>

              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
                  gap: 14,
                  marginTop: 18,
                  fontSize: 12.5,
                }}
              >
                {[
                  { label: "用户", value: detail.user.email },
                  { label: "类型", value: detail.subject.detected_type === "brand" ? "品牌检测" : "品类检测" },
                  { label: "状态", value: statusOf(detail.task.status).text },
                  { label: "创建", value: time(detail.task.created_at) },
                  { label: "完成", value: time(detail.task.finished_at) },
                  { label: "问题数", value: String(detail.query_count) },
                  {
                    label: "成本",
                    value: money(detail.task.cost_amount, detail.task.cost_method),
                  },
                ].map((item) => (
                  <div key={item.label}>
                    <span style={{ color: "var(--ink-4)", fontSize: 11, display: "block", marginBottom: 4 }}>
                      {item.label}
                    </span>
                    <span style={{ color: "var(--ink-2)" }}>{item.value}</span>
                  </div>
                ))}
              </div>

              {detail.task.error_code && (
                <p className="hint" style={{ marginTop: 14 }}>
                  {detail.task.error_code}
                  {detail.task.error_detail ? ` · ${detail.task.error_detail}` : ""}
                </p>
              )}
            </div>
          </section>

          <section className="rise rise-3" style={{ marginTop: 26 }}>
            <h2>成本拆分</h2>
            <div className="grid grid-metrics">
              <div className="metric">
                <b>{money(detail.task.cost_amount, detail.task.cost_method)}</b>
                <span>任务总成本</span>
                <em className="frac">
                  {(detail.cost.tokens?.prompt || 0) + (detail.cost.tokens?.completion || 0)} tokens
                </em>
              </div>
              {Object.entries(detail.cost.by_provider || {}).map(([name, amount]) => (
                <div className="metric" key={name}>
                  <b>¥{amount.toFixed(4)}</b>
                  <span>{PLATFORM[name] || name}</span>
                  <em className="frac">按平台</em>
                </div>
              ))}
            </div>

            {!!Object.keys(detail.cost.by_role || {}).length && (
              <div className="table-wrap" style={{ marginTop: 16 }}>
                <table>
                  <thead>
                    <tr>
                      <th>环节</th>
                      <th className="num">金额</th>
                      <th style={{ width: "45%" }}>占比</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(detail.cost.by_role || {})
                      .sort((a, b) => b[1] - a[1])
                      .map(([role, amount]) => {
                        const total = Object.values(detail.cost.by_role || {}).reduce((sum, value) => sum + value, 0) || 1;
                        return (
                          <tr key={role}>
                            <td>{ROLE[role] || role}</td>
                            <td className="num">¥{amount.toFixed(4)}</td>
                            <td>
                              <span style={{ display: "inline-block", width: "100%", height: 3, background: "var(--line)", position: "relative" }}>
                                <i
                                  style={{
                                    position: "absolute",
                                    inset: 0,
                                    width: `${(amount / total) * 100}%`,
                                    background: "rgba(94,224,143,0.6)",
                                    borderRadius: 2,
                                  }}
                                />
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="rise rise-4" style={{ marginTop: 26 }}>
            <h2>各平台样本</h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>平台</th>
                    <th className="num">成功</th>
                    <th className="num">失败</th>
                    <th className="num">tokens</th>
                    <th className="num">成本</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.samples_by_provider.map((row) => (
                    <tr key={row.provider}>
                      <td>{PLATFORM[row.provider] || row.provider}</td>
                      <td className="num">{row.ok}</td>
                      <td className="num" style={{ color: row.failed ? "var(--warn)" : "var(--ink-3)" }}>
                        {row.failed}
                      </td>
                      <td className="num">{row.tokens}</td>
                      <td className="num">{row.cost ? `¥${row.cost.toFixed(4)}` : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="rise rise-5" style={{ marginTop: 26 }}>
            <div className="row" style={{ justifyContent: "space-between", alignItems: "baseline" }}>
              <h2>原始数据</h2>
              <span className="filters">
                {["", "deepseek", "doubao", "yuanbao", "qwen", "kimi"].map((key) => (
                  <button
                    key={key || "all"}
                    className={provider === key ? "chip on" : "chip"}
                    onClick={() => setProvider(key)}
                  >
                    {key ? PLATFORM[key] || key : "全部"}
                  </button>
                ))}
              </span>
            </div>

            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th style={{ width: "34%" }}>问题</th>
                    <th>平台</th>
                    <th>状态</th>
                    <th className="num">检索</th>
                    <th className="num">tokens</th>
                    <th className="num">品牌</th>
                    <th className="num">成本</th>
                    <th style={{ width: 60 }}></th>
                  </tr>
                </thead>
                <tbody>
                  {samples.map((row) => (
                    <tr key={row.id}>
                      <td style={{ fontSize: 12.5 }}>
                        <span className="badge" style={{ marginRight: 6, fontSize: 10.5 }}>
                          {row.cluster}
                        </span>
                        {row.question}
                      </td>
                      <td style={{ fontSize: 12 }}>{PLATFORM[row.provider] || row.provider}</td>
                      <td>
                        <span className={`badge ${row.status === "succeeded" ? "brand" : "danger"}`} style={{ fontSize: 10.5 }}>
                          {row.status === "succeeded" ? "成功" : row.error_code || "失败"}
                        </span>
                      </td>
                      <td className="num" style={{ fontSize: 12 }}>
                        {row.rounds} 轮
                      </td>
                      <td className="num" style={{ fontSize: 12 }}>
                        {row.tokens}
                      </td>
                      <td className="num" style={{ fontSize: 12 }}>
                        {row.mention_count}
                      </td>
                      <td className="num" style={{ fontSize: 12 }}>
                        {money(row.cost_amount, row.cost_method)}
                      </td>
                      <td>
                        <button className="list-link" onClick={() => expand(row)}>
                          {openId === row.id ? "收起" : "展开"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {openId && (
              <div className="panel" style={{ marginTop: 14 }}>
                {!open && <p className="loading">正在读取样本</p>}
                {open && (
                  <>
                    <div className="row" style={{ gap: 16, flexWrap: "wrap", fontSize: 12, color: "var(--ink-3)" }}>
                      <span>模型 {open.usage?.model || "—"}</span>
                      <span>
                        调用 {open.usage?.chat?.calls || 0} 次 · {open.usage?.chat?.prompt_tokens || 0} in /{" "}
                        {open.usage?.chat?.completion_tokens || 0} out
                      </span>
                      <span>成本 {money(open.cost_amount, open.cost_method)}</span>
                    </div>

                    {!!open.search_queries.length && (
                      <p style={{ fontSize: 12, color: "var(--ink-3)", marginTop: 10 }}>
                        检索词：{open.search_queries.join(" · ")}
                      </p>
                    )}

                    {!!open.mentions.length && (
                      <p style={{ fontSize: 12, color: "var(--ink-2)", marginTop: 8 }}>
                        提及：
                        {open.mentions.map((item, index) => (
                          <span key={index} style={{ marginRight: 10 }}>
                            <span style={{ color: item.is_target ? "var(--brand)" : "var(--ink-2)" }}>{item.brand_name}</span>
                            {item.rank ? <span style={{ color: "var(--ink-4)" }}> #{item.rank}</span> : null}
                          </span>
                        ))}
                      </p>
                    )}

                    <pre
                      style={{
                        marginTop: 12,
                        padding: "14px 16px",
                        background: "var(--bg-0)",
                        border: "1px solid var(--line)",
                        borderRadius: "var(--r-md)",
                        fontSize: 12.5,
                        lineHeight: 1.75,
                        color: "var(--ink-2)",
                        whiteSpace: "pre-wrap",
                        maxHeight: 360,
                        overflow: "auto",
                      }}
                    >
                      {open.answer_text}
                    </pre>

                    {!!open.citations.length && (
                      <div style={{ marginTop: 12, fontSize: 11.5, color: "var(--ink-3)" }}>
                        信源：
                        {open.citations.slice(0, 8).map((cite, index) => (
                          <a
                            key={index}
                            href={cite.url}
                            target="_blank"
                            rel="noreferrer"
                            style={{ marginLeft: 8, color: "var(--brand)" }}
                          >
                            {cite.title || cite.url}
                          </a>
                        ))}
                      </div>
                    )}
                  </>
                )}
              </div>
            )}
          </section>

          {!!detail.usage_events.length && (
            <section className="rise rise-6" style={{ marginTop: 26 }}>
              <h2>最近调用</h2>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>时间</th>
                      <th>来源</th>
                      <th>环节</th>
                      <th>类型</th>
                      <th className="num">in</th>
                      <th className="num">out</th>
                      <th className="num">金额</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.usage_events.map((event) => (
                      <tr key={event.id}>
                        <td className="mono" style={{ fontSize: 11.5, color: "var(--ink-4)" }}>
                          {time(event.created_at)}
                        </td>
                        <td style={{ fontSize: 12 }}>{PLATFORM[event.provider] || event.provider}</td>
                        <td style={{ fontSize: 12 }}>{ROLE[event.role] || event.role}</td>
                        <td style={{ fontSize: 12 }}>{event.kind === "search" ? `搜索 ×${event.requests}` : "对话"}</td>
                        <td className="num" style={{ fontSize: 12 }}>
                          {event.prompt_tokens || "—"}
                        </td>
                        <td className="num" style={{ fontSize: 12 }}>
                          {event.completion_tokens || "—"}
                        </td>
                        <td className="num" style={{ fontSize: 12 }}>
                          {money(event.amount, event.method)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </AdminShell>
  );
}
