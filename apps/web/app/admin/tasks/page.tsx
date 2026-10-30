"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api } from "../../../lib/api";
import { AdminShell } from "../../../components/AdminShell";
import { duration, money, statusOf, time } from "../../../lib/admin";

type TaskRow = {
  id: string;
  email: string;
  input_text: string;
  detected_type: string;
  kind: string;
  status: string;
  error_code: string | null;
  created_at: string;
  finished_at: string | null;
  duration_s: number | null;
  samples_ok: number;
  samples_failed: number;
  cost_amount: number;
  cost_method: string;
};

type Payload = { items: TaskRow[]; total: number; page: number; page_size: number };

const FILTERS = [
  { key: "", label: "全部" },
  { key: "running_sampling", label: "采样中" },
  { key: "completed", label: "已完成" },
  { key: "partial", label: "部分完成" },
  { key: "failed", label: "失败" },
  { key: "awaiting_confirmation", label: "待确认" },
];

export default function AdminTasks() {
  const [data, setData] = useState<Payload | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [page, setPage] = useState(1);

  const load = useCallback(() => {
    const query = new URLSearchParams({ page: String(page), page_size: "30" });
    if (status) query.set("status", status);
    api<Payload>(`/api/admin/tasks?${query.toString()}`)
      .then((payload) => {
        setData(payload);
        setError("");
      })
      .catch((err) => setError(err.message));
  }, [page, status]);

  useEffect(() => {
    load();
  }, [load]);

  const totalPages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <AdminShell>
      <div className="filters rise rise-2" style={{ marginBottom: 18 }}>
        {FILTERS.map((item) => (
          <button
            key={item.key || "all"}
            className={status === item.key ? "chip on" : "chip"}
            onClick={() => {
              setStatus(item.key);
              setPage(1);
            }}
          >
            {item.label}
          </button>
        ))}
      </div>

      {error && <p className="hint">{error}</p>}
      {!data && !error && <div className="loading">正在读取任务</div>}

      {data && (
        <>
          <div className="table-wrap rise rise-3">
            <table>
              <thead>
                <tr>
                  <th>时间</th>
                  <th>用户</th>
                  <th>检测对象</th>
                  <th>类型</th>
                  <th>状态</th>
                  <th className="num">样本</th>
                  <th className="num">耗时</th>
                  <th className="num">成本</th>
                  <th style={{ width: 70 }}></th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((task) => {
                  const state = statusOf(task.status);
                  const samples = task.samples_ok + task.samples_failed;
                  return (
                    <tr key={task.id}>
                      <td className="mono" style={{ fontSize: 12, color: "var(--ink-3)", whiteSpace: "nowrap" }}>
                        {time(task.created_at)}
                      </td>
                      <td style={{ fontSize: 12 }}>{task.email}</td>
                      <td style={{ fontWeight: 550 }}>{task.input_text}</td>
                      <td>
                        <span className="badge">{task.detected_type === "brand" ? "品牌" : "品类"}</span>
                      </td>
                      <td>
                        <span className={`badge ${state.cls}`}>{state.text}</span>
                        {task.error_code && (
                          <span style={{ marginLeft: 6, fontSize: 11, color: "var(--warn)" }}>{task.error_code}</span>
                        )}
                      </td>
                      <td className="num" style={{ fontSize: 12 }}>
                        {samples ? (
                          <>
                            {task.samples_ok}
                            {task.samples_failed > 0 && (
                              <span style={{ color: "var(--warn)" }}> / -{task.samples_failed}</span>
                            )}
                          </>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="num" style={{ fontSize: 12 }}>
                        {duration(task.duration_s)}
                      </td>
                      <td className="num" style={{ fontSize: 12 }}>
                        {money(task.cost_amount, task.cost_method)}
                      </td>
                      <td>
                        <Link className="list-link" href={`/admin/tasks/${task.id}`}>
                          详情
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="row" style={{ marginTop: 16, justifyContent: "space-between" }}>
            <span className="mono" style={{ fontSize: 12, color: "var(--ink-4)" }}>
              共 {data.total} 条 · 第 {data.page} / {totalPages} 页
            </span>
            <span className="row">
              <button className="ghost sm" disabled={page <= 1} onClick={() => setPage((value) => value - 1)}>
                上一页
              </button>
              <button className="ghost sm" disabled={page >= totalPages} onClick={() => setPage((value) => value + 1)}>
                下一页
              </button>
            </span>
          </div>
        </>
      )}
    </AdminShell>
  );
}
