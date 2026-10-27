"use client";

import Link from "next/link";
import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api } from "../../lib/api";

function VerifyForm() {
  const params = useSearchParams();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const token = params.get("token") || "";

  async function verify() {
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      const result = await api<{ message: string }>("/api/auth/verify-email", {
        method: "POST",
        body: JSON.stringify({ token }),
      });
      setMessage(result.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : "验证失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-wrap">
      <aside className="auth-aside rise rise-1">
        <p className="kicker">Verify</p>
        <h1>确认这个邮箱是你。</h1>
        <p className="lede">
          验证令牌一次性有效，24 小时内可用。过期或已使用的话，回到注册页重新发送即可。
        </p>
      </aside>

      <div className="auth-card rise rise-2">
        <h3 style={{ fontSize: 18, marginBottom: 4 }}>验证邮箱</h3>
        <p className="panel-note" style={{ marginBottom: 24 }}>
          {token ? "点击下面的按钮完成验证。" : "这个链接里没有令牌，请从邮件重新打开。"}
        </p>

        {!token && (
          <div className="empty" style={{ padding: "36px 20px", marginBottom: 18 }}>
            <span className="empty-mark">!</span>
            <strong>链接不完整</strong>
            <span style={{ fontSize: 13 }}>令牌缺失或已被截断。</span>
          </div>
        )}

        <button onClick={verify} disabled={busy || !token} style={{ width: "100%", minHeight: 46 }}>
          {busy ? "正在验证" : "确认验证"}
        </button>

        {error && <p className="hint">{error}</p>}
        {message && <p className="hint ok">{message}</p>}

        <p className="auth-foot">
          <Link href="/login">去登录</Link>
          <span style={{ margin: "0 8px", color: "var(--ink-4)" }}>/</span>
          <Link href="/register">重新发送</Link>
        </p>
      </div>
    </div>
  );
}

export default function VerifyPage() {
  return (
    <Suspense fallback={<p className="loading">正在准备</p>}>
      <VerifyForm />
    </Suspense>
  );
}
