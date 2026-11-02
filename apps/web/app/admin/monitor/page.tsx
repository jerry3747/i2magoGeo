"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "../../../lib/api";
import { AdminShell } from "../../../components/AdminShell";
import { PLATFORM, time } from "../../../lib/admin";

type Monitor = {
  queue: { length: number };
  workers: Array<{
    pid: number;
    host: string;
    beat_at: number;
    current: string;
    alive: boolean;
    busy?: number;
    capacity?: number;
  }>;
  active_tasks: Record<string, number>;
  stuck_tasks: Array<{ id: string; status: string; created_at: string }>;
  api: { count: number; p50: number; p95: number; max: number; rps: number; errors_by_status: Record<string, number>; window_minutes: number };
  process: { available: boolean; cpu_percent: number | null; rss_mb: number | null; threads: number | null };
  system: { available: boolean; cpu_percent?: number; memory_percent?: number };
  samples_24h: {
    total: number;
    ok: number;
    by_provider: Array<{ provider: string; status: string; count: number }>;
    error_codes: Array<{ code: string; count: number }>;
  };
  slow_requests: Array<{ method: string; path: string; count: number; avg_ms: number }>;
};

const ROLE_TEXT: Record<string, string> = {
  queued: "排队",
  running_intent: "识别意图",
  running_cognition: "建立认知",
  running_queries: "构建关键词",
  running_sampling: "采样",
  running_stats: "统计",
  running_report: "成报",
};

