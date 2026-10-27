"use client";

import Link from "next/link";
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
  advice: Array<{ cluster: string; text: string; needs_evidence: boolean }>;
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
            {drafting ? "正在排队" : "生成内容草稿"}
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
                  <em className="frac">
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
          <h2>平台拆分</h2>
          <div className="panel" style={{ marginTop: 0, padding: "16px 10px" }}>
            <div className="provider-list">
              {report.summary.slices.providers.map((item, index) => {
                const key = isBrand ? "brand_mention" : "category_mention";
                const box = item.metrics[key];
                const value = ratio(box);
                const label = PLATFORM[item.name] || item.name;
                return (
                  <div className="provider-row" key={item.name}>
                    <span className="name">{label}</span>
                    <span className="track">
                      <i
                        style={{ width: `${value * 100}%`, ["--d" as string]: `${index * 90}ms` }}
                      />
                    </span>
                    <span className="val">
                      {box ? percent(box) : <span style={{ color: "var(--warn)", fontSize: 11.5 }}>样本不足</span>}
                    </span>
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
                  <th className="num">{isBrand ? "品牌提及率" : "品类提及率"}</th>
                  <th className="num">{isBrand ? "Top1" : "品牌出现率"}</th>
                  <th style={{ width: "34%" }}></th>
                </tr>
              </thead>
              <tbody>
                {[...(report.summary.slices.clusters || [])]
                  .sort(
                    (a, b) =>
                      ratio(a.metrics[isBrand ? "brand_mention" : "category_mention"]) -
                      ratio(b.metrics[isBrand ? "brand_mention" : "category_mention"])
                  )
                  .map((item) => {
                    const main = item.metrics[isBrand ? "brand_mention" : "category_mention"];
                    const second = isBrand ? item.metrics.top1 : item.metrics.brand_presence;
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
            按提及率从低到高排列，缺口在前。
          </p>
        </section>
      )}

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
                  {!!cluster?.sources?.length && (
                    <p style={{ marginTop: 10, fontSize: 12, color: "var(--ink-4)" }}>
                      常见内容源：{cluster.sources.join("、")}
                    </p>
                  )}
                </div>
              </article>
            );
          })}
        </section>
      )}

      {/* 证据 */}
      <section className="reveal">
        <h2>{isCompare ? "基线 / 再测对照" : "答案证据"}</h2>

        {isCompare ? (
          <>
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
          </>
        ) : (
          <>
            {!evidence.length && (
              <div className="empty">
                <span className="empty-mark">—</span>
                <strong>本次没有有效答案</strong>
                <span style={{ fontSize: 13 }}>可以回到进度页重试失败的步骤。</span>
              </div>
            )}
            {visibleEvidence.map((item, index) => (
              <article className="evidence-card" key={`${index}-${item.question}`}>
                <p className="q">
                  <span className="badge">{PLATFORM[item.provider] || item.provider}</span>
                  <span>{item.question}</span>
                </p>
                <p className={item.excerpt ? "a" : "a none"}>{item.excerpt || "无摘录"}</p>
                {item.reason && (
                  <p style={{ margin: "10px 0 0", fontSize: 12, color: "var(--ink-4)" }}>
                    判定理由：{item.reason}
                  </p>
                )}
                {!!item.citations?.length && (
                  <div className="cites">
                    {item.citations.slice(0, 5).map((cite, citeIndex) => (
                      <a
                        key={`${citeIndex}-${cite.url || cite.title}`}
                        href={cite.url || undefined}
                        target="_blank"
                        rel="noopener noreferrer"
                        title={cite.title || cite.url}
                      >
                        {cite.title || cite.url || "无标题"}
                      </a>
                    ))}
                  </div>
                )}
              </article>
            ))}
          </>
        )}

        {((isCompare && pairs.length > 3) || (!isCompare && evidence.length > 4)) && (
          <button className="quiet" onClick={() => setShowAllEvidence((value) => !value)}>
            {showAllEvidence ? "收起" : `展开全部 ${isCompare ? pairs.length : evidence.length} 条`}
          </button>
        )}
      </section>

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
