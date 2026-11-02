"use client";

import { useEffect, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { api } from "../../../lib/api";

type QueryItem = { cluster: string; text: string; search_terms?: string[] };
type Cognition = {
  category: string;
  parent_category: string;
  category_aliases: string[];
  banned: string[];
  assumptions: string[];
  evidence: Array<{ text: string }>;
};
type Progress = {
  id: string;
  status: string;
  kind: string;
  detected_type: string;
  display_name: string;
  input_text: string;
  conflict_reason: string;
  error_code: string;
  error_message: string;
  report_id?: string | null;
  providers: Record<string, { done: number; failed: number; total: number }>;
  cognition?: Cognition;
  queries?: QueryItem[];
  eta_seconds?: number | null;
  elapsed_seconds?: number;
};

const STAGES = ["意图识别", "建立认知", "关键词构建", "多平台采样", "生成报告"];

const PLATFORM: Record<string, string> = {
  deepseek: "DeepSeek",
  kimi: "Kimi",
  doubao: "豆包",
  yuanbao: "元宝",
  qwen: "千问",
};

type Branch = {
  title: string;
  lines?: string[];
  items?: string[];
  action?: "confirm" | "report" | "retry";
  progress?: { done: number; total: number; failed: number };
};

function stageIndex(data: Progress) {
  const marker = data.status === "failed" ? data.error_code : data.status;
  if (marker === "running_cognition") return 1;
  if (marker === "running_queries") return 2;
  if (marker === "running_sampling") return 3;
  if (
    marker === "running_stats" ||
    marker === "running_report" ||
    data.status === "completed" ||
    data.status === "partial"
  )
    return 4;
  return 0;
}

export default function DetectPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const railRef = useRef<HTMLDivElement>(null);
  const [data, setData] = useState<Progress | null>(null);
  const [error, setError] = useState("");
  const [metrics, setMetrics] = useState({ step: 160, center: 320 });
  const [picked, setPicked] = useState<number | null>(null);
  const live = data ? stageIndex(data) : 0;
  // 展示用的步骤落后于真实状态：后端一步可能只花几秒，2 秒轮询一次就会直接跳过去，
  // 右边的结果还没看清就换了。这里一次只推进一格，每格至少停 MIN_DWELL。
  const [shown, setShown] = useState(0);
  const shownAt = useRef(Date.now());
  const settled = useRef(false);

  useEffect(() => {
    if (!data) return;
    // 第一次拿到数据（含打开一份已完成的任务）直接落到当前步，不要让历史任务
    // 进来还要把五个步骤重放一遍。
    if (!settled.current) {
      settled.current = true;
      setShown(stageIndex(data));
      shownAt.current = Date.now();
      return;
    }
    if (live <= shown) return;
    const MIN_DWELL = 2600;
    const wait = Math.max(0, MIN_DWELL - (Date.now() - shownAt.current));
    const timer = setTimeout(() => {
      setShown((prev) => Math.min(live, prev + 1));
      shownAt.current = Date.now();
    }, wait);
    return () => clearTimeout(timer);
  }, [data, live, shown]);

  useEffect(() => {
    setPicked(null);
  }, [shown]);

  useEffect(() => {
    const rail = railRef.current;
    if (!rail) return;
    const measure = () => {
      const height = rail.clientHeight || 1;
      // 五步都留在轨道里，当前步居中，已完成的步仍能点到。
      // 除以 10 而不是 9，给上下各留半格，避免边缘被遮罩吃掉。
      setMetrics({ step: Math.round(height / 10), center: height / 2 });
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(rail);
    return () => observer.disconnect();
  }, [data]);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    async function load() {
      try {
        const next = await api<Progress>(`/api/detections/${params.id}`);
        if (stopped) return;
        setData(next);
        if (
          !["completed", "partial", "failed", "cancelled", "awaiting_confirmation"].includes(next.status)
        ) {
          timer = setTimeout(load, 2000);
        }
      } catch (err) {
        if (!stopped) setError(err instanceof Error ? err.message : "进度读取失败");
      }
    }
    load();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [params.id]);

  async function choose(detected_type: string) {
    await api(`/api/detections/${params.id}/confirm-type`, {
      method: "POST",
      body: JSON.stringify({ detected_type }),
    });
    location.reload();
  }

  async function retry() {
    await api(`/api/detections/${params.id}/retry`, { method: "POST" });
    location.reload();
  }

  if (!data) {
    return error ? <p className="hint">{error}</p> : <p className="loading">正在读取进度</p>;
  }

  const view = picked === null ? shown : picked;
  // 当前查看的步骤上下居中。进度向前时跟着滚，也可以点已完成的步骤回头看。
  const offset = metrics.center - view * metrics.step - metrics.step / 2;
  const finished = ["completed", "partial", "failed", "cancelled"].includes(data.status);
  const waiting = data.status === "awaiting_confirmation";
  const running = !finished && !waiting && shown === live;
  const eta = data.eta_seconds ?? null;

  function openStage(stage: number) {
    if (stage > shown) return;
    setPicked(stage === shown ? null : stage);
  }

  return (
    <div className="detect-screen">
      <div className="detect-rail">
        <div className="stage-window" ref={railRef} aria-label="检测阶段">
          <div className="stage-track" style={{ transform: `translateY(${offset}px)` }}>
            {STAGES.map((label, stage) => {
              const viewing = stage === view;
              const reachable = stage <= shown;
              return (
                <button
                  key={label}
                  type="button"
                  className={viewing ? "stage-item active" : reachable ? "stage-item done" : "stage-item"}
                  style={{ height: metrics.step }}
                  disabled={!reachable}
                  onClick={() => openStage(stage)}
                >
                  <span className="num">
                    {String(stage + 1).padStart(2, "0")}
                    {reachable && stage < shown ? " ✓" : ""}
                  </span>
                  {label}
                </button>
              );
            })}
          </div>
        </div>
        <EtaPanel eta={eta} elapsed={data.elapsed_seconds ?? 0} finished={finished} waiting={waiting} />
      </div>
      <MindCanvas
        key={STAGES[view]}
        caption={view === shown ? data.display_name || data.input_text || "" : `回看 · ${STAGES[view]}`}
        running={running && view === shown}
        branches={branchesFor(data, view, shown)}
        onChoose={choose}
        onRetry={retry}
        onOpen={() => data.report_id && router.push(`/reports/${data.report_id}`)}
      />
    </div>
  );
}

