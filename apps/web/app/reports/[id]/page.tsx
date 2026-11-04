"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api } from "../../../lib/api";

const PLATFORM: Record<string, string> = {
  deepseek: "DeepSeek",
  kimi: "Kimi",
  doubao: "豆包",
  yuanbao: "元宝",
  qwen: "千问",
};

const TYPE_TEXT: Record<string, string> = {
  ugc: "用户内容",
  media: "媒体资讯",
  encyclopedia: "百科",
  brand: "品牌官方",
  commerce: "电商",
  directory: "企业名录",
  other: "其他",
};

type V2Platform = {
  name: string;
  answers: number;
  visibility: number;
  recommend: number;
  top1: number;
  top3: number;
  top5: number;
  source_share: number;
  avg_rank: number | null;
  sources: number;
  cites: number;
  source_top: Array<{ platform: string; count: number; ratio: number }>;
};

type V2Competitor = {
  brand: string;
  answers: number;
  visibility: number;
  recommend: number;
  source_share: number;
  top1: number;
  top3: number;
  top5: number;
  avg_rank: number | null;
  peer?: boolean | null;
  type?: string;
};

type V2SourcePlatform = {
  platform: string;
  type: string;
  count: number;
  target_ratio: number;
  competitors: Array<{ brand: string; count: number; ratio: number }>;
};

type Narrative = {
  overview: string;
  competition: { status: string; focus: string[] };
  platform: { best: string; eco: string; advice: string };
  source: { strength: string; opportunity: string };
  diagnosis: { challenge: string; opportunity: string };
  strategy: {
    short: string;
    mid: string;
    long: string;
    source_layout: string;
    moat: string;
    benchmark: string;
  };
};

type V2 = {
  answers: number;
  questions: number;
  metrics: {
    visibility: number;
    recommend: number;
    source_share: number;
    top1: number;
    top3: number;
    top5: number;
    answers: number;
  };
  overview: {
    answers: number;
    questions: number;
    platforms: number;
    competitors: number;
    sources: number;
    domains: number;
    integrity: number;
  };
  platforms: V2Platform[];
  dimensions: Array<{
    name: string;
    answers: number;
    visibility: number;
    recommend: number;
    source_share: number;
    top1: number;
    top3: number;
    top5: number;
    avg_rank: number | null;
    leaders: string[];
  }>;
  competitors: V2Competitor[];
  competitor_total: number;
  sources: Array<{ domain: string; platform: string; type: string; count: number; target_ratio: number }>;
  source_platforms: V2SourcePlatform[];
  source_total: number;
  top_competitors: string[];
  narrative: Narrative;
  labelled: boolean;
};

type Report = {
  id: string;
  template: string;
  detected_type: string;
  display_name: string;
  input_text: string;
  finished_at: string | null;
  summary: Record<string, unknown> & { v2?: V2; target?: { name?: string; display_name?: string } };
  queries: Array<{ text: string; cluster: string }>;
  can_retest: boolean;
};

function pct(value?: number | null) {
  if (value === null || value === undefined) return "—";
  return `${value.toFixed(1)}%`;
}

function Sect({
  no,
  title,
  lead,
  children,
}: {
  no: string;
  title: string;
  lead?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="rpt-sect">
      <div className="rpt-sect-head">
        <span className="rpt-sect-no">{no}</span>
        <h2 className="rpt-sect-title">{title}</h2>
        {lead && <span className="rpt-sect-lead">{lead}</span>}
      </div>
      {children}
    </section>
  );
}

function H3({ children }: { children: React.ReactNode }) {
  return <h3 className="rpt-h3">{children}</h3>;
}

