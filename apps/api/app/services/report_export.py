"""报告导出：Markdown 与 PDF。

PDF 用无头 Chrome 直接渲染报告页本身，不另写一套排版——报告页有图表、环形
指标卡和一堆定制样式，用 reportlab 重画一遍必然走样。渲染时把当前用户的会话
cookie 注进去，让页面按登录态取数。

原来前端是 window.print()，用户点「下载 PDF」弹出来的是浏览器打印预览，还得
自己选「另存为 PDF」，体验像在调试。
"""

import json

from app.config import get_settings
from app.deps import COOKIE

# 报告页显示的也是这几个中文名，导出要和页面对得上，不能把 qwen 原样写出去。
PLATFORM_LABEL = {
    "deepseek": "DeepSeek",
    "kimi": "Kimi",
    "doubao": "豆包",
    "yuanbao": "元宝",
    "qwen": "千问",
}


def _platform(name: str) -> str:
    return PLATFORM_LABEL.get(name, name or "—")


def _pct(value) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):.1f}%"
    except (TypeError, ValueError):
        return "—"


def _rank(value) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):.1f}"
    except (TypeError, ValueError):
        return "—"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return ""
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def to_markdown(payload: dict) -> str:
    """把报告数据写成 markdown。字段缺失就跳过，老报告也能导出。"""
    summary = payload.get("summary") or {}
    v2 = summary.get("v2") or {}
    target = summary.get("target") or {}
    name = target.get("name") or payload.get("display_name") or "检测对象"
    detected = payload.get("detected_type") or ""
    kind = "品牌" if detected == "brand" else "品类"
    overview = v2.get("overview") or {}
    narrative = v2.get("narrative") or {}
    finished = (payload.get("finished_at") or "")[:10]

    out: list[str] = []
    out.append(f"# {name}-GEO 引擎诊断报告")
    out.append("")
    out.append(f"> 基于多平台 AI 搜索引擎的{kind}表现分析")
    out.append("")
    meta = [f"- 报告日期：{finished or '—'}", "- 诊断机构：i2mago GEO 实验室"]
    if overview:
        meta.append(
            f"- 数据量：{overview.get('answers', 0)} 条回答 / "
            f"{overview.get('sources', 0)} 条信源 / {overview.get('platforms', 0)} 个平台"
        )
    out += meta
    out.append("")

    metrics = v2.get("metrics") or {}
    if metrics:
        out.append("## 一、核心指标")
        out.append("")
        out.append(
            _table(
                ["指标", "数值"],
                [
                    ["目标提及率", _pct(metrics.get("visibility"))],
                    ["推荐度", _pct(metrics.get("recommend"))],
                    ["Top1 占比", _pct(metrics.get("top1"))],
                    ["Top3 占比", _pct(metrics.get("top3"))],
                    ["Top5 占比", _pct(metrics.get("top5"))],
                ],
            )
        )
        out.append("")

    platforms = v2.get("platforms") or []
    if platforms:
        out.append("## 二、各平台表现")
        out.append("")
        rows = [
            [
                _platform(p.get("name", "")),
                str(p.get("answers", 0)),
                _pct(p.get("visibility")),
                _pct(p.get("recommend")),
                _pct(p.get("top3")),
                _rank(p.get("avg_rank")),
            ]
            for p in platforms
        ]
        out.append(_table(["平台", "回答数", "提及率", "推荐度", "Top3", "平均位次"], rows))
        out.append("")

    dimensions = v2.get("dimensions") or []
    if dimensions:
        out.append("## 三、问题簇表现")
        out.append("")
        rows = [
            [
                d.get("name", ""),
                str(d.get("answers", 0)),
                _pct(d.get("visibility")),
                _pct(d.get("recommend")),
                _rank(d.get("avg_rank")),
                "、".join(d.get("leaders") or []) or "—",
            ]
            for d in dimensions
        ]
        out.append(_table(["维度", "回答数", "提及率", "推荐度", "平均位次", "主要品牌"], rows))
        out.append("")

    competitors = v2.get("competitors") or []
    if competitors:
        out.append("## 四、品牌提及排行")
        out.append("")
        rows = [
            [
                c.get("brand", ""),
                _pct(c.get("visibility")),
                _pct(c.get("recommend")),
                _rank(c.get("avg_rank")),
                "同品类" if c.get("peer") else "—",
            ]
            for c in competitors[:15]
        ]
        out.append(_table(["品牌", "提及率", "推荐度", "平均位次", "同品类"], rows))
        out.append("")

    source_platforms = v2.get("source_platforms") or []
    if source_platforms:
        out.append("## 五、信源分布")
        out.append("")
        rows = [
            [
                s.get("platform", ""),
                str(s.get("count", 0)),
                _pct((s.get("target_ratio") or 0) * 100 if (s.get("target_ratio") or 0) <= 1 else s.get("target_ratio")),
                "、".join(f"{c.get('brand')} {c.get('count')}" for c in (s.get("competitors") or [])[:3]) or "—",
            ]
            for s in source_platforms[:15]
        ]
        out.append(_table(["信源平台", "引用次数", "目标占比", "竞品"], rows))
        out.append("")

    if narrative:
        out.append("## 六、诊断结论")
        out.append("")
        if narrative.get("overview"):
            out.append("### 整体印象")
            out.append("")
            out.append(str(narrative["overview"]))
            out.append("")
        competition = narrative.get("competition") or {}
        if competition:
            out.append("### 竞争格局")
            out.append("")
            if competition.get("status"):
                out.append(str(competition["status"]))
                out.append("")
            for item in competition.get("focus") or []:
                out.append(f"- {item}")
            out.append("")
        platform = narrative.get("platform") or {}
        if platform:
            out.append("### 平台生态")
            out.append("")
            for key, label in (("best", "表现最好的平台"), ("eco", "生态差异"), ("advice", "建议")):
                if platform.get(key):
                    out.append(f"- **{label}**：{platform[key]}")
            out.append("")
        source = narrative.get("source") or {}
        if source:
            out.append("### 信源分析")
            out.append("")
            if source.get("strength"):
                out.append(f"- **已占住**：{source['strength']}")
            if source.get("opportunity"):
                out.append(f"- **机会**：{source['opportunity']}")
            out.append("")
        diagnosis = narrative.get("diagnosis") or {}
        if diagnosis:
            out.append("### 挑战与机会")
            out.append("")
            if diagnosis.get("challenge"):
                out.append(f"- **挑战**：{diagnosis['challenge']}")
            if diagnosis.get("opportunity"):
                out.append(f"- **机会**：{diagnosis['opportunity']}")
            out.append("")

    strategy = narrative.get("strategy") or {}
    if strategy:
        out.append("## 七、优化建议")
        out.append("")
        for key, label in (
            ("short", "短期（1 个月内）"),
            ("mid", "中期（1–3 个月）"),
            ("long", "长期（3 个月以上）"),
            ("source_layout", "信源布局"),
            ("moat", "竞争壁垒"),
            ("benchmark", "对标策略"),
        ):
            if strategy.get(key):
                out.append(f"### {label}")
                out.append("")
                out.append(str(strategy[key]))
                out.append("")

    queries = payload.get("queries") or []
    if queries:
        out.append("## 八、检测问题集")
        out.append("")
        grouped: dict[str, list[str]] = {}
        for item in queries:
            grouped.setdefault(item.get("cluster") or "未分类", []).append(item.get("text") or "")
        for cluster, texts in grouped.items():
            out.append(f"### {cluster}")
            out.append("")
            for text in texts:
                out.append(f"- {text}")
            out.append("")

    out.append("---")
    out.append("")
    out.append(f"*本报告由 i2magoGeo 生成于 {finished or '—'}，数据来源于多平台 AI 搜索引擎的公开回答。*")
    out.append("")
    return "\n".join(out)


