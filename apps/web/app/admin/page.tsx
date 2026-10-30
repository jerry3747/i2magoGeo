"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api } from "../../lib/api";
import { AdminShell } from "../../components/AdminShell";
import { money, statusOf, time } from "../../lib/admin";

type Overview = {
  today: {
    tasks: number;
    by_status: Record<string, number>;
    users_new: number;
    samples: number;
    sample_ok: number;
    sample_ok_rate: number | null;
    tokens: number;
    cost: number;
    unpriced: number;
  };
  totals: { users: number };
  queue: { length: number; workers: number };
  alerts: Array<{ code: string; level: string; text: string }>;
  recent_tasks: Array<{
    id: string;
    email: string;
    input_text: string;
    kind: string;
    status: string;
    error_code: string | null;
    created_at: string;
    cost_amount: number;
    cost_method: string;
  }>;
};

export default function AdminOverview() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api<Overview>("/api/admin/overview")
      .then((payload) => {
        setData(payload);
        setError("");
      })
      .catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const running = Object.entries(data?.today.by_status || {})
    .filter(([status]) => status.startsWith("running") || status === "queued")
    .reduce((sum, [, count]) => sum + count, 0);

  return (
    <AdminShell>
      {error && <p className="hint">{error}</p>}
      {!data && !error && <div className="loading">正在读取概览</div>}

      {data && (
        <>
          {!!data.alerts.length && (
            <section className="rise rise-3" style={{ marginBottom: 22 }}>
              {data.alerts.map((alert) => (
                <p
                  key={alert.code}
                  className={`badge ${alert.level === "danger" ? "danger" : "warn"}`}
                  style={{ marginRight: 10, marginBottom: 8, padding: "8px 14px" }}
                >
                  {alert.text}
                </p>
              ))}
            </section>
          )}

          <section className="rise rise-3">
            <h2>今日</h2>
            <div className="grid grid-metrics">
              <div className="metric">
                <b>{data.today.tasks}</b>
                <span>任务数</span>
                <em className="frac">进行中 {running}</em>
              </div>
              <div className="metric">
                <b>{data.today.sample_ok_rate === null ? "—" : `${data.today.sample_ok_rate}%`}</b>
                <span>采样成功率</span>
                <em className="frac">
                  {data.today.sample_ok} / {data.today.samples} 条
                </em>
              </div>
              <div className="metric">
                <b>¥{data.today.cost.toFixed(3)}</b>
                <span>今日成本</span>
                <em className="frac">
                  {data.today.unpriced ? `${data.today.unpriced} 条未计价` : `${(data.today.tokens / 1000).toFixed(1)}k tokens`}
                </em>
              </div>
              <div className="metric">
                <b>{data.today.users_new}</b>
                <span>新增用户</span>
                <em className="frac">累计 {data.totals.users}</em>
              </div>
              <div className="metric">
                <b>{data.queue.length}</b>
                <span>队列积压</span>
                <em className="frac">{data.queue.workers ? `${data.queue.workers} 个 worker 在线` : "无 worker 心跳"}</em>
              </div>
            </div>
          </section>

          <section className="rise rise-4" style={{ marginTop: 30 }}>
            <h2>最近任务</h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>用户</th>
                    <th>检测对象</th>
                    <th>状态</th>
                    <th className="num">成本</th>
                    <th style={{ width: 80 }}></th>
                  </tr>
                </thead>
                <tbody>
                  {data.recent_tasks.map((task) => {
                    const state = statusOf(task.status);
                    return (
                      <tr key={task.id}>
                        <td className="mono" style={{ fontSize: 12.5, color: "var(--ink-3)", whiteSpace: "nowrap" }}>
                          {time(task.created_at)}
                        </td>
                        <td style={{ fontSize: 12.5 }}>{task.email}</td>
                        <td style={{ fontWeight: 550 }}>{task.input_text}</td>
                        <td>
                          <span className={`badge ${state.cls}`}>{state.text}</span>
                          {task.error_code && (
                            <span style={{ marginLeft: 8, fontSize: 11.5, color: "var(--warn)" }}>{task.error_code}</span>
                          )}
                        </td>
                        <td className="num" style={{ fontSize: 12.5 }}>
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
            {!data.recent_tasks.length && <p className="muted" style={{ marginTop: 12 }}>还没有任务。</p>}
          </section>

          <div className="row" style={{ marginTop: 24 }}>
            <button className="ghost sm" onClick={load}>
              刷新
            </button>
            <Link className="button ghost sm" href="/admin/tasks">
              全部任务
            </Link>
          </div>
        </>
      )}
    </AdminShell>
  );
}
