"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";

type Account = { email: string; quota_remaining: number; is_admin?: boolean };

const LINKS = [
  { href: "/reports", label: "历史报告" },
  { href: "/content", label: "内容规划" },
  { href: "/account", label: "账号" },
];

// 运营后台只对管理员显示。真正的权限在后端 read_admin，这里只是不给人看入口。
const ADMIN_LINK = { href: "/admin", label: "运营后台" };

export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [account, setAccount] = useState<Account | null>(null);
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    fetch("/api/account", { credentials: "include" })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => setAccount(data))
      .catch(() => setAccount(null));
  }, [pathname]);

  // 顶栏在滚动后从透明变为毛玻璃，避免首屏出现一条硬边。
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 12);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // 滚动入场：只播一次，元素移出视口后不再重复。
  // 页面内容是异步加载的，所以用 MutationObserver 把后加入的节点也纳入观察。
  useEffect(() => {
    if (!("IntersectionObserver" in window)) {
      document.querySelectorAll<HTMLElement>(".reveal").forEach((node) => node.classList.add("in"));
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            entry.target.classList.add("in");
            observer.unobserve(entry.target);
          }
        }
      },
      { rootMargin: "0px 0px -6% 0px", threshold: 0.04 }
    );

    const scan = () => {
      document.querySelectorAll<HTMLElement>(".reveal:not(.in)").forEach((node) => {
        if (!node.dataset.observed) {
          node.dataset.observed = "1";
          observer.observe(node);
        }
      });
    };

    scan();

    const mutations = new MutationObserver(scan);
    mutations.observe(document.body, { childList: true, subtree: true });

    // 兜底：异步内容可能在首帧之后才落地，再补扫两次。
    const t1 = setTimeout(scan, 400);
    const t2 = setTimeout(scan, 1200);

    return () => {
      mutations.disconnect();
      clearTimeout(t1);
      clearTimeout(t2);
      observer.disconnect();
      document
        .querySelectorAll<HTMLElement>(".reveal")
        .forEach((node) => delete node.dataset.observed);
    };
  }, [pathname]);

  const remaining = account?.quota_remaining ?? null;

  return (
    <div className="shell">
      <header className={scrolled ? "topbar scrolled" : "topbar"}>
        <Link className="brand" href="/">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-text">
            i2mago<em>Geo</em>
          </span>
        </Link>
        <nav className="nav">
          {account ? (
            <>
              {(account?.is_admin ? [...LINKS, ADMIN_LINK] : LINKS).map((link) => (
                <Link
                  key={link.href}
                  href={link.href}
                  className={pathname.startsWith(link.href) ? "active" : undefined}
                >
                  {link.label}
                </Link>
              ))}
              <span
                className={remaining === 0 ? "quota empty" : "quota"}
                title="今日剩余检测次数"
              >
                <span className="quota-word">剩余</span> <b>{remaining ?? "—"}</b>
              </span>
            </>
          ) : (
            <>
              <Link href="/login" className={pathname === "/login" ? "active" : undefined}>
                登录
              </Link>
              <Link href="/register" className="nav-cta">
                开始使用
              </Link>
            </>
          )}
        </nav>
      </header>
      <main
        className={
          pathname.startsWith("/detect") || pathname.startsWith("/admin") ? "page page-wide" : "page"
        }
      >
        {children}
      </main>
    </div>
  );
}
