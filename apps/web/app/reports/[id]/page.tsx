"use client";

import Link from "next/link";
import React from "react";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api, percent, points } from "../../../lib/api";

type Box = { num: number; den: number; ratio?: number };
type Slice = {
  name: string;
  metrics: Record<string, Box | null>;
  angle?: string;
  sources?: string[];
  proofs?: string[];
  /** 平台切片专有：该平台模型自己规划的检索轮次与检索词数量。 */
  search?: { rounds: number; queries: number; searched_ratio: number };
};

type SearchTrace = {
  dimension: string;
  total: number;
  queries: Array<{ text: string; count: number }>;
};
type Evidence = {
  question: string;
  provider: string;
  excerpt: string;
  citations: Array<{ title: string; url: string }>;
  category_hit?: boolean;
  reason?: string;
};
type CompareMetric = { baseline: Box | null; retest: Box | null; delta: number | null };
type Report = {
  id: string;
  template: string;
  detected_type: string;
  display_name: string;
  input_text: string;
  official_url?: string | null;
  query_set_version: number;
  finished_at?: string | null;
  baseline_report_id?: string | null;
  can_retest: boolean;
  summary: {
    sample: { valid: number; planned: number; by_provider: Record<string, number>; insufficient: boolean };
    metrics: Record<string, unknown>;
    slices: { providers: Slice[]; clusters: Slice[]; intents?: Slice[]; stages?: Slice[] };
    evidence: Evidence[];
    compare?: { metrics: Record<string, CompareMetric>; evidence_pairs: Array<Record<string, string>> };
  };
  advice: Array<{
    cluster: string;
    text: string;
    needs_evidence: boolean;
    direction?: string;
    channels?: string;
    topics?: string[];
  }>;
};

const NAMES: Record<string, string> = {
  brand_mention: "品牌提及率",
  target_mention: "目标提及率",
  top1: "Top1 提及率",
  top2: "Top2 提及率",
  top3: "Top3 提及率",
  ordered_ratio: "有序推荐占比",
  brand_presence: "品牌出现率",
  category_mention: "品类提及率",
};

// 每个指标的计算口径，悬停提示用。
const FORMULA: Record<string, string> = {
  target_mention: "检测对象被提及的答案数 ÷ 有效答案数。分母是全部有效答案，不只算了前三。",
  brand_mention: "目标品牌被提及的答案数 ÷ 有效答案数。",
  brand_presence: "至少出现一个品牌的答案数 ÷ 有效答案数，不区分是哪一个品牌。",
  category_mention: "答案正文出现品类或其同义叫法的答案数 ÷ 有效答案数。含同义叫法与带修饰语的写法。",
  top1: "检测对象在有序推荐里排第一的答案数 ÷ 有效答案数。只有明确排序才记位次。",
  top2: "检测对象在有序推荐里排第二的答案数 ÷ 有效答案数。",
  top3: "检测对象在有序推荐里排第三的答案数 ÷ 有效答案数。",
  ordered_ratio: "存在可解析推荐顺序的答案数 ÷ 有效答案数。散文里提到品牌但没排序的不算。",
};

const PLATFORM: Record<string, string> = {
  deepseek: "DeepSeek",
  kimi: "Kimi",
  doubao: "豆包",
  yuanbao: "元宝",
  qwen: "千问",
};

function ratio(box?: Box | null) {
  if (!box || !box.den) return 0;
  return box.num / box.den;
}

