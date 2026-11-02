"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, points } from "../../lib/api";

type Item = {
  task_id: string;
  report_id: string | null;
  created_at: string;
  input_text: string;
  display_name: string;
  detected_type: string;
  template: string;
  status: string;
  core_metric: number | null;
  can_retest: boolean;
  /** 进行中的任务才有，剩余秒数。终态为 null。 */
  eta_seconds?: number | null;
};

const DONE_STATUS = ["completed", "partial", "failed", "cancelled"];

function formatDuration(total: number) {
  const seconds = Math.max(0, Math.round(total));
  if (seconds < 60) return `${seconds} 秒`;
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  if (minutes < 60) return rest ? `${minutes} 分 ${rest} 秒` : `${minutes} 分`;
  return `${Math.floor(minutes / 60)} 小时 ${minutes % 60} 分`;
}

const TYPE: Record<string, string> = {
  brand: "品牌",
  category: "品类",
  compare: "对比",
  baseline: "检测",
  retest: "再测",
};

const STATUS: Record<string, { text: string; cls: string }> = {
  completed: { text: "已完成", cls: "brand" },
  partial: { text: "部分完成", cls: "warn" },
  failed: { text: "失败", cls: "danger" },
  cancelled: { text: "已取消", cls: "" },
  awaiting_confirmation: { text: "待确认", cls: "warn" },
};

function statusOf(status: string) {
  if (STATUS[status]) return STATUS[status];
  return { text: "进行中", cls: "brand live" };
}

