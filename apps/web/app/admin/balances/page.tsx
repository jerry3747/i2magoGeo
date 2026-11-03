"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "../../../lib/api";
import { AdminShell } from "../../../components/AdminShell";
import { PLATFORM, time } from "../../../lib/admin";

type Balance = {
  provider: string;
  source: "api" | "derived";
  ok: boolean;
  balance?: number;
  currency?: string;
  message?: string;
  /** 实时查询失败的原因。有值说明这张卡显示的是快照推算，不是实时值。 */
  live_error?: string;
  snapshot_at?: string;
  topup_since?: number;
  consumed_since?: number;
};

type LedgerRow = {
  id: string;
  provider: string;
  kind: string;
  amount: number;
  currency: string;
  occurred_at: string;
  note: string;
};

type Payload = { items: Balance[]; records: LedgerRow[] };

const KIND: Record<string, string> = { topup: "充值", snapshot: "余额快照", adjust: "校正" };

export default function AdminBalances() {
  const [data, setData] = useState<Payload | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [form, setForm] = useState({ provider: "doubao", kind: "snapshot", amount: "", note: "" });
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api<Payload>("/api/admin/balances")
      .then((payload) => {
        setData(payload);
        setError("");
      })
      .catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function submit() {
    const amount = Number(form.amount);
    if (!Number.isFinite(amount)) {
      setError("请填金额");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api(`/api/admin/balances/${form.provider}/records`, {
        method: "POST",
        body: JSON.stringify({ kind: form.kind, amount, note: form.note }),
      });
      setNotice(`已记录：${PLATFORM[form.provider] || form.provider} ${KIND[form.kind]} ${amount}`);
      setForm((prev) => ({ ...prev, amount: "", note: "" }));
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminShell>
      {error && <p className="hint">{error}</p>}
      {notice && <p className="hint ok">{notice}</p>}
      {!data && !error && <div className="loading">正在读取余额</div>}

      {data && (
        <>
          <section className="rise rise-3">
            <h2>平台余额</h2>
            <div className="grid grid-metrics">
              {data.items.map((item) => (
                <div className="metric" key={item.provider}>
                  <b>
                    {item.balance === undefined ? "—" : `${item.currency === "USD" ? "$" : "¥"}${item.balance.toFixed(2)}`}
                  </b>
                  <span>{PLATFORM[item.provider] || item.provider}</span>
                  <em className="frac" title={item.live_error || undefined}>
                    {item.source === "api"
                      ? "实时查询"
                      : item.ok
                      ? `快照推算 · ${time(item.snapshot_at)}`
                      : "待录入"}
                  </em>
                </div>
              ))}
            </div>
            {/* 查不到实时值就得说清楚为什么，不然「快照推算」四个字让人以为只是数据旧。 */}
            {data.items.some((item) => item.live_error) && (
              <ul className="muted" style={{ fontSize: 11.5, marginTop: 12, paddingLeft: 18 }}>
                {data.items
                  .filter((item) => item.live_error)
                  .map((item) => (
                    <li key={item.provider}>
                      {PLATFORM[item.provider] || item.provider}：{item.live_error}
                    </li>
                  ))}
              </ul>
            )}
            <p className="muted" style={{ fontSize: 11.5, marginTop: 12 }}>
              余额全部走各平台官方接口实时查询，缓存 60 秒。查不到的会退回「最近一次余额快照 +
              之后的充值 − 之后的消耗」估算，搜索接口未计价的部分不计入消耗，因此只能当参考。
            </p>
          </section>

          <section className="rise rise-4" style={{ marginTop: 26 }}>
            <h2>录入流水</h2>
            <div className="panel" style={{ marginTop: 0 }}>
              <div className="row" style={{ gap: 12, flexWrap: "wrap", alignItems: "flex-end" }}>
                <label style={{ fontSize: 12, color: "var(--ink-3)" }}>
                  平台
                  <select
                    value={form.provider}
                    onChange={(event) => setForm({ ...form, provider: event.target.value })}
                    style={{ display: "block", marginTop: 4, padding: "6px 8px" }}
                  >
                    {["deepseek", "kimi", "doubao", "yuanbao", "qwen"].map((key) => (
                      <option key={key} value={key}>
                        {PLATFORM[key] || key}
                      </option>
                    ))}
                  </select>
                </label>
                <label style={{ fontSize: 12, color: "var(--ink-3)" }}>
                  类型
                  <select
                    value={form.kind}
                    onChange={(event) => setForm({ ...form, kind: event.target.value })}
                    style={{ display: "block", marginTop: 4, padding: "6px 8px" }}
                  >
                    <option value="snapshot">余额快照（当前还剩多少）</option>
                    <option value="topup">充值</option>
                    <option value="adjust">校正</option>
                  </select>
                </label>
                <label style={{ fontSize: 12, color: "var(--ink-3)" }}>
                  金额
                  <input
                    value={form.amount}
                    onChange={(event) => setForm({ ...form, amount: event.target.value })}
                    placeholder="例如 500"
                    style={{ display: "block", marginTop: 4, padding: "6px 8px", width: 120 }}
                  />
                </label>
                <label style={{ fontSize: 12, color: "var(--ink-3)", flex: 1, minWidth: 180 }}>
                  备注
                  <input
                    value={form.note}
                    onChange={(event) => setForm({ ...form, note: event.target.value })}
                    placeholder="合同号 / 说明"
                    style={{ display: "block", marginTop: 4, padding: "6px 8px", width: "100%" }}
                  />
                </label>
                <button onClick={submit} disabled={busy}>
                  {busy ? "保存中" : "记录"}
                </button>
              </div>
            </div>
          </section>

          <section className="rise rise-5" style={{ marginTop: 24 }}>
            <h2>最近流水</h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>平台</th>
                    <th>类型</th>
                    <th className="num">金额</th>
                    <th>备注</th>
                  </tr>
                </thead>
                <tbody>
                  {data.records.map((row) => (
                    <tr key={row.id}>
                      <td className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>
                        {time(row.occurred_at)}
                      </td>
                      <td>{PLATFORM[row.provider] || row.provider}</td>
                      <td>{KIND[row.kind] || row.kind}</td>
                      <td className="num">{row.amount.toFixed(2)}</td>
                      <td style={{ fontSize: 12, color: "var(--ink-3)" }}>{row.note || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!data.records.length && <p className="muted" style={{ marginTop: 10 }}>还没有流水记录。</p>}
          </section>
        </>
      )}
    </AdminShell>
  );
}