function formatDuration(total: number) {
  const seconds = Math.max(0, Math.round(total));
  if (seconds < 60) return `${seconds} 秒`;
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  if (minutes < 60) return rest ? `${minutes} 分 ${rest} 秒` : `${minutes} 分`;
  const hours = Math.floor(minutes / 60);
  return `${hours} 小时 ${minutes % 60} 分`;
}

function EtaPanel({
  eta,
  elapsed,
  finished,
  waiting,
}: {
  eta: number | null;
  elapsed: number;
  finished: boolean;
  waiting: boolean;
}) {
  const total = eta === null ? null : elapsed + eta;
  const ratio = total && total > 0 ? Math.min(100, (elapsed / total) * 100) : 0;
  return (
    <div className="stage-eta">
      <p className="stage-eta-label">
        {finished ? "本次检测" : waiting ? "等待确认" : "预计完成"}
      </p>
      <p className="stage-eta-value">
        {finished ? "已结束" : waiting ? "暂停中" : eta === null ? "估算中" : formatDuration(eta)}
      </p>
      {!finished && !waiting && (
        <div className="stage-eta-bar" aria-hidden="true">
          <i style={{ width: `${ratio}%` }} />
        </div>
      )}
      <p className="stage-eta-sub">
        已用 {formatDuration(elapsed)}
        {!finished && !waiting && eta !== null ? ` · 共约 ${formatDuration(elapsed + eta)}` : ""}
      </p>
    </div>
  );
}

