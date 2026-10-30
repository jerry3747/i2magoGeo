"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { api, ApiError } from "../lib/api";

const TABS = [
  { href: "/admin", label: "概览" },
  { href: "/admin/users", label: "用户" },
  { href: "/admin/tasks", label: "任务" },
  { href: "/admin/balances", label: "平台余额" },
  { href: "/admin/monitor", label: "运行监控" },
];

/**
 * 后台外壳：校验管理员身份 + 子导航。
 *
 * 真正的权限在后端 read_admin，这里只是不把界面给非管理员看；
 * 即使前端被绕过，接口仍然会 403。
 */
export function AdminShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [state, setState] = useState<"loading" | "ok" | "forbidden">("loading");

  useEffect(() => {
    api<{ is_admin?: boolean }>("/api/account")
      .then((data) => setState(data.is_admin ? "ok" : "forbidden"))
      .catch((err) => {
        if (err instanceof ApiError && err.code === "unauthorized") {
          router.push(`/login?next=${pathname}`);
          return;
        }
        setState("forbidden");
      });
  }, [pathname, router]);

  if (state === "loading") return <p className="loading">正在校验权限</p>;

  if (state === "forbidden") {
    return (
      <div className="empty rise">
        <span className="empty-mark">403</span>
        <strong>需要管理员权限</strong>
        <span style={{ fontSize: 13.5, maxWidth: "42ch" }}>
          这个页面只对运营管理员开放。如果你认为应该能访问，请让管理员把你的账号加进 ADMIN_EMAILS。
        </span>
        <Link className="button ghost sm" href="/" style={{ marginTop: 8 }}>
          回首页
        </Link>
      </div>
    );
  }

  return (
    <>
      <div className="list-head rise rise-1">
        <div>
          <p className="kicker">Operations</p>
          <h1 style={{ marginBottom: 8 }}>运营后台</h1>
          <p className="lede" style={{ marginBottom: 0 }}>
            用户、任务、成本与平台余额都在这里。数据每次进入页面时重新拉取。
          </p>
        </div>
      </div>

      <nav className="filters rise rise-2" style={{ marginBottom: 26 }}>
        {TABS.map((tab) => {
          const active = tab.href === "/admin" ? pathname === "/admin" : pathname.startsWith(tab.href);
          return (
            <Link key={tab.href} href={tab.href} className={active ? "chip on" : "chip"}>
              {tab.label}
            </Link>
          );
        })}
      </nav>

      {children}
    </>
  );
}
