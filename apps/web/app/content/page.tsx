"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "../../lib/api";

type Item = { id: string; title: string; draft_type: string; status: string; updated_at: string };

const TYPE_LABEL: Record<string, string> = {
  faq: "FAQ",
  compare: "选购对比",
  scenario: "场景问答",
  module: "官网模块",
};

export default function ContentPage() {
  const [items, setItems] = useState<Item[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api<{ items: Item[] }>("/api/drafts")
      .then((data) => setItems(data.items))
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  return (
    <>
      <div className="list-head rise rise-1">
        <div>
          <p className="kicker">Drafts</p>
          <h1 style={{ marginBottom: 8 }}>内容草稿</h1>
          <p className="lede" style={{ marginBottom: 0 }}>
            草稿只使用已核实事实。没有证据的段落保持「待补充」，不会自动发布到任何站点。
          </p>
        </div>
      </div>

      {error && <p className="hint">{error}</p>}
      {loading && <div className="loading">正在读取草稿</div>}

      {!loading && !items.length && !error && (
        <div className="empty rise">
          <span className="empty-mark">0</span>
          <strong>还没有草稿</strong>
          <span style={{ fontSize: 13.5, maxWidth: "44ch" }}>
            打开一份基线或对比报告，点击「生成内容草稿」，系统会选缺口最大的问题簇起草。
          </span>
          <Link className="button ghost sm" href="/reports" style={{ marginTop: 8 }}>
            去看报告
          </Link>
        </div>
      )}

      {!!items.length && (
        <div className="table-wrap rise rise-2">
          <table>
            <thead>
              <tr>
                <th>标题</th>
                <th>类型</th>
                <th>状态</th>
                <th className="num">更新时间</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id}>
                  <td>
                    <Link className="list-link" href={`/content/${item.id}`}>
                      {item.title}
                    </Link>
                  </td>
                  <td>
                    <span className="badge">{TYPE_LABEL[item.draft_type] || item.draft_type}</span>
                  </td>
                  <td>
                    <span className={item.status === "exported" ? "badge brand" : "badge"}>
                      {item.status === "exported" ? "已导出" : "草稿"}
                    </span>
                  </td>
                  <td className="num" style={{ color: "var(--ink-3)", fontSize: 12.5 }}>
                    {new Date(item.updated_at).toLocaleString("zh-CN", {
                      month: "2-digit",
                      day: "2-digit",
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
