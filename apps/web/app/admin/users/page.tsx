"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api } from "../../../lib/api";
import { AdminShell } from "../../../components/AdminShell";
import { time } from "../../../lib/admin";

type UserRow = {
  id: string;
  email: string;
  status: string;
  is_admin: boolean;
  email_verified: boolean;
  created_at: string;
  today_remaining: number;
  daily_quota: number;
  today_tasks: number;
  total_tasks: number;
  total_cost: number;
  last_active_at: string | null;
};

type Payload = { items: UserRow[]; total: number };

export default function AdminUsers() {
  const [data, setData] = useState<Payload | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editing, setEditing] = useState("");
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api<Payload>("/api/admin/users")
      .then((payload) => {
        setData(payload);
        setError("");
      })
      .catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function save(user: UserRow) {
    const target = Number(value);
    if (!Number.isFinite(target) || target < 0) {
      setError("请填 0 以上的数字");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const result = await api<{ remaining_before: number; remaining_after: number }>(
        `/api/admin/users/${user.id}/quota`,
        { method: "POST", body: JSON.stringify({ target_remaining: target, note: "运营后台调整" }) }
      );
      setNotice(`${user.email}：剩余 ${result.remaining_before} → ${result.remaining_after}（仅今天有效）`);
      setEditing("");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "调整失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminShell>
      {error && <p className="hint">{error}</p>}
      {notice && <p className="hint ok">{notice}</p>}
      {!data && !error && <div className="loading">正在读取用户</div>}

      {data && (
        <section className="rise rise-3">
          <h2>用户（{data.total}）</h2>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>邮箱</th>
                  <th>注册</th>
                  <th>最近活跃</th>
                  <th className="num">今日剩余</th>
                  <th className="num">今日任务</th>
                  <th className="num">累计任务</th>
                  <th className="num">累计成本</th>
                  <th style={{ width: 130 }}></th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((user) => (
                  <tr key={user.id}>
                    <td>
                      <span style={{ fontWeight: 550 }}>{user.email}</span>
                      {user.is_admin && (
                        <span className="badge brand" style={{ marginLeft: 8, fontSize: 10.5 }}>
                          管理员
                        </span>
                      )}
                      {!user.email_verified && (
                        <span className="badge warn" style={{ marginLeft: 8, fontSize: 10.5 }}>
                          未验证
                        </span>
                      )}
                    </td>
                    <td className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>
                      {time(user.created_at)}
                    </td>
                    <td className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>
                      {time(user.last_active_at)}
                    </td>
                    <td className="num">
                      <span style={{ color: user.today_remaining > 0 ? "var(--brand)" : "var(--warn)" }}>
                        {user.today_remaining}
                      </span>
                      <span style={{ color: "var(--ink-4)", fontSize: 11 }}> / {user.daily_quota}</span>
                    </td>
                    <td className="num">{user.today_tasks}</td>
                    <td className="num">{user.total_tasks}</td>
                    <td className="num" style={{ fontSize: 12 }}>
                      {user.total_cost > 0 ? `¥${user.total_cost.toFixed(3)}` : "—"}
                    </td>
                    <td>
                      {editing === user.id ? (
                        <span className="row" style={{ gap: 6 }}>
                          <input
                            value={value}
                            onChange={(event) => setValue(event.target.value)}
                            style={{ width: 56, padding: "2px 6px", fontSize: 12 }}
                            aria-label="今日剩余次数"
                          />
                          <button className="list-link" onClick={() => save(user)} disabled={busy}>
                            {busy ? "保存中" : "确认"}
                          </button>
                          <button className="list-link" onClick={() => setEditing("")}>
                            取消
                          </button>
                        </span>
                      ) : (
                        <button
                          className="list-link"
                          onClick={() => {
                            setEditing(user.id);
                            setValue(String(user.daily_quota));
                            setNotice("");
                          }}
                        >
                          调整配额
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted" style={{ fontSize: 11.5, marginTop: 10 }}>
            配额按「每日基数 + 当日流水」计算，这里补的是**当天**的次数，次日零点回到每日基数（{data.items[0]?.daily_quota ?? 3} 次）。
          </p>
        </section>
      )}

      <div className="row" style={{ marginTop: 22 }}>
        <button className="ghost sm" onClick={load}>
          刷新
        </button>
        <Link className="button ghost sm" href="/admin/tasks">
          查看任务
        </Link>
      </div>
    </AdminShell>
  );
}