/* 雷达图：六轴细线，只保留必要的刻度与轴标签 */
function Radar({ items }: { items: Array<{ label: string; value: number }> }) {
  const cx = 150;
  const cy = 150;
  const R = 96;
  const n = items.length;
  const angle = (index: number) => -Math.PI / 2 + (index * 2 * Math.PI) / n;
  const point = (index: number, radius: number) => {
    const a = angle(index);
    return [cx + Math.cos(a) * radius, cy + Math.sin(a) * radius];
  };
  const polygon = items
    .map((item, i) => point(i, (Math.max(0, Math.min(100, item.value)) / 100) * R).join(","))
    .join(" ");

  return (
    <svg viewBox="0 0 300 300" width="100%" height="288" role="img" aria-label="核心指标雷达图">
      {[0.25, 0.5, 0.75, 1].map((ratio) => (
        <polygon
          key={ratio}
          points={items.map((_, i) => point(i, R * ratio).join(",")).join(" ")}
          fill="none"
          stroke="rgba(180,255,210,0.12)"
          strokeWidth="1"
        />
      ))}
      {items.map((_, i) => {
        const [x, y] = point(i, R);
        return <line key={i} x1={cx} y1={cy} x2={x} y2={y} stroke="rgba(180,255,210,0.1)" strokeWidth="1" />;
      })}
      <polygon points={polygon} fill="rgba(47,190,106,0.16)" stroke="#2fbe6a" strokeWidth="1.4" />
      {items.map((item, i) => {
        const [x, y] = point(i, (Math.max(0, Math.min(100, item.value)) / 100) * R);
        return <circle key={i} cx={x} cy={y} r="2.6" fill="#5ee08f" />;
      })}
      {items.map((item, i) => {
        const [x, y] = point(i, R + 24);
        const anchor = Math.abs(x - cx) < 6 ? "middle" : x > cx ? "start" : "end";
        return (
          <text
            key={item.label}
            x={x}
            y={y}
            textAnchor={anchor}
            dominantBaseline="middle"
            fontSize="9.5"
            fill="rgba(168,196,182,0.9)"
            letterSpacing="0.04em"
          >
            {item.label}
            <tspan fill="#eaf5ee" fontFamily="var(--font-mono)" dx="4">
              {item.value.toFixed(0)}
            </tspan>
          </text>
        );
      })}
      <circle cx={cx} cy={cy} r="1.6" fill="rgba(180,255,210,0.5)" />
    </svg>
  );
}

const PIE_COLORS = ["#2fbe6a", "#5ee08f", "#b6f36a", "#1f7f4c", "#7fd6a4", "#3f6f57"];

function Donut({ data }: { data: Array<{ label: string; value: number }> }) {
  const total = data.reduce((sum, item) => sum + item.value, 0) || 1;
  const r = 62;
  const width = 16;
  const c = 2 * Math.PI * r;
  let offset = 0;

  return (
    <div className="rpt-chart">
      <svg viewBox="0 0 200 168" width="100%" height="168" role="img" aria-label="平台答案分布">
        <g transform="translate(84,84) rotate(-90)">
          <circle r={r} fill="none" stroke="rgba(180,255,210,0.08)" strokeWidth={width} />
          {data.map((item, index) => {
            const length = (item.value / total) * c;
            const dash = `${Math.max(length - 2, 0)} ${c - Math.max(length - 2, 0)}`;
            const node = (
              <circle
                key={item.label}
                r={r}
                fill="none"
                stroke={PIE_COLORS[index % PIE_COLORS.length]}
                strokeWidth={width}
                strokeDasharray={dash}
                strokeDashoffset={-offset}
              />
            );
            offset += length;
            return node;
          })}
        </g>
        <text x="84" y="82" textAnchor="middle" fontSize="20" fill="#eaf5ee" fontFamily="var(--font-mono)">
          {total}
        </text>
        <text x="84" y="98" textAnchor="middle" fontSize="8.5" fill="rgba(109,138,125,0.9)" letterSpacing="0.12em">
          ANSWERS
        </text>
      </svg>
      <div className="rpt-legend">
        {data.map((item, index) => (
          <span key={item.label}>
            <i style={{ background: PIE_COLORS[index % PIE_COLORS.length] }} />
            {item.label} {item.value}
          </span>
        ))}
      </div>
    </div>
  );
}

function HBars({ data, suffix = "" }: { data: Array<{ label: string; value: number; note?: string }>; suffix?: string }) {
  const max = Math.max(...data.map((item) => item.value), 1);
  return (
    <div className="rpt-chart" style={{ display: "grid", gap: 12 }}>
      {data.map((item) => (
        <div
          key={item.label}
          style={{ display: "grid", gridTemplateColumns: "96px 1fr 74px", gap: 12, alignItems: "center" }}
        >
          <span style={{ fontSize: 12, color: "var(--ink-2)" }}>{item.label}</span>
          <span style={{ height: 3, background: "var(--line)", borderRadius: 2, position: "relative" }}>
            <i
              style={{
                position: "absolute",
                inset: 0,
                width: `${(item.value / max) * 100}%`,
                background: "rgba(94,224,143,0.6)",
                borderRadius: 2,
                display: "block",
              }}
            />
          </span>
          <span className="mono" style={{ fontSize: 12, textAlign: "right", color: "var(--ink-2)" }}>
            {item.value}
            {suffix}
            {item.note && <span style={{ color: "var(--ink-4)", marginLeft: 6, fontSize: 11 }}>{item.note}</span>}
          </span>
        </div>
      ))}
    </div>
  );
}

