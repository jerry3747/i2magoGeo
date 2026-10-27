"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";

type Captcha = { captcha_id: string; image: string };

export function CaptchaField({ onChange }: { onChange: (value: { captcha_id: string; captcha_answer: string }) => void }) {
  const [captcha, setCaptcha] = useState<Captcha | null>(null);
  const [answer, setAnswer] = useState("");
  const ticket = useRef(0);

  async function load() {
    const current = ++ticket.current;
    const data = await api<Captcha>("/api/auth/captcha");
    // 开发模式会把组件装载两次。只采纳最后一次返回，避免图和编号对不上。
    if (current !== ticket.current) return;
    setCaptcha(data);
    setAnswer("");
    onChange({ captcha_id: data.captcha_id, captcha_answer: "" });
  }

  useEffect(() => {
    load().catch(() => setCaptcha(null));
  }, []);

  return (
    <div className="captcha">
      {captcha ? <img src={captcha.image} alt="人机验证" /> : <span>验证码加载中</span>}
      <input
        value={answer}
        placeholder="验证码"
        onChange={(event) => {
          const next = event.target.value;
          setAnswer(next);
          if (captcha) onChange({ captcha_id: captcha.captcha_id, captcha_answer: next });
        }}
      />
      <button type="button" className="ghost" onClick={() => load()}>
        换一张
      </button>
    </div>
  );
}