function formatTime(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

const FILTERS = [
  { key: "", label: "全部" },
  { key: "brand", label: "品牌" },
  { key: "category", label: "品类" },
  { key: "compare", label: "对比" },
];

export default function ReportsPage() {
  const [items, setItems] = useState<Item[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState("");
  const [deleting, setDeleting] = useState("");

  useEffect(() => {
    api<{ items: Item[] }>("/api/reports")
      .then((data) => setItems(data.items))
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  // 有任务在跑时定时刷新，剩余时间和状态才会变化；都结束了就停掉，不白轮询。
  const running = items.filter((item) => !DONE_STATUS.includes(item.status)).length;
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => {
      api<{ items: Item[] }>("/api/reports")
        .then((data) => setItems(data.items))
        .catch(() => undefined);
    }, 10000);
    return () => clearInterval(timer);
  }, [running]);

  // 只有结束的检测能删，进行中的还在写样本。
  function deletable(item: Item) {
    return ["completed", "partial", "failed", "cancelled"].includes(item.status);
  }

  async function remove(item: Item) {
    const name = item.input_text || item.display_name || "这条记录";
    const ok = window.confirm(
      `删除「${name}」这次检测？报告、样本、内容规划会一并删除，无法恢复。`
    );
    if (!ok) return;
    setDeleting(item.task_id);
    setError("");
    try {
      await api(`/api/reports/${item.task_id}`, { method: "DELETE" });
      setItems((rows) => rows.filter((row) => row.task_id !== item.task_id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败");
    } finally {
      setDeleting("");
    }
  }

  const shown = filter
    ? items.filter((item) =>
        filter === "compare"
          ? item.template === "compare" || item.detected_type === "compare"
          : item.template !== "compare" && item.detected_type === filter
      )
    : items;

  return (
    <>
      <div className="list-head rise rise-1">
        <div>
          <p className="kicker">Reports</p>
          <h1 style={{ marginBottom: 8 }}>历史报告</h1>
          <p className="lede" style={{ marginBottom: 0 }}>
            每次检测都会留下问题集版本与样本概况。基线报告可以发起再测，对比报告不再作为基线。
          </p>
        </div>
        <Link className="button ghost" href="/">
          新建检测
        </Link>
      </div>

      {!!items.length && (
        <div className="filters rise rise-2" style={{ marginBottom: 20 }}>
          {FILTERS.map((item) => {
            const count = item.key
              ? items.filter((row) =>
                  item.key === "compare"
                    ? row.template === "compare" || row.detected_type === "compare"
                    : row.template !== "compare" && row.detected_type === item.key
                ).length
              : items.length;
            return (
              <button
                key={item.key || "all"}
                className={filter === item.key ? "chip on" : "chip"}
                onClick={() => setFilter(item.key)}
              >
                {item.label} {count > 0 && <span className="mono" style={{ opacity: 0.6 }}>{count}</span>}
              </button>
            );
          })}
        </div>
      )}

      {error && <p className="hint">{error}</p>}

      {loading && (
        <div className="loading">正在读取历史报告</div>
      )}

      {!loading && !items.length && !error && (
        <div className="empty rise">
          <span className="empty-mark">0</span>
          <strong>还没有检测</strong>
          <span style={{ fontSize: 13.5, maxWidth: "42ch" }}>
            回到首页输入一个官网链接或品类名称，第一份报告大约需要几分钟。
          </span>
          <Link className="button ghost sm" href="/" style={{ marginTop: 8 }}>
            去首页开始
          </Link>
        </div>
      )}

      {!loading && !!items.length && !shown.length && (
        <div className="empty">
          <span className="empty-mark">—</span>
          <strong>这个筛选下没有报告</strong>
          <button className="quiet" onClick={() => setFilter("")}>
            清除筛选
          </button>
        </div>
      )}

      {!!shown.length && (
        <div className="table-wrap rise rise-3">
          <table>
            <thead>
              <tr>
                <th>时间</th>
                <th>主体</th>
                <th>类型</th>
                <th>状态</th>
                <th className="num">核心指标</th>
                <th style={{ width: 220 }}></th>
              </tr>
            </thead>
            <tbody>
              {shown.map((item) => {
                const state = statusOf(item.status);
                const isCompare = item.template === "compare" || item.detected_type === "compare";
                return (
                  <tr key={item.task_id}>
                    <td className="mono" style={{ color: "var(--ink-3)", fontSize: 12.5, whiteSpace: "nowrap" }}>
                      {formatTime(item.created_at)}
                    </td>
                    <td>
                      {/* 主体按用户输入显示，否则同为「剃须刀」的飞科和博朗分不清。 */}
                      <span style={{ fontWeight: 550 }}>{item.input_text || item.display_name}</span>
                      {item.input_text && item.input_text !== item.display_name && (
                        <span style={{ color: "var(--ink-4)", fontSize: 12, marginLeft: 8 }}>
                          {item.display_name}
                        </span>
                      )}
                    </td>
                    <td>
                      <span className={isCompare ? "badge brand" : "badge"}>
                        {TYPE[item.template] || TYPE[item.detected_type] || "—"}
                      </span>
                    </td>
                    <td>
                      <span className={`badge ${state.cls}`}>{state.text}</span>
                      {!DONE_STATUS.includes(item.status) && item.eta_seconds != null && (
                        <span className="eta-inline">约 {formatDuration(item.eta_seconds)}</span>
                      )}
                    </td>
                    <td className="num">
                      {item.core_metric === null ? (
                        <span style={{ color: "var(--ink-4)" }}>—</span>
                      ) : isCompare ? (
                        <span className={`delta ${item.core_metric >= 0 ? "up" : "down"}`}>
                          {item.core_metric > 0 ? "↑ " : item.core_metric < 0 ? "↓ " : ""}
                          {points(item.core_metric)} pt
                        </span>
                      ) : (
                        `${(item.core_metric * 100).toFixed(1)}%`
                      )}
                    </td>
                    <td>
                      <div className="row" style={{ gap: 12, flexWrap: "nowrap", whiteSpace: "nowrap" }}>
                        {item.report_id ? (
                          <Link className="list-link" href={`/reports/${item.report_id}`}>
                            查看
                          </Link>
                        ) : (
                          <Link className="list-link" href={`/detect/${item.task_id}`}>
                            进度
                          </Link>
                        )}
                        {item.report_id && (
                          <Link
                            className="list-link"
                            href={`/detect/${item.task_id}`}
                            title="查看这次检测的完整工作流"
                          >
                            工作流
                          </Link>
                        )}
                        {item.can_retest && item.report_id && (
                          <Link
                            href={`/reports/${item.report_id}/retest`}
                            style={{ color: "var(--brand)", fontSize: 12.5 }}
                          >
                            再测
                          </Link>
                        )}
                        <button
                          type="button"
                          className="list-link danger"
                          onClick={() => remove(item)}
                          disabled={deleting === item.task_id || !deletable(item)}
                          title={
                            deletable(item)
                              ? "删除这次检测及其报告"
                              : "检测还在进行中，结束后才能删除"
                          }
                        >
                          {deleting === item.task_id ? "删除中" : "删除"}
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
