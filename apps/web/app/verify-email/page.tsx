"use client";

import Link from "next/link";
import { Suspense, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api } from "../../lib/api";

type Phase = "verifying" | "ok" | "error";

/**
 * 邮件里的按钮点进来就自动完成验证，页面上不再有「确认验证」这个按钮。
 *
 * 用自动提交而不是服务端 GET 直接验，是为了挡住邮箱安全网关：这类网关会预抓
 * 链接，但不执行 JS，令牌因此不会被它们提前消耗掉。
 */
function VerifyFlow() {
  const params = useSearchParams();
  const token = params.get("token") || "";
  const [phase, setPhase] = useState<Phase>(token ? "verifying" : "error");
  const [message, setMessage] = useState(token ? "" : "链接里没有令牌，请从邮件里重新打开。");
  const submitted = useRef(false);

  useEffect(() => {
    if (!token || submitted.current) return;
    // React 开发模式会挂载两次，令牌一次性，重复提交第二次必然报「已用过」。
    submitted.current = true;
    api<{ message: string }>("/api/auth/verify-email", {
      method: "POST",
      body: JSON.stringify({ token }),
    })
      .then((result) => {
        setPhase("ok");
        setMessage(result.message);
      })
      .catch((err: unknown) => {
        setPhase("error");
        setMessage(err instanceof Error ? err.message : "验证失败，请稍后重试");
      });
  }, [token]);

  return (
    <div className="auth-wrap">
      <aside className="auth-aside rise rise-1">
        <p className="kicker">Verify</p>
        <h1>{phase === "ok" ? "邮箱已验证。" : "确认这个邮箱是你。"}</h1>
        <p className="lede">
          验证令牌一次性有效，24 小时内可用。点过之后链接即失效；过期或已使用的话，回到注册页重新发送即可。
        </p>
      </aside>

      <div className="auth-card rise rise-2">
        <h3 style={{ fontSize: 18, marginBottom: 4 }}>
          {phase === "verifying" ? "正在验证" : phase === "ok" ? "验证完成" : "验证未完成"}
        </h3>

        {phase === "verifying" && (
          <p className="panel-note" style={{ marginBottom: 24 }}>
            正在确认这个链接，请稍候……
          </p>
        )}

        {phase === "ok" && (
          <div className="empty" style={{ padding: "32px 20px", marginBottom: 18 }}>
            <span className="empty-mark" style={{ borderColor: "var(--brand)", color: "var(--brand)" }}>
              ✓
            </span>
            <strong>已通过验证</strong>
            <span style={{ fontSize: 13 }}>{message || "邮箱已验证，现在可以登录了。"}</span>
          </div>
        )}

        {phase === "error" && (
          <div className="empty" style={{ padding: "32px 20px", marginBottom: 18 }}>
            <span className="empty-mark">!</span>
            <strong>这个链接不能用</strong>
            <span style={{ fontSize: 13 }}>{message}</span>
          </div>
        )}

        {/* 验证按钮不再出现：点过就结束了，成功给下一步，失败也只给下一步，
            不再留一个点不动的按钮让人反复试。 */}
        {phase === "ok" && (
          <Link href="/login" className="button" style={{ width: "100%", minHeight: 46 }}>
            去登录
          </Link>
        )}
        {phase === "error" && (
          <Link href="/register" className="button" style={{ width: "100%", minHeight: 46 }}>
            重新发送验证信
          </Link>
        )}

        <p className="auth-foot">
          <Link href="/login">去登录</Link>
          <span style={{ margin: "0 8px", color: "var(--ink-4)" }}>/</span>
          <Link href="/register">返回注册</Link>
        </p>
      </div>
    </div>
  );
}

export default function VerifyPage() {
  return (
    <Suspense fallback={<p className="loading">正在准备</p>}>
      <VerifyFlow />
    </Suspense>
  );
}
