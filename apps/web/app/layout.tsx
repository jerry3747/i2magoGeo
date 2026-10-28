import "./globals.css";
import type { ReactNode } from "react";
import { Shell } from "../components/Shell";

export const metadata = {
  title: "i2magoGeo · 生成式引擎诊断台",
  description:
    "输入官网链接或品类名称，按检测类型构建不带品牌名的泛类问法，向 DeepSeek、Kimi、豆包、元宝、千问取样，统计目标提及率与推荐位次。",
};

export const viewport = {
  themeColor: "#04120d",
  colorScheme: "dark" as const,
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <head>
        {/* 先标记 JS 可用，滚动入场才隐藏初始态；脚本失效时内容直接可见。 */}
        <script
          dangerouslySetInnerHTML={{
            __html: `document.documentElement.classList.add('js')`,
          }}
        />
      </head>
      <body>
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
