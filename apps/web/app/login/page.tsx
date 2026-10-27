"use client";

import { FormEvent, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { api, fingerprint } from "../../lib/api";
import { CaptchaField } from "../../components/CaptchaField";

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [captcha, setCaptcha] = useState({ captcha_id: "", captcha_answer: "" });
  const [needCaptcha, setNeedCaptcha] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password, fingerprint: await fingerprint(), ...captcha, company: "" }),
      });
      router.push(params.get("next") || "/");
      router.refresh();
    } catch (err) {
      const code = err && typeof err === "object" && "code" in err ? String((err as { code: string }).code) : "";
      if (code === "captcha_required") setNeedCaptcha(true);
      setError(err instanceof Error ? err.message : "登录失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-wrap">
      <aside className="auth-aside rise rise-1">
        <p className="kicker">Account</p>
        <h1>回到诊断台。</h1>
        <p className="lede">
          登录后可以发起检测、回看历史报告，并从报告缺口生成内容规划。
        </p>
        <ul className="auth-points">
          <li>问题先冻结再采样，基线值与再测值可直接对比。</li>
          <li>搜索与生成分开留档，每个比例都能追溯到问题、平台和引用。</li>
          <li>单平台失败不会让整单失败，报告会标明样本不足。</li>
        </ul>
      </aside>

      <form className="auth-card rise rise-2" onSubmit={onSubmit}>
        <h3 style={{ fontSize: 18, marginBottom: 4 }}>登录</h3>
        <p className="panel-note" style={{ marginBottom: 24 }}>
          使用注册时的邮箱与密码。
        </p>

        <div className="field">
          <label htmlFor="email">邮箱</label>
          <input
            id="email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@company.com"
          />
        </div>

        <div className="field">
          <label htmlFor="password">密码</label>
          <input
            id="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="••••••••"
          />
        </div>

        {needCaptcha && <CaptchaField onChange={setCaptcha} />}

        {error && <p className="hint">{error}</p>}

        <button type="submit" disabled={busy}>
          {busy ? "正在登录" : "登录"}
        </button>

        <p className="auth-foot">
          还没有账号？<Link href="/register">用邮箱注册</Link>
        </p>
      </form>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<p className="loading">正在准备</p>}>
      <LoginForm />
    </Suspense>
  );
}