function MindCanvas({
  caption,
  branches,
  running,
  onChoose,
  onRetry,
  onOpen,
}: {
  caption: string;
  branches: Branch[];
  running: boolean;
  onChoose: (type: string) => void;
  onRetry: () => void;
  onOpen: () => void;
}) {
  const canvasRef = useRef<HTMLDivElement>(null);
  const [wires, setWires] = useState<string[]>([]);
  const [canvasSize, setCanvasSize] = useState({ width: 0, height: 0 });

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    let centered = false;
    const measure = () => {
      const column = canvas.querySelector<HTMLElement>(".map-column");
      if (!centered && column && column.offsetHeight > 0) {
        centered = true;
        const desired = Math.max(0, column.offsetTop + column.offsetHeight / 2 - canvas.clientHeight / 2);
        if (Math.abs(canvas.scrollTop - desired) > 1) canvas.scrollTop = desired;
      }
      const bounds = canvas.getBoundingClientRect();
      const originY = canvas.scrollTop + canvas.clientHeight / 2;
      // 连线从左侧光核的圆心出发，而不是画布最左边缘。
      const originX = 17;
      const cards = Array.from(canvas.querySelectorAll<HTMLElement>(".map-node"));
      const next = cards.map((card) => {
        const rect = card.getBoundingClientRect();
        const x = rect.left - bounds.left + canvas.scrollLeft;
        const y = rect.top - bounds.top + canvas.scrollTop + rect.height / 2;
        return bend(originX, originY, x, y);
      });
      setWires(next);
      setCanvasSize({
        width: canvas.clientWidth,
        height: Math.max(canvas.scrollHeight, canvas.clientHeight),
      });
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(canvas);
    canvas.querySelectorAll(".map-node").forEach((card) => observer.observe(card));
    canvas.addEventListener("scroll", measure);
    return () => {
      observer.disconnect();
      canvas.removeEventListener("scroll", measure);
    };
  }, [branches]);

  return (
    <div className="map-canvas" ref={canvasRef}>
      {(caption || running) && (
        <p className="map-caption">
          {caption}
          {running && <span style={{ color: "var(--ink-4)", marginLeft: 10 }}>进行中</span>}
        </p>
      )}
      <div className="map-root" aria-hidden="true" />
      {canvasSize.width > 0 && (
        <svg className="map-svg" width={canvasSize.width} height={canvasSize.height}>
          {wires.map((d, order) => (
            <g key={branches[order]?.title || order}>
              <path d={d} className="map-wire" />
              <path d={d} className="map-current" style={{ animationDelay: `${order * 0.16}s` }} />
              <circle r="2.8" fill="#b6f36a" opacity="0.9">
                <animateMotion
                  dur="1.9s"
                  repeatCount="indefinite"
                  begin={`${order * 0.16}s`}
                  path={d}
                />
              </circle>
            </g>
          ))}
        </svg>
      )}
      <div className="map-column">
        {branches.map((branch, order) => (
          <article
            className="map-node"
            key={`${order}-${branch.title}`}
            style={{ animationDelay: `${order * 60}ms` }}
          >
            <strong>{branch.title}</strong>
            {branch.lines?.map((line, lineIndex) => (
              <p key={`${order}-line-${lineIndex}`}>{line}</p>
            ))}
            {branch.progress && (
              <div
                style={{
                  width: "100%",
                  marginTop: 10,
                  height: 3,
                  borderRadius: 999,
                  background: "rgba(180,255,210,0.1)",
                  overflow: "hidden",
                }}
              >
                <i
                  style={{
                    display: "block",
                    height: "100%",
                    width: `${
                      branch.progress.total
                        ? Math.min(100, (branch.progress.done / branch.progress.total) * 100)
                        : 0
                    }%`,
                    background: "linear-gradient(90deg, var(--brand-deep), var(--brand))",
                    boxShadow: "0 0 10px rgba(47,190,106,0.7)",
                    transition: "width 700ms cubic-bezier(0.22,1,0.36,1)",
                  }}
                />
              </div>
            )}
            {branch.items && branch.items.length > 0 && (
              <ul>
                {branch.items.map((item, itemIndex) => (
                  <li key={`${order}-item-${itemIndex}`}>{item}</li>
                ))}
              </ul>
            )}
            {branch.action === "confirm" && (
              <div className="row">
                <button onClick={() => onChoose("brand")}>按品牌检测</button>
                <button className="ghost" onClick={() => onChoose("category")}>
                  按品类检测
                </button>
              </div>
            )}
            {branch.action === "report" && (
              <div className="row">
                <button onClick={onOpen}>查看报告</button>
              </div>
            )}
            {branch.action === "retry" && (
              <div className="row">
                <button onClick={onRetry}>重试这一步</button>
              </div>
            )}
          </article>
        ))}
      </div>
    </div>
  );
}