def to_pdf(report_id: str, cookie: str) -> bytes:
    """用无头浏览器把报告页渲染成 PDF。"""
    from playwright.sync_api import sync_playwright

    settings = get_settings()
    origin = (settings.export_render_origin or "http://127.0.0.1:3000").rstrip("/")

    with sync_playwright() as p:
        browser = None
        for channel in ("chrome", "msedge", None):
            try:
                browser = p.chromium.launch(channel=channel) if channel else p.chromium.launch()
                break
            except Exception:  # 本机没装这个浏览器就换下一个
                continue
        if browser is None:
            raise RuntimeError("no_browser")

        try:
            context = browser.new_context(viewport={"width": 1280, "height": 900})
            # 用 cookie 而不是免登录链接：报告页本来就靠会话取数，别为导出开新口子。
            context.add_cookies([{"name": COOKIE, "value": cookie, "url": origin}])
            page = context.new_page()
            page.goto(f"{origin}/reports/{report_id}", wait_until="networkidle", timeout=45000)
            # 图表和文字有入场动画，等它们落定再截，否则 PDF 里是一堆透明块。
            page.wait_for_timeout(1200)
            pdf = page.pdf(
                format="A4",
                print_background=True,
                margin={"top": "12mm", "bottom": "12mm", "left": "10mm", "right": "10mm"},
            )
        finally:
            browser.close()
    return pdf


def safe_name(payload: dict) -> str:
    summary = payload.get("summary") or {}
    target = summary.get("target") or {}
    name = target.get("name") or payload.get("display_name") or "检测对象"
    # 文件名里不能出现路径分隔符，其余按原样保留中文。
    return str(name).replace("/", "-").replace("\\", "-").strip() or "检测对象"
