"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "../../lib/api";

type Account = {
  email: string;
  email_verified: boolean;
  quota_remaining: number;
  open_tasks: number;
  security_hint: string;
};

export default function AccountPage() {
  const router = useRouter();
  const [account, setAccount] = useState<Account | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Account>("/api/account")
      .then(setAccount)
      .catch(() => router.push("/login?next=/account"));
  }, [router]);

  async function logout() {
    await api("/api/auth/logout", { method: "POST" });
    router.push("/");
    router.refresh();
  }

  if (!account) {
    return error ? <p className="hint">{error}</p> : <p className="loading">正在读取账号</p>;
  }

  return (
    <>
      <div className="list-head rise rise-1">
        <div>
          <p className="kicker">Account</p>
          <h1 style={{ marginBottom: 8 }}>账号</h1>
          <p className="lede" style={{ marginBottom: 0 }}>
            这里只展示配额与验证状态。指纹原值、风险分权重和平台密钥不在页面上出现。
          </p>
        </div>
        <button className="ghost" onClick={logout}>
          退出登录
        </button>
      </div>

      <section className="rise rise-2">
        <h2>概览</h2>
        <div className="grid">
          <div className="metric">
            <b style={{ fontFamily: "var(--font-sans)", fontSize: 17, letterSpacing: "-0.01em", wordBreak: "break-all" }}>
              {account.email}
            </b>
            <span>登录邮箱</span>
            <em className="frac">
              {account.email_verified ? (
                <span style={{ color: "var(--brand)" }}>已验证</span>
              ) : (
                <span style={{ color: "var(--warn)" }}>未验证</span>
              )}
            </em>
          </div>
          <div className="metric">
            <b style={{ color: account.quota_remaining === 0 ? "var(--warn)" : undefined }}>
              {account.quota_remaining}
            </b>
            <span>今日剩余检测</span>
            <em className="frac">每日重置</em>
            <div className="bar">
              <i style={{ width: `${Math.min(100, (account.quota_remaining / 3) * 100)}%` }} />
            </div>
          </div>
          <div className="metric">
            <b>{account.open_tasks}</b>
            <span>进行中的检测</span>
            <em className="frac">后台异步执行</em>
          </div>
        </div>
      </section>

      {account.security_hint && (
        <section className="panel rise rise-3" style={{ borderLeft: "1px solid rgba(229,180,88,0.45)" }}>
          <p className="panel-title" style={{ color: "var(--warn)" }}>
            安全提示
          </p>
          <p className="panel-note" style={{ marginBottom: 0 }}>
            {account.security_hint}
          </p>
        </section>
      )}

      <section className="reveal">
        <h2>下一步</h2>
        <div className="grid">
          <Link className="metric compact" href="/reports" style={{ display: "block" }}>
            <b>历史报告</b>
            <span>回看每次检测的口径与样本</span>
          </Link>
          <Link className="metric compact" href="/content" style={{ display: "block" }}>
            <b>内容规划</b>
            <span>从报告缺口起草可编辑内容</span>
          </Link>
          <Link className="metric compact" href="/" style={{ display: "block" }}>
            <b>新建检测</b>
            <span>输入链接或品类名称</span>
          </Link>
        </div>
      </section>

      <p className="muted" style={{ marginTop: 40, fontSize: 12.5 }}>
        本阶段不提供修改邮箱。需要更换账号请联系管理员。
      </p>
    </>
  );
}