function bend(x0: number, y0: number, x1: number, y1: number) {
  const pull = Math.max(72, (x1 - x0) * 0.45);
  return `M ${x0} ${y0} C ${x0 + pull} ${y0}, ${x1 - pull} ${y1}, ${x1} ${y1}`;
}

function branchesFor(data: Progress, index: number, live: number): Branch[] {
  const cognition = data.cognition;
  if (data.status === "failed" && index === live) {
    return [
      {
        title: STAGES[index],
        lines: [data.error_message || "这一步没有完成"],
        action: "retry" as const,
      },
    ];
  }
  if (data.status === "cancelled" && index === live) {
    return [{ title: "已取消", lines: ["检测已取消，冻结的次数已退回"] }];
  }
  if (index === 0) {
    const kind =
      data.detected_type === "brand"
        ? "品牌检测"
        : data.detected_type === "category"
        ? "品类检测"
        : "正在判断";
    const input = data.input_text || "正在读取输入";
    if (data.status === "awaiting_confirmation" && index === live) {
      return [
        { title: "输入", lines: [input] },
        {
          title: "识别结果",
          lines: [data.conflict_reason || "规则和模型判断不一致", `当前初判：${kind}`],
          action: "confirm" as const,
        },
      ];
    }
    return [
      { title: "输入", lines: [input] },
      { title: "识别结果", lines: [data.status === "queued" ? "正在排队识别" : kind] },
    ];
  }
  if (index === 1) {
    if (!cognition?.category)
      return [{ title: "正在建立认知", lines: ["正在阅读官网与公开资料，整理行业、主营与禁用词"] }];
    return [
      { title: "具体品类", lines: [cognition.category] },
      cognition.parent_category ? { title: "上位品类", lines: [cognition.parent_category] } : null,
      cognition.category_aliases.length ? { title: "同义叫法", items: cognition.category_aliases } : null,
      cognition.banned.length ? { title: "禁用品牌", items: cognition.banned } : null,
      cognition.assumptions.length ? { title: "保守推断", items: cognition.assumptions } : null,
      cognition.evidence.length
        ? { title: "已看到的材料", items: cognition.evidence.map((item) => item.text) }
        : null,
    ].filter(Boolean) as Branch[];
  }
  if (index === 2) {
    const queries = data.queries || [];
    if (!queries.length) return [{ title: "正在构建关键词", lines: ["按维度写不带品牌名的问法，一条问题就是一次真实提问"] }];
    const groups = new Map<string, string[]>();
    for (const query of queries) {
      const bucket = groups.get(query.cluster) || [];
      // 一条问题就是一个检索单元，检索词由平台模型自己规划，这里不再列变体。
      bucket.push(query.text);
      groups.set(query.cluster, bucket);
    }
    return Array.from(groups.entries()).map(([title, items]) => ({ title, items }));
  }
  if (index === 3) {
    return Object.entries(data.providers).map(([name, item]) => ({
      title: PLATFORM[name] || name,
      lines: [
        `完成 ${item.done}${item.total ? ` / ${item.total}` : ""}`,
        item.failed ? `失败 ${item.failed}，可重试` : "采样中",
      ],
      progress: { done: item.done, total: item.total, failed: item.failed },
    }));
  }
  const ready = data.status === "completed" || data.status === "partial";
  const note =
    data.status === "partial"
      ? "有平台样本不足，报告仍可阅读"
      : ready
      ? "诊断已经写好"
      : "正在汇总五个平台的答案";
  const kind = data.detected_type === "brand" ? "品牌检测" : "品类检测";
  return [
    { title: data.display_name || "检测对象", lines: [kind] },
    { title: "结果", lines: [note] },
    {
      title: ready ? "打开报告" : "成稿中",
      lines: ready ? ["提及率、位次和优化建议"] : ["统计仍在后台进行"],
      action: data.report_id ? ("report" as const) : undefined,
    },
  ];
}