/** 单个平台的信源柱状图：横轴是这个平台引用最多的信源，柱高是引用条数。 */
function SourceBars({ items, tone = "#2fbe6a" }: { items: Array<{ label: string; count: number }>; tone?: string }) {
  const width = 360;
  const height = 210;
  const pad = { left: 8, right: 8, top: 24, bottom: 56 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;
  const max = Math.max(1, ...items.map((item) => item.count));
  const step = innerW / Math.max(1, items.length);
  const barW = Math.min(26, step * 0.56);

  return (
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" height={height} role="img" aria-label="信源分布">
      <line
        x1={pad.left}
        y1={pad.top + innerH}
        x2={width - pad.right}
        y2={pad.top + innerH}
        stroke="rgba(180,255,210,0.22)"
        strokeWidth="1"
      />
      {items.map((item, index) => {
        const barH = (item.count / max) * innerH;
        const x = pad.left + index * step + (step - barW) / 2;
        const y = pad.top + innerH - barH;
        return (
          <g key={item.label}>
            <rect x={x} y={y} width={barW} height={Math.max(barH, 2)} rx="2" fill={tone} opacity={0.9} />
            <text
              x={x + barW / 2}
              y={y - 5}
              textAnchor="middle"
              fontSize="9"
              fill="rgba(234,245,238,0.85)"
              fontFamily="var(--font-mono)"
            >
              {item.count}
            </text>
            <text
              x={x + barW / 2}
              y={pad.top + innerH + 12}
              textAnchor="end"
              fontSize="9"
              fill="rgba(168,196,182,0.9)"
              transform={`rotate(-34 ${x + barW / 2} ${pad.top + innerH + 12})`}
            >
              {item.label.length > 6 ? `${item.label.slice(0, 6)}…` : item.label}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export default function ReportPage() {
  const params = useParams<{ id: string }>();
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState("");
  const [exporting, setExporting] = useState<"" | "pdf" | "md">("");
  const [exportError, setExportError] = useState("");

  useEffect(() => {
    api<Report>(`/api/reports/${params.id}`)
      .then(setReport)
      .catch((err) => setError(err.message));
  }, [params.id]);

  if (error) return <p className="hint">{error}</p>;
  if (!report) return <p className="loading">正在读取报告</p>;

  const v2 = report.summary.v2;
  const name = report.summary.target?.name || report.display_name || report.input_text;
  const kind = report.detected_type === "brand" ? "品牌" : "品类";

  /**
   * 服务端生成好文件再下载，不再走 window.print()。
   * 打印预览里还要用户自己选「另存为 PDF」，而且页眉页脚是浏览器的。
   */
  async function download(format: "pdf" | "md") {
    if (exporting) return;
    setExporting(format);
    setExportError("");
    try {
      const response = await fetch(`/api/reports/${params.id}/export.${format}`, {
        credentials: "include",
      });
      if (!response.ok) {
        const text = await response.text();
        let message = "导出失败，请稍后重试";
        try {
          message = JSON.parse(text)?.error?.message || message;
        } catch {
          /* 非 JSON 响应就用默认提示 */
        }
        throw new Error(message);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${name}-GEO诊断报告.${format}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "导出失败");
    } finally {
      setExporting("");
    }
  }

  if (!v2) {
    return (
      <div className="rpt">
        <div className="rpt-head">
          <h1 className="rpt-title">{name}-GEO 引擎诊断报告</h1>
          <p className="rpt-sub">基于多平台 AI 搜索引擎的{kind}表现分析</p>
        </div>
        <p className="hint">这份报告生成于旧版，没有新版报表所需的数据。重新检测一次即可看到完整报告。</p>
        <div className="row" style={{ marginTop: 16, justifyContent: "center" }}>
          <Link className="button ghost sm" href="/reports">
            返回列表
          </Link>
        </div>
      </div>
    );
  }

  const n = v2.narrative;
  const date = report.finished_at ? new Date(report.finished_at) : null;
  const dateText = date
    ? `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`
    : "—";

  const kpis = [
    { label: "可见度", value: v2.metrics.visibility, hint: "目标出现的答案占比" },
    { label: "推荐度", value: v2.metrics.recommend, hint: "进入推荐名单的占比" },
    { label: "信源占比", value: v2.metrics.source_share, hint: "目标相关引用占全部引用" },
    { label: "Top1 占比", value: v2.metrics.top1, hint: "目标排第 1 的答案占比" },
    { label: "Top3 占比", value: v2.metrics.top3, hint: "目标进前 3 的答案占比" },
    { label: "Top5 占比", value: v2.metrics.top5, hint: "目标进前 5 的答案占比" },
  ];

  const radarItems = [
    { label: "可见度", value: v2.metrics.visibility },
    { label: "推荐度", value: v2.metrics.recommend },
    { label: "信源占比", value: v2.metrics.source_share },
    { label: "Top1", value: v2.metrics.top1 },
    { label: "Top3", value: v2.metrics.top3 },
    { label: "Top5", value: v2.metrics.top5 },
  ];

  const compareRows = [
    {
      brand: name,
      visibility: v2.metrics.visibility,
      recommend: v2.metrics.recommend,
      source_share: v2.metrics.source_share,
      top1: v2.metrics.top1,
      top3: v2.metrics.top3,
      top5: v2.metrics.top5,
      isTarget: true,
    },
    ...v2.competitors.slice(0, 5).map((row) => ({
      brand: row.brand,
      visibility: row.visibility,
      recommend: row.recommend,
      source_share: row.source_share,
      top1: row.top1,
      top3: row.top3,
      top5: row.top5,
      isTarget: false,
    })),
  ];

  const platformAnswers = v2.platforms.map((row) => ({
    label: PLATFORM[row.name] || row.name,
    value: row.answers,
  }));


  // 问题列表按维度分组，顺序按维度首次出现的先后，不另排序——和采样时的组织一致。
  const questionGroups: Array<{ cluster: string; items: string[] }> = [];
  report.queries.forEach((item) => {
    const key = item.cluster || "未分类";
    const found = questionGroups.find((group) => group.cluster === key);
    if (found) found.items.push(item.text);
    else questionGroups.push({ cluster: key, items: [item.text] });
  });

  // 长尾桶通常是上百条引用，混进图里会把具体平台压成一条线，图上只看有名有姓的信源。
  const LONG_TAIL = new Set(["其他站点", "长尾站点"]);
  const sourceCharts = v2.platforms.map((row, index) => ({
    name: PLATFORM[row.name] || row.name,
    tone: ["#2fbe6a", "#5ee08f", "#b6f36a", "#1f7f4c", "#7fd6a4"][index % 5],
    items: (row.source_top || [])
      .filter((item) => !LONG_TAIL.has(item.platform))
      .slice(0, 8)
      .map((item) => ({ label: item.platform, count: item.count })),
  }));

  const bestPlatform = v2.platforms[0];
  const worstPlatform = v2.platforms[v2.platforms.length - 1];
  const maxDimension = Math.max(...v2.dimensions.map((item) => item.visibility), 0);
  const targetHead = name.length > 8 ? `${name.slice(0, 8)}…` : name;

  return (
    <div className="rpt">
      <div className="row no-print" style={{ justifyContent: "flex-end", marginBottom: 4, gap: 8 }}>
        {exportError && (
          <span className="hint" style={{ marginRight: "auto", marginBottom: 0 }}>
            {exportError}
          </span>
        )}
        <button className="ghost sm" disabled={!!exporting} onClick={() => download("pdf")}>
          {exporting === "pdf" ? "正在生成…" : "下载 PDF"}
        </button>
        <button className="ghost sm" disabled={!!exporting} onClick={() => download("md")}>
          {exporting === "md" ? "正在生成…" : "下载 Markdown"}
        </button>
      </div>

      <div className="rpt-head">
        <h1 className="rpt-title">{name}-GEO 引擎诊断报告</h1>
        <p className="rpt-sub">基于多平台 AI 搜索引擎的{kind}表现分析</p>
        <div className="rpt-meta">
          <span>
            报告日期<b>{dateText}</b>
          </span>
          <span>
            诊断机构<b>i2mago GEO 实验室</b>
          </span>
          <span>
            数据量<b>{v2.overview.answers} 条回答 / {v2.overview.sources} 条信源</b>
          </span>
        </div>
      </div>

      {/* 01 */}
      <Sect no="01" title="分析说明" lead={`${v2.overview.platforms} 个平台 · ${v2.overview.questions} 个问题`}>
        <H3>报告概述</H3>
        <p style={{ fontSize: 13.5, lineHeight: 1.95, color: "var(--ink-2)", margin: 0, maxWidth: "78ch" }}>
          本报告基于{name}在 {v2.overview.platforms} 个主流 AI 搜索平台（
          {v2.platforms.map((row) => PLATFORM[row.name] || row.name).join("、")}）的表现数据，通过{" "}
          {v2.overview.questions} 个问题的采集，获得 {v2.overview.answers} 条 AI 回答数据，覆盖{" "}
          {v2.overview.domains} 个信源站点，分析其在 AI 搜索生态中的{kind}表现与竞争位置。
        </p>

        <H3>数据概况</H3>
        <table>
          <thead>
            <tr>
              <th style={{ width: "24%" }}>指标类型</th>
              <th className="num" style={{ width: "16%" }}>
                数值
              </th>
              <th>说明</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>数据总量</td>
              <td className="num">{v2.overview.answers} 条</td>
              <td className="dim">AI 回答总数</td>
            </tr>
            <tr>
              <td>关键词数量</td>
              <td className="num">{v2.overview.questions} 个</td>
              <td className="dim">覆盖各维度的检测问题</td>
            </tr>
            <tr>
              <td>AI 平台数量</td>
              <td className="num">{v2.overview.platforms} 个</td>
              <td className="dim">{v2.platforms.map((row) => PLATFORM[row.name] || row.name).join("、")}</td>
            </tr>
            <tr>
              <td>核心竞品数量</td>
              <td className="num">{v2.competitor_total} 个</td>
              <td className="dim">AI 答案中出现过的同行业品牌</td>
            </tr>
            <tr>
              <td>信源数量</td>
              <td className="num">{v2.overview.sources} 个</td>
              <td className="dim">去重后的引用链接，分布在 {v2.overview.domains} 个站点</td>
            </tr>
            <tr>
              <td>数据完整性</td>
              <td className="num">{pct(v2.overview.integrity)}</td>
              <td className="dim">有效答案 ÷ 计划答案</td>
            </tr>
          </tbody>
        </table>

        <H3>核心指标定义</H3>
        <table>
          <thead>
            <tr>
              <th style={{ width: "20%" }}>指标名称</th>
              <th>定义说明</th>
              <th style={{ width: "30%" }}>计算方式</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>可见度</td>
              <td>目标出现在多少条 AI 回答中</td>
              <td className="dim">提及目标的答案数 ÷ 有效答案数</td>
            </tr>
            <tr>
              <td>推荐度</td>
              <td>目标进入可排序推荐名单、并给出明确位次的比例</td>
              <td className="dim">带位次的答案数 ÷ 有效答案数</td>
            </tr>
            <tr>
              <td>信源占比</td>
              <td>目标相关引用在全部引用中的比例</td>
              <td className="dim">目标相关引用数 ÷ 总引用数</td>
            </tr>
            <tr>
              <td>Top1 / Top3 / Top5 占比</td>
              <td>目标排在相应位次的答案比例</td>
              <td className="dim">目标进该位次的答案数 ÷ 有效答案数</td>
            </tr>
            <tr>
              <td>AI 回答数</td>
              <td>各平台成功返回的答案总数</td>
              <td className="dim">直接统计</td>
            </tr>
          </tbody>
        </table>

        <H3>问题列表</H3>
        <p className="muted" style={{ fontSize: 11.5, marginTop: -4, marginBottom: 16 }}>
          按维度分组，共 {report.queries.length} 条。每次采样都用这些问题原样提问，检索词由平台自己规划。
        </p>
        <div className="rpt-grid" style={{ gap: 24 }}>
          {questionGroups.map((group) => (
            <div key={group.cluster}>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "baseline",
                  paddingBottom: 7,
                  borderBottom: "1px solid var(--line-2)",
                }}
              >
                <span style={{ fontSize: 12.5, fontWeight: 550, color: "var(--ink)" }}>{group.cluster}</span>
                <span className="mono" style={{ fontSize: 11, color: "var(--ink-4)" }}>
                  {group.items.length} 条
                </span>
              </div>
              <ol
                style={{
                  margin: "10px 0 0",
                  paddingLeft: 18,
                  fontSize: 12.5,
                  lineHeight: 1.95,
                  color: "var(--ink-2)",
                }}
              >
                {group.items.map((text, index) => (
                  <li key={index}>{text}</li>
                ))}
              </ol>
            </div>
          ))}
        </div>
        {!questionGroups.length && <p className="muted">这次检测没有留下问题集。</p>}
      </Sect>

      {/* 02 */}
      <Sect no="02" title="数据总览" lead={`${v2.answers} 条回答`}>
        <div className="rpt-kpis">
          {kpis.map((item) => (
            <div className="rpt-kpi" key={item.label}>
              <span className="rpt-kpi-label">{item.label}</span>
              <span className="rpt-kpi-num">
                {item.value.toFixed(1)}
                <i>%</i>
              </span>
              <span className="rpt-kpi-hint">{item.hint}</span>
            </div>
          ))}
        </div>

        <div className="rpt-grid" style={{ marginTop: 28 }}>
          <div>
            <H3>六大核心指标</H3>
            <Radar items={radarItems} />
          </div>
          <div>
            <H3>分维度表现</H3>
            <HBars
              data={v2.dimensions.map((row) => ({
                label: row.name,
                value: Number(row.visibility.toFixed(1)),
                note: `${row.answers} 条`,
              }))}
              suffix="%"
            />
            <p className="muted" style={{ fontSize: 11.5, marginTop: 12 }}>
              条长为可见度，右侧灰色为该维度答案数。
            </p>
          </div>
        </div>

        <H3>AI 平台详细表现</H3>
        <table>
          <thead>
            <tr>
              <th>平台</th>
              <th className="num">可见度</th>
              <th className="num">推荐度</th>
              <th className="num">信源量占比</th>
              <th className="num">Top1</th>
              <th className="num">Top3</th>
              <th className="num">Top5</th>
            </tr>
          </thead>
          <tbody>
            {v2.platforms.map((row) => (
              <tr key={row.name}>
                <td style={{ color: "var(--ink)" }}>{PLATFORM[row.name] || row.name}</td>
                <td className="num">{pct(row.visibility)}</td>
                <td className="num">{pct(row.recommend)}</td>
                <td className="num">{pct(row.source_share)}</td>
                <td className="num">{pct(row.top1)}</td>
                <td className="num">{pct(row.top3)}</td>
                <td className="num">{pct(row.top5)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted" style={{ fontSize: 11.5, marginTop: 10 }}>
          信源量占比 = 该平台答案引用的条目数 ÷ 全部引用数，反映它检索的密度。
        </p>
      </Sect>

      {/* 03 */}
      <Sect no="03" title="竞品分析" lead={`共 ${v2.competitor_total} 个品牌被提及`}>
        <H3>{name} 与核心竞品对比</H3>
        <table>
          <thead>
            <tr>
              <th style={{ width: "18%" }}>品牌</th>
              <th style={{ width: "26%" }}>可见度</th>
              <th className="num">推荐度</th>
              <th className="num">信源占比</th>
              <th className="num">Top1</th>
              <th className="num">Top3</th>
              <th className="num">Top5</th>
            </tr>
          </thead>
          <tbody>
            {compareRows.map((row) => (
              <tr key={row.brand}>
                <td style={{ color: row.isTarget ? "var(--brand)" : "var(--ink-2)", fontWeight: row.isTarget ? 600 : 400 }}>
                  {row.brand}
                  {row.isTarget && (
                    <span className="dim" style={{ marginLeft: 6, fontSize: 11 }}>
                      检测对象
                    </span>
                  )}
                </td>
                <td>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 10, width: "100%" }}>
                    <span style={{ flex: 1, height: 3, background: "var(--line)", borderRadius: 2, position: "relative" }}>
                      <i
                        style={{
                          position: "absolute",
                          inset: 0,
                          width: `${Math.min(row.visibility, 100)}%`,
                          background: row.isTarget ? "var(--brand)" : "rgba(168,196,182,0.5)",
                          borderRadius: 2,
                        }}
                      />
                    </span>
                    <span className="mono" style={{ fontSize: 12, width: 52, textAlign: "right" }}>
                      {pct(row.visibility)}
                    </span>
                  </span>
                </td>
                <td className="num">{pct(row.recommend)}</td>
                <td className="num">{pct(row.source_share)}</td>
                <td className="num">{pct(row.top1)}</td>
                <td className="num">{pct(row.top3)}</td>
                <td className="num">{pct(row.top5)}</td>
              </tr>
            ))}
          </tbody>
        </table>

        <H3>竞争分析洞察</H3>
        <div className="rpt-note">
          <strong>竞争现状　</strong>
          {n.competition.status}
          <ol>
            {n.competition.focus?.map((item, index) => (
              <li key={index}>{item}</li>
            ))}
          </ol>
        </div>
      </Sect>

      {/* 04 */}
      <Sect
        no="04"
        title="平台分析"
        lead={`最佳表现：${bestPlatform ? PLATFORM[bestPlatform.name] || bestPlatform.name : "—"}`}
      >
        <H3>各平台详细表现</H3>
        <table>
          <thead>
            <tr>
              <th>平台</th>
              <th className="num">AI 回答数</th>
              <th className="num">可见度</th>
              <th className="num">推荐度</th>
              <th className="num">Top1 占比</th>
            </tr>
          </thead>
          <tbody>
            {v2.platforms.map((row) => (
              <tr key={row.name}>
                <td style={{ color: "var(--ink)" }}>{PLATFORM[row.name] || row.name}</td>
                <td className="num">{row.answers}</td>
                <td className="num">{pct(row.visibility)}</td>
                <td className="num">{pct(row.recommend)}</td>
                <td className="num">{pct(row.top1)}</td>
              </tr>
            ))}
          </tbody>
        </table>

        <div className="rpt-grid" style={{ marginTop: 26 }}>
          <div>
            <H3>平台数据分布</H3>
            <Donut data={platformAnswers} />
          </div>
          <div>
            <H3>平台生态分析</H3>
            <p style={{ margin: 0, fontSize: 13, lineHeight: 1.9, color: "var(--ink-2)" }}>{n.platform.eco}</p>
            <div className="rpt-note" style={{ marginTop: 14 }}>
              <strong>表现分析　</strong>
              最佳平台 <b style={{ color: "var(--brand)" }}>{n.platform.best}</b>
              {worstPlatform && (
                <>
                  ；最弱平台{" "}
                  <b style={{ color: "var(--warn)" }}>{PLATFORM[worstPlatform.name] || worstPlatform.name}</b>
                  （可见度 {pct(worstPlatform.visibility)}）
                </>
              )}
              。<br />
              <strong>优化建议　</strong>
              {n.platform.advice}
            </div>
          </div>
        </div>

      </Sect>

      {/* 05 */}
      <Sect no="05" title="多维分析" lead={`${v2.dimensions.length} 个维度`}>
        <p className="muted" style={{ fontSize: 11.5, marginTop: -4, marginBottom: 16 }}>
          按问题维度拆开看：同一套核心指标在不同维度上的落差，就是内容供给的缺口所在。
          {kind === "品牌" ? "品牌检测看区域榜单、行业实力、业务匹配三个维度。" : "品类检测看购物推荐、场景方案、问题解决、品类认知、产品使用五个维度。"}
        </p>

        <H3>各维度核心指标</H3>
        <table>
          <thead>
            <tr>
              <th style={{ width: "20%" }}>维度</th>
              <th className="num">答案数</th>
              <th className="num">可见度</th>
              <th className="num">推荐度</th>
              <th className="num">信源占比</th>
              <th className="num">Top1</th>
              <th className="num">Top3</th>
              <th className="num">Top5</th>
            </tr>
          </thead>
          <tbody>
            {v2.dimensions.map((row) => (
              <tr key={row.name}>
                <td style={{ color: "var(--ink)", fontWeight: 550 }}>{row.name}</td>
                <td className="num">{row.answers}</td>
                <td className="num" style={{ color: row.visibility > 0 ? "var(--ink)" : "var(--warn)" }}>
                  {pct(row.visibility)}
                </td>
                <td className="num">{pct(row.recommend)}</td>
                <td className="num">{pct(row.source_share)}</td>
                <td className="num">{pct(row.top1)}</td>
                <td className="num">{pct(row.top3)}</td>
                <td className="num">{pct(row.top5)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted" style={{ fontSize: 11.5, marginTop: 10 }}>
          可见度 0 的维度标红：这一维度里 AI 一次都没提到目标，属于纯缺口。
        </p>

        <H3>维度洞察</H3>
        <div style={{ display: "grid", gap: 10 }}>
          {v2.dimensions.map((row) => (
            <div key={row.name} style={{ borderLeft: "2px solid var(--line-3)", paddingLeft: 12 }}>
              <span style={{ fontSize: 12.5, fontWeight: 550, color: "var(--ink)" }}>{row.name}</span>
              <span style={{ fontSize: 12.5, color: "var(--ink-2)", marginLeft: 10, lineHeight: 1.8 }}>
                共 {row.answers} 条答案，可见度 {pct(row.visibility)}、推荐度 {pct(row.recommend)}、Top3 {pct(row.top3)}
                {row.avg_rank ? `（平均位次 ${row.avg_rank}）` : ""}。
                {row.visibility >= 60
                  ? "这一维度已经能稳定被提及，重点是守住位次。"
                  : row.visibility > 0
                    ? `离基准 60% 还差 ${Math.max(0, 60 - row.visibility).toFixed(1)} 个百分点，属于可争取的缺口。`
                    : "AI 在这个维度完全没提到目标，属于要先补内容供给的硬缺口。"}
                {!!row.leaders?.length && ` 目前占位的是 ${row.leaders.join("、")}。`}
              </span>
            </div>
          ))}
        </div>
      </Sect>

      {/* 06 */}
      <Sect no="06" title="信源分布" lead={`${v2.overview.domains} 个站点 · ${v2.overview.sources} 条引用`}>
        <H3>Top 10 信源平台</H3>
        <table>
          <thead>
            <tr>
              <th>信源平台</th>
              <th>类型</th>
              <th className="num">总信源数</th>
              <th className="num">{targetHead} 占比</th>
              {v2.top_competitors.slice(0, 5).map((brand) => (
                <th className="num" key={brand}>
                  {brand.length > 6 ? `${brand.slice(0, 6)}…` : brand}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {v2.source_platforms.slice(0, 10).map((row) => (
              <tr key={row.platform}>
                <td style={{ color: "var(--ink)" }}>{row.platform}</td>
                <td className="dim">{TYPE_TEXT[row.type] || row.type}</td>
                <td className="num">{row.count}</td>
                <td className="num" style={{ color: row.target_ratio > 0 ? "var(--brand)" : "var(--ink-4)" }}>
                  {pct(row.target_ratio)}
                </td>
                {v2.top_competitors.slice(0, 5).map((brand) => {
                  const hit = row.competitors.find((item) => item.brand === brand);
                  return (
                    <td className="num" key={brand} style={{ color: hit ? "var(--ink-2)" : "var(--ink-4)" }}>
                      {hit ? pct(hit.ratio) : "—"}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted" style={{ fontSize: 11.5, marginTop: 10 }}>
          占比 = 该平台的引用中，出现在「提及该品牌答案」里的比例。目标占比为 0，说明这个平台一次都没引用到与{name}相关的内容。
        </p>

        <H3>各平台信源分布</H3>
        <p className="muted" style={{ fontSize: 11.5, marginTop: -4, marginBottom: 14 }}>
          每个 AI 平台单独一张：横轴是它引用最多的信源平台（不含长尾站点），柱高是引用条数。
        </p>
        <div className="rpt-grid">
          {sourceCharts.map((chart) => (
            <div key={chart.name}>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "baseline",
                  paddingBottom: 6,
                  borderBottom: "1px solid var(--line-2)",
                  marginBottom: 6,
                }}
              >
                <span style={{ fontSize: 12.5, color: "var(--ink)", fontWeight: 550 }}>{chart.name}</span>
                <span className="mono" style={{ fontSize: 11, color: "var(--ink-4)" }}>
                  {chart.items.reduce((sum, item) => sum + item.count, 0)} 条引用
                </span>
              </div>
              {chart.items.length ? (
                <SourceBars items={chart.items} tone={chart.tone} />
              ) : (
                <span className="dim" style={{ fontSize: 12 }}>
                  这个平台没有可用的引用数据。
                </span>
              )}
            </div>
          ))}
        </div>

        <H3>信源分析洞察</H3>
        <div className="rpt-note">
          <strong>优势信源　</strong>
          {n.source.strength}
        </div>
        <div className="rpt-note">
          <strong>信源机会　</strong>
          {n.source.opportunity}
        </div>
      </Sect>

      {/* 06 */}
      <Sect no="07" title="策略建议" lead={v2.labelled ? "由模型基于数据生成" : "规则兜底，仅供参考"}>
        <H3>核心问题诊断</H3>
        <div className="rpt-grid">
          <div className="rpt-note" style={{ margin: 0 }}>
            <strong>关键挑战　</strong>
            {n.diagnosis.challenge}
          </div>
          <div className="rpt-note" style={{ margin: 0 }}>
            <strong>机会点　</strong>
            {n.diagnosis.opportunity}
          </div>
        </div>

        <H3>整体优化策略</H3>
        <div className="rpt-phases">
          <div className="rpt-phase">
            <span>短期 · 1 个月内</span>
            <p>{n.strategy.short}</p>
          </div>
          <div className="rpt-phase">
            <span>中期 · 1–3 个月</span>
            <p>{n.strategy.mid}</p>
          </div>
          <div className="rpt-phase">
            <span>长期 · 3–6 个月</span>
            <p>{n.strategy.long}</p>
          </div>
        </div>

        <div className="rpt-grid" style={{ marginTop: 20 }}>
          <div className="rpt-note" style={{ margin: 0 }}>
            <strong>信源布局　</strong>
            {n.strategy.source_layout}
          </div>
          <div className="rpt-note" style={{ margin: 0 }}>
            <strong>竞争壁垒　</strong>
            {n.strategy.moat}
          </div>
        </div>
        <div className="rpt-note">
          <strong>标杆地位　</strong>
          {n.strategy.benchmark}
        </div>
      </Sect>

    </div>
  );
}