export default function ReportPage() {
  const params = useParams<{ id: string }>();
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState("");
  const [showAllEvidence, setShowAllEvidence] = useState(false);
  const [drafting, setDrafting] = useState(false);

  useEffect(() => {
    api<Report>(`/api/reports/${params.id}`)
      .then(setReport)
      .catch((err) => setError(err.message));
  }, [params.id]);

  async function drafts() {
    setDrafting(true);
    try {
      await api(`/api/reports/${params.id}/drafts`, { method: "POST" });
      location.href = "/content";
    } catch (err) {
      setError(err instanceof Error ? err.message : "草稿没有创建");
      setDrafting(false);
    }
  }

  if (!report) return error ? <p className="hint">{error}</p> : <p className="loading">正在读取报告</p>;

  const rawMetrics = (report.summary.metrics || {}) as Record<string, unknown>;
  const metrics: Record<string, Box | undefined> = {};
  for (const [key, value] of Object.entries(rawMetrics)) {
    if (value && typeof value === "object" && "num" in (value as Record<string, unknown>)) {
      metrics[key] = value as Box;
    }
  }
  const topBrands = (rawMetrics.top_brands || {}) as Record<string, string | null>;
  const ranking = Array.isArray(rawMetrics.ranking)
    ? (rawMetrics.ranking as Array<Record<string, unknown>>)
    : [];
  const compare = report.summary.compare;
  const isCompare = report.template === "compare";
  const isBrand = isCompare ? report.detected_type === "brand" : report.template === "brand";
  // 品类检测里输入可能带品牌（「维达冰感湿巾」），这时核心指标是目标提及率，
  // 其余品牌是竞品；只有纯品类输入才退回「品牌出现率」。
  const hasTarget = !isBrand && Boolean(report.summary.metrics.target_mention);
  const keys = isBrand
    ? ["brand_mention", "top1", "top2", "top3", "ordered_ratio"]
    : hasTarget
    ? ["target_mention", "category_mention", "top1", "top2", "top3"]
    : ["brand_presence", "category_mention", "top1", "top2", "top3"];

  const sample = report.summary.sample;
  const evidence = isCompare ? [] : report.summary.evidence || [];
  const pairs = compare?.evidence_pairs || [];
  const visibleEvidence = showAllEvidence ? evidence : evidence.slice(0, 4);
  const visiblePairs = showAllEvidence ? pairs : pairs.slice(0, 3);

  const clusterMeta = new Map<string, Slice>();
  for (const item of report.summary.slices.clusters || []) clusterMeta.set(item.name, item);

  const metaBits: Array<{ label: string; value: string }> = [
    { label: "问题集版本", value: `v${report.query_set_version}` },
    { label: "有效答案", value: `${sample.valid} / ${sample.planned}` },
  ];
  if (report.finished_at) {
    metaBits.push({
      label: "完成时间",
      value: new Date(report.finished_at).toLocaleString("zh-CN", {
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      }),
    });
  }
  if (report.official_url) {
    metaBits.push({ label: "官网", value: report.official_url.replace(/^https?:\/\//, "") });
  }

  return (
    <>
      <header className="report-head rise rise-1">
        {/* 小标签放用户输入的原词，不用 Brand / Category 这类内部类型名。
            输入与展示名相同时，标题用「检测报告」，避免两行重复同一个词。 */}
        <p className="kicker">{report.input_text || report.display_name}</p>
        <h1 style={{ marginBottom: 0 }}>
          {report.input_text && report.input_text !== report.display_name
            ? report.display_name
            : "检测报告"}
        </h1>

        <div className="report-meta">
          <span className={isCompare ? "badge brand" : "badge"}>
            {isCompare ? "前后对比" : isBrand ? "品牌检测" : "品类检测"}
          </span>
          {sample.insufficient && <span className="badge warn">样本不足</span>}
          {metaBits.map((bit) => (
            <span key={bit.label} style={{ display: "inline-flex", gap: 6 }}>
              <span style={{ color: "var(--ink-4)" }}>{bit.label}</span>
              <span className="mono" style={{ color: "var(--ink-2)" }}>
                {bit.value}
              </span>
            </span>
          ))}
        </div>

        <div className="report-actions">
          {report.can_retest && (
            <Link className="button" href={`/reports/${report.id}/retest`}>
              优化后再测
            </Link>
          )}
          {report.baseline_report_id && (
            <Link className="button ghost" href={`/reports/${report.baseline_report_id}`}>
              查看基线
            </Link>
          )}
          <button className="ghost" onClick={drafts} disabled={drafting}>
            {drafting ? "正在排队" : "生成内容规划"}
          </button>
          <button className="ghost" onClick={() => window.print()}>
            下载 PDF
          </button>
        </div>
        {error && <p className="hint">{error}</p>}
      </header>

      {/* 总览 */}
      <section className="rise rise-2">
        <h2>{isCompare ? "总览对比" : "核心指标"}</h2>

        {compare ? (
          <div className="compare-grid">
            <div className="compare-row head">
              <span>指标</span>
              <span style={{ textAlign: "right" }}>基线</span>
              <span style={{ textAlign: "right" }}>再测</span>
              <span style={{ textAlign: "right" }}>差值</span>
            </div>
            {keys.map((key) => {
              const row = compare.metrics[key];
              const isTop = key.startsWith("top");
              const topName = isBrand || isTop ? null : topBrands[key];
              return (
                <div className="compare-row" key={key}>
                  <span className="name">
                    {hasTarget && isTop ? `目标 ${NAMES[key]}` : NAMES[key]}
                    {topName && (
                      <span style={{ color: "var(--ink-4)", marginLeft: 6, fontSize: 12 }}>
                        {topName}
                      </span>
                    )}
                  </span>
                  <span className="v base">{percent(row?.baseline)}</span>
                  <span className="v">{percent(row?.retest)}</span>
                  <span
                    className={`v delta ${
                      row?.delta === null || row?.delta === undefined
                        ? ""
                        : row.delta > 0
                        ? "up"
                        : row.delta < 0
                        ? "down"
                        : ""
                    }`}
                    style={{ fontWeight: 600 }}
                  >
                    {row?.delta === null || row?.delta === undefined ? (
                      "—"
                    ) : (
                      <>
                        {row.delta > 0 ? "↑" : row.delta < 0 ? "↓" : ""} {points(row.delta)}
                      </>
                    )}
                  </span>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="grid grid-metrics">
            {keys.map((key) => {
              const box = metrics[key];
              const value = ratio(box as Box);
              // Top1/2/3 现在是检测对象自己的位次，不能再挂"占据该位次的品牌"。
              const topName = isBrand ? null : topBrands[key];
              const isTop = key.startsWith("top");
              const label = hasTarget && isTop ? `目标 ${NAMES[key]}` : NAMES[key];
              return (
                <div className={key === keys[0] ? "metric hi" : "metric"} key={key}>
                  <b>{percent(box as Box)}</b>
                  <span>{label}</span>
                  {topName && !isTop && (
                    <em className="frac" style={{ color: "var(--ink-3)" }}>
                      {topName}
                    </em>
                  )}
                  <em className="frac" title={FORMULA[key]}>
                    {box ? `${box.num} / ${box.den}` : "分母为 0"}
                  </em>
                  <div className="bar">
                    <i style={{ width: `${value * 100}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* 平台拆分 */}
      {!!report.summary.slices.providers?.length && (
        <section className="reveal">
          <h2>目标提及率 · 各平台表现</h2>
          <div className="panel" style={{ marginTop: 0, padding: "16px 16px" }}>
            <div className="provider-list">
              {report.summary.slices.providers.map((item, index) => {
                const m = item.metrics as Record<string, unknown>;
                const target = (m.target_mention || m.brand_mention) as Box | undefined;
                const presence = (m.brand_presence || m.category_mention) as Box | undefined;
                const tops = ["top1", "top2", "top3"].map((k) => m[k] as Box | undefined);
                const topRows = ((m.ranking || []) as Array<Record<string, unknown>>).slice(0, 3);
                const label = PLATFORM[item.name] || item.name;
                const main = target ?? presence;
                return (
                  <div className="provider-row provider-row-detail" key={item.name}>
                    <span className="name">{label}</span>
                    <span className="track">
                      <i
                        style={{ width: `${ratio(main) * 100}%`, ["--d" as string]: `${index * 90}ms` }}
                      />
                    </span>
                    <span className="val">
                      {main ? percent(main) : <span style={{ color: "var(--warn)", fontSize: 11.5 }}>样本不足</span>}
                    </span>
                    <div className="provider-detail">
                      <span className="mono">
                        {tops
                          .map((box, i) => `T${i + 1} ${box ? String(box.num) : "0"}`)
                          .join(" · ")}
                      </span>
                      {item.search && (
                        <span className="mono" title="该平台模型自己规划的检索轮次与检索词数量">
                          检索 {item.search.rounds} 轮 / {item.search.queries} 词
                        </span>
                      )}
                      {!!topRows.length && (
                        <span>
                          前3：{topRows.map((row) => (
                            <span key={String(row.brand)}>
                              {Boolean(row.is_target) ? <b>{String(row.brand)}</b> : String(row.brand)}
                            </span>
                          )).reduce((acc: React.ReactNode[], x, i) => (i ? [...acc, "、", x] : [x]), [])}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
          <p className="muted" style={{ fontSize: 12, marginTop: 12 }}>
            有效答案分布：
            {Object.entries(sample.by_provider).map(([name, count]) => (
              <span key={name} className="mono" style={{ marginLeft: 10 }}>
                {PLATFORM[name] || name} {count}
              </span>
            ))}
          </p>
        </section>
      )}

      {/* 检索留痕：模型自己规划出来的检索词，是 GEO 最直观的证据 */}
      {!!(report.summary as { search_trace?: SearchTrace[] }).search_trace?.length && (
        <section className="reveal">
          <h2>AI 实际怎么搜的</h2>
          <p className="muted" style={{ fontSize: 12.5, marginTop: -4, marginBottom: 14, maxWidth: "76ch" }}>
            下面是各平台模型自己写出来的检索词，按维度归拢。判断一个维度为什么缺席，先看它有没有搜到「你这一类内容」。
          </p>
          <div style={{ display: "grid", gap: 14 }}>
            {((report.summary as { search_trace?: SearchTrace[] }).search_trace || []).map((row) => (
              <div className="panel" key={row.dimension} style={{ marginTop: 0, padding: "14px 16px" }}>
                <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                  <span style={{ fontSize: 13.5, fontWeight: 550 }}>{row.dimension}</span>
                  <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-4)" }}>
                    {row.queries.length} 条 / 共 {row.total} 次
                  </span>
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                  {row.queries.map((query) => (
                    <span
                      key={query.text}
                      className="mono"
                      style={{
                        fontSize: 11.5,
                        padding: "3px 9px",
                        borderRadius: 999,
                        border: "1px solid var(--line-2)",
                        color: query.count > 1 ? "var(--ink-2)" : "var(--ink-3)",
                      }}
                    >
                      {query.text}
                      {query.count > 1 && <span style={{ color: "var(--brand)" }}> ×{query.count}</span>}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* 排行榜（品类） */}
      {ranking.length > 0 && (
        <section className="reveal">
          <h2>品牌提及排行</h2>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th style={{ width: 48 }}>#</th>
                  <th>品牌</th>
                  <th className="num">提及率</th>
                  <th style={{ width: "26%" }}></th>
                  <th className="num">Top1</th>
                  <th className="num">Top2</th>
                  <th className="num">Top3</th>
                </tr>
              </thead>
              <tbody>
                {ranking.slice(0, 10).map((row, index) => {
                  const box = row.mention as Box | undefined;
                  const value = ratio(box);
                  return (
                    <tr key={String(row.brand)}>
                      <td className="mono" style={{ color: index < 3 ? "var(--brand)" : "var(--ink-4)", fontSize: 12 }}>
                        {String(index + 1).padStart(2, "0")}
                      </td>
                      <td style={{ fontWeight: 500, color: "var(--ink)", whiteSpace: "nowrap" }}>
                        {String(row.brand)}
                        {Boolean(row.is_target) && (
                          <span className="badge brand" style={{ marginLeft: 6, fontSize: 11 }}>
                            检测对象
                          </span>
                        )}
                      </td>
                      <td className="num">{percent(box)}</td>
                      <td>
                        <span className="track" style={{ display: "block", height: 3 }}>
                          <i
                            style={{
                              width: `${value * 100}%`,
                              ["--d" as string]: `${index * 50}ms`,
                            }}
                          />
                        </span>
                      </td>
                      <td className="num" style={{ color: "var(--ink-3)" }}>
                        {String(row.top1_count)}
                      </td>
                      <td className="num" style={{ color: "var(--ink-3)" }}>
                        {String(row.top2_count)}
                      </td>
                      <td className="num" style={{ color: "var(--ink-3)" }}>
                        {String(row.top3_count)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="muted" style={{ fontSize: 12, marginTop: 12 }}>
            条形长度表示该品牌的提及率；TOP1 / TOP2 / TOP3 为占据该位次的次数。默认展示前 10 名。
          </p>
        </section>
      )}

      {/* 问题簇 */}
      {!!report.summary.slices.clusters?.length && (
        <section className="reveal">
          <h2>问题簇拆分</h2>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>问题簇</th>
                  <th className="num">{isBrand ? "品牌提及率" : hasTarget ? "目标提及率" : "品类提及率"}</th>
                  <th className="num">{isBrand || hasTarget ? "Top1" : "品牌出现率"}</th>
                  <th className="num">品类提及率</th>
                  <th style={{ width: "34%" }}></th>
                </tr>
              </thead>
              <tbody>
                {[...(report.summary.slices.clusters || [])]
                  .sort(
                    (a, b) =>
                      ratio(a.metrics[(isBrand && "brand_mention") || (hasTarget && "target_mention") || "category_mention"]) -
                      ratio(b.metrics[(isBrand && "brand_mention") || (hasTarget && "target_mention") || "category_mention"])
                  )
                  .map((item) => {
                    const main = item.metrics[(isBrand && "brand_mention") || (hasTarget && "target_mention") || "category_mention"];
                    const second = isBrand || hasTarget ? item.metrics.top1 : item.metrics.brand_presence;
                    const third = item.metrics.category_mention;
                    const value = ratio(main);
                    return (
                      <tr key={item.name}>
                        <td style={{ fontWeight: 500, color: "var(--ink)" }}>{item.name}</td>
                        <td className="num" style={{ color: value < 0.2 ? "var(--warn)" : "var(--ink)" }}>
                          {percent(main)}
                        </td>
                        <td className="num" style={{ color: "var(--ink-3)" }}>
                          {percent(second)}
                        </td>
                        <td className="num" style={{ color: "var(--ink-4)" }}>
                          {percent(third)}
                        </td>
                        <td>
                          <span className="track" style={{ height: 3 }}>
                            <i style={{ width: `${value * 100}%` }} />
                          </span>
                        </td>
                      </tr>
                    );
                  })}
              </tbody>
            </table>
          </div>
          <p className="muted" style={{ fontSize: 12, marginTop: 12 }}>
            {hasTarget ? "按目标提及率从低到高排列，缺口在前。" : "按提及率从低到高排列，缺口在前。"}
          </p>
        </section>
      )}

      {/* 机会清单：被回答了但没提到检测对象的问题 */}
      {(() => {
        const gaps = ((report.summary as Record<string, unknown>).opportunities || []) as Array<{
          question: string;
          cluster: string;
          providers: number;
          leaders: string[];
          state?: string;
          target_hits?: number;
        }>;
        if (!gaps.length) return null;
        return (
          <section className="reveal">
            <h2>机会清单</h2>
            <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>
              这些问题 AI 给出了推荐，但检测对象没有出现在答案里——正是可以直接动手的地方。
            </p>
            <div className="table-wrap" style={{ marginTop: 14 }}>
              <table>
                <thead>
                  <tr>
                    <th>问题</th>
                    <th>问题簇</th>
                    <th className="num">状态</th>
                    <th>答案里出现的品牌</th>
                  </tr>
                </thead>
                <tbody>
                  {gaps.map((gap, index) => (
                    <tr key={`${index}-${gap.question}`}>
                      <td style={{ color: "var(--ink)" }}>{gap.question}</td>
                      <td><span className="badge">{gap.cluster}</span></td>
                      <td>
                        <span className={`badge ${gap.state === "缺席" ? "danger" : "warn"}`}>
                          {gap.state} {gap.target_hits}/{gap.providers}
                        </span>
                      </td>
                      <td style={{ color: "var(--ink-3)" }}>{gap.leaders.join("、") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        );
      })()}

      {/* 优化建议 */}
      {!!report.advice?.length && (
        <section className="reveal">
          <h2>GEO 优化建议</h2>
          {report.advice.map((item, index) => {
            const cluster = clusterMeta.get(item.cluster);
            return (
              <article className={item.needs_evidence ? "advice-card needs" : "advice-card"} key={item.cluster}>
                <span className="idx">{String(index + 1).padStart(2, "0")}</span>
                <div className="body">
                  <span className="cluster">{item.cluster}</span>
                  <p>{item.text}</p>
                  {item.direction && (
                    <p style={{ marginTop: 10, fontSize: 13, color: "var(--ink-2)" }}>
                      <span style={{ color: "var(--ink-4)" }}>内容方向：</span>{item.direction}
                    </p>
                  )}
                  {!!item.topics?.length && (
                    <p style={{ marginTop: 6, fontSize: 13, color: "var(--ink-2)" }}>
                      <span style={{ color: "var(--ink-4)" }}>选题：</span>{item.topics.join("、")}
                    </p>
                  )}
                  {item.channels && (
                    <p style={{ marginTop: 6, fontSize: 13, color: "var(--ink-2)" }}>
                      <span style={{ color: "var(--ink-4)" }}>发布：</span>{item.channels}
                    </p>
                  )}
                </div>
              </article>
            );
          })}
        </section>
      )}

      {isCompare && (
        <section className="reveal">
          <h2>基线 / 再测对照</h2>
          {!visiblePairs.length && (
            <div className="empty">
              <span className="empty-mark">—</span>
              <strong>没有可对照的摘录</strong>
              <span style={{ fontSize: 13 }}>两侧都缺少有效答案原文。</span>
            </div>
          )}
          {visiblePairs.map((item, index) => (
            <article className="evidence-card" key={`${index}-${item.question}`}>
              <p className="q">
                <span className="badge">{PLATFORM[item.provider] || item.provider}</span>
                <span>{item.question}</span>
              </p>
              <div style={{ display: "grid", gap: 8 }}>
                <p className={item.baseline_excerpt ? "a" : "a none"}>
                  <span style={{ color: "var(--ink-4)", fontSize: 11, letterSpacing: "0.1em" }}>基线</span>
                  {"\n"}
                  {item.baseline_excerpt || "无有效答案"}
                </p>
                <p className={item.retest_excerpt ? "a" : "a none"}>
                  <span style={{ color: "var(--brand)", fontSize: 11, letterSpacing: "0.1em" }}>再测</span>
                  {"\n"}
                  {item.retest_excerpt || "无有效答案"}
                </p>
              </div>
            </article>
          ))}
          {pairs.length > 3 && (
            <button className="quiet" onClick={() => setShowAllEvidence((value) => !value)}>
              {showAllEvidence ? "收起" : `展开全部 ${pairs.length} 条`}
            </button>
          )}
        </section>
      )}

      <footer className="foot">
        <span>
          口径说明：分母为该切片的有效答案数。位次仅在有可解析推荐顺序时记录。
          比例保留 1 位小数，差值为再测减基线，单位为百分点。
        </span>
        <div className="foot-links">
          <Link href="/reports">全部报告</Link>
        </div>
      </footer>
    </>
  );
}