export default function AdminMonitor() {
  const [data, setData] = useState<Monitor | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api<Monitor>("/api/admin/monitor")
      .then((payload) => {
        setData(payload);
        setError("");
      })
      .catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    load();
    const timer = setInterval(load, 10000);
    return () => clearInterval(timer);
  }, [load]);

  const successRate = data && data.samples_24h.total ? (data.samples_24h.ok / data.samples_24h.total) * 100 : null;
  const providerRows = data
    ? Object.entries(
        data.samples_24h.by_provider.reduce<Record<string, { ok: number; failed: number }>>((acc, row) => {
          const bucket = acc[row.provider] || { ok: 0, failed: 0 };
          if (row.status === "succeeded") bucket.ok += row.count;
          else bucket.failed += row.count;
          acc[row.provider] = bucket;
          return acc;
        }, {})
      )
    : [];

  return (
    <AdminShell>
      {error && <p className="hint">{error}</p>}
      {!data && !error && <div className="loading">正在读取监控</div>}

      {data && (
        <>
          <section className="rise rise-3">
            <h2>吞吐与并发</h2>
            <div className="grid grid-metrics">
              <div className="metric">
                <b>{data.queue.length}</b>
                <span>队列积压</span>
                <em className="frac">{data.workers.filter((w) => w.alive).length} 个 worker 心跳</em>
              </div>
              <div className="metric">
                <b>{Object.values(data.active_tasks).reduce((sum, count) => sum + count, 0)}</b>
                <span>进行中的任务</span>
                <em className="frac">
                  {Object.entries(data.active_tasks)
                    .map(([status, count]) => `${ROLE_TEXT[status] || status} ${count}`)
                    .join(" · ") || "空"}
                </em>
              </div>
              <div className="metric">
                <b>{successRate === null ? "—" : `${successRate.toFixed(0)}%`}</b>
                <span>24h 采样成功率</span>
                <em className="frac">
                  {data.samples_24h.ok} / {data.samples_24h.total} 条
                </em>
              </div>
              <div className="metric">
                <b>{data.api.p95} ms</b>
                <span>API p95</span>
                <em className="frac">
                  p50 {data.api.p50}ms · {data.api.count} 次 / {data.api.window_minutes} 分钟
                </em>
              </div>
              <div className="metric">
                <b>{data.process.cpu_percent === null ? "—" : `${data.process.cpu_percent}%`}</b>
                <span>API 进程 CPU</span>
                <em className="frac">
                  {data.process.rss_mb === null ? "内存不可用" : `${data.process.rss_mb} MB`}
                </em>
              </div>
              <div className="metric">
                <b>{data.system.cpu_percent === undefined ? "—" : `${data.system.cpu_percent}%`}</b>
                <span>整机 CPU</span>
                <em className="frac">
                  内存 {data.system.memory_percent === undefined ? "—" : `${data.system.memory_percent}%`}
                </em>
              </div>
            </div>
          </section>

          {!!data.stuck_tasks.length && (
            <section className="rise rise-4" style={{ marginTop: 22 }}>
              <p className="badge danger" style={{ padding: "8px 14px" }}>
                {data.stuck_tasks.length} 个任务卡在运行中超过 30 分钟，worker 可能中途挂掉了
              </p>
              <div className="table-wrap" style={{ marginTop: 10 }}>
                <table>
                  <thead>
                    <tr>
                      <th>任务</th>
                      <th>状态</th>
                      <th>创建时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.stuck_tasks.map((row) => (
                      <tr key={row.id}>
                        <td className="mono" style={{ fontSize: 12 }}>{row.id.slice(0, 8)}</td>
                        <td>{ROLE_TEXT[row.status] || row.status}</td>
                        <td className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>{time(row.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          <section className="rise rise-4" style={{ marginTop: 24 }}>
            <h2>Worker</h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>主机</th>
                    <th>PID</th>
                    <th>状态</th>
                    <th>并发占用</th>
                    <th>正在处理</th>
                    <th>最后心跳</th>
                  </tr>
                </thead>
                <tbody>
                  {data.workers.map((worker) => (
                    <tr key={`${worker.host}-${worker.pid}`}>
                      <td>{worker.host}</td>
                      <td className="mono">{worker.pid}</td>
                      <td>
                        <span className={`badge ${worker.alive ? "brand" : "danger"}`}>
                          {worker.alive ? "在线" : "心跳超时"}
                        </span>
                      </td>
                      <td className="mono" style={{ fontSize: 12 }}>
                        {worker.capacity ? `${worker.busy ?? 0} / ${worker.capacity}` : "—"}
                      </td>
                      <td style={{ fontSize: 12 }}>{worker.current || "空闲"}</td>
                      <td className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>
                        {new Date(worker.beat_at * 1000).toLocaleTimeString("zh-CN")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!data.workers.length && (
              <p className="hint" style={{ marginTop: 10 }}>
                没有 worker 心跳。队列里的任务不会被执行，检查 worker 进程是否在跑。
              </p>
            )}
          </section>

          <section className="rise rise-5" style={{ marginTop: 24 }}>
            <h2>24 小时采样</h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>平台</th>
                    <th className="num">成功</th>
                    <th className="num">失败</th>
                    <th className="num">成功率</th>
                  </tr>
                </thead>
                <tbody>
                  {providerRows.map(([provider, row]) => {
                    const total = row.ok + row.failed;
                    return (
                      <tr key={provider}>
                        <td>{PLATFORM[provider] || provider}</td>
                        <td className="num">{row.ok}</td>
                        <td className="num" style={{ color: row.failed ? "var(--warn)" : "var(--ink-3)" }}>
                          {row.failed}
                        </td>
                        <td className="num">{total ? `${((row.ok / total) * 100).toFixed(0)}%` : "—"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {!!data.samples_24h.error_codes.length && (
              <p style={{ marginTop: 12, fontSize: 12, color: "var(--ink-3)" }}>
                失败原因：
                {data.samples_24h.error_codes.map((item) => (
                  <span key={item.code} className="mono" style={{ marginLeft: 10, color: "var(--warn)" }}>
                    {item.code} ×{item.count}
                  </span>
                ))}
              </p>
            )}
          </section>

          <section className="rise rise-6" style={{ marginTop: 24 }}>
            <h2>最慢接口</h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>方法</th>
                    <th>路径</th>
                    <th className="num">调用</th>
                    <th className="num">平均耗时</th>
                  </tr>
                </thead>
                <tbody>
                  {data.slow_requests.map((row) => (
                    <tr key={`${row.method}-${row.path}`}>
                      <td className="mono">{row.method}</td>
                      <td className="mono" style={{ fontSize: 12 }}>{row.path}</td>
                      <td className="num">{row.count}</td>
                      <td className="num">{row.avg_ms} ms</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!data.slow_requests.length && (
              <p className="muted" style={{ marginTop: 10 }}>还没有采集到请求，刷新几次页面就会出现。</p>
            )}
            <p className="muted" style={{ fontSize: 11.5, marginTop: 12 }}>
              延迟只统计本进程的近 1000 次 /api 请求，后台监控接口与账号轮询不计入。页面每 10 秒自动刷新。
            </p>
          </section>
        </>
      )}
    </AdminShell>
  );
}
