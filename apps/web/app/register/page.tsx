"use client";

import { FormEvent, useState } from "react";
import Link from "next/link";
import { api, fingerprint } from "../../lib/api";
import { CaptchaField } from "../../components/CaptchaField";

export default function RegisterPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [captcha, setCaptcha] = useState({ captcha_id: "", captcha_answer: "" });
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setMessage("");
    setBusy(true);
    try {
      const result = await api<{ message: string }>("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({ email, password, fingerprint: await fingerprint(), ...captcha, company: "" }),
      });
      setMessage(result.message + "。开发环境未配置 SMTP 时，验证链接写在 .local/mail.log。");
    } catch (err) {
      setError(err instanceof Error ? err.message : "注册失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-wrap">
      <aside className="auth-aside rise rise-1">
        <p className="kicker">Register</p>
        <h1>用邮箱开一个账号。</h1>
        <p className="lede">
          只需要邮箱和密码。验证信从你自己的 SMTP 发出，不走短信网关，也不需要手机号。
        </p>
        <ul className="auth-points">
          <li>每天默认 3 次免费检测，配额按自然日结算。</li>
          <li>检测在后台异步执行，关掉页面也不会中断。</li>
          <li>草稿只使用已核实证据，不会自动发布到任何站点。</li>
        </ul>
      </aside>

      <form className="auth-card rise rise-2" onSubmit={onSubmit}>
        <h3 style={{ fontSize: 18, marginBottom: 4 }}>注册</h3>
        <p className="panel-note" style={{ marginBottom: 24 }}>
          提交后会收到一封验证邮件，验证通过才能登录。
        </p>

        <div className="field">
          <label htmlFor="reg-email">邮箱</label>
          <input
            id="reg-email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@company.com"
          />
        </div>

        <div className="field">
          <label htmlFor="reg-password">密码</label>
          <input
            id="reg-password"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="至少 8 位，含字母与数字"
          />
        </div>

        <CaptchaField onChange={setCaptcha} />

        <input name="company" autoComplete="off" tabIndex={-1} style={{ display: "none" }} />

        {error && <p className="hint">{error}</p>}
        {message && <p className="hint ok">{message}</p>}

        <button type="submit" disabled={busy}>
          {busy ? "正在发送" : "发送验证信"}
        </button>

        <p className="auth-foot">
          已经有账号？<Link href="/login">直接登录</Link>
        </p>
      </form>
    </div>
  );
}
