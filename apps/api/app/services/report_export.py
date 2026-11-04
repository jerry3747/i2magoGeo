"""报告导出：Markdown 与 PDF。

PDF 用无头 Chrome 直接渲染报告页本身，不另写一套排版——报告页有图表、环形
指标卡和一堆定制样式，用 reportlab 重画一遍必然走样。渲染时把当前用户的会话
cookie 注进去，让页面按登录态取数。

Markdown 则是照着报告页的七个章节逐个复刻：分析说明、数据总览、竞品分析、
平台分析、多维分析、信源分布、策略建议。图表（雷达、环形、柱状）换成表格，
数据一条不少。早先自己另编了一套简版结构，维度丢了一半，导出件和页面对不上。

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

# 信源类型的中文名，和报告页 TYPE_TEXT 一致。
TYPE_LABEL = {
    "ugc": "用户内容",
    "media": "媒体资讯",
    "encyclopedia": "百科",
    "brand": "品牌官方",
    "commerce": "电商",
    "directory": "企业名录",
    "other": "其他",
}

# 长尾桶混进图里会把具体平台压成一条线，报告页把它们排除在外。
LONG_TAIL = {"其他站点", "长尾站点"}


def _platform(name: str) -> str:
    return PLATFORM_LABEL.get(name, name or "—")


def _type(name: str) -> str:
    return TYPE_LABEL.get(name, name or "—")


def _pct(value) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):.1f}%"
    except (TypeError, ValueError):
        return "—"


def _num(value) -> str:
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
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def to_markdown(payload: dict) -> str:
    """按报告页的七个章节生成 markdown。字段缺失就跳过，老报告也能导。"""
    summary = payload.get("summary") or {}
    v2 = summary.get("v2") or {}
    target = summary.get("target") or {}
    name = target.get("name") or payload.get("display_name") or "检测对象"
    detected = payload.get("detected_type") or ""
    kind = "品牌" if detected == "brand" else "品类"
    overview = v2.get("overview") or {}
    metrics = v2.get("metrics") or {}
    narrative = v2.get("narrative") or {}
    platforms = v2.get("platforms") or []
    dimensions = v2.get("dimensions") or []
    competitors = v2.get("competitors") or []
    source_platforms = v2.get("source_platforms") or []
    top_competitors = (v2.get("top_competitors") or [])[:5]
    finished = (payload.get("finished_at") or "")[:10]

    out: list[str] = []
    out.append(f"# {name}-GEO 引擎诊断报告")
    out.append("")
    out.append(f"> 基于多平台 AI 搜索引擎的{kind}表现分析")
    out.append("")
    out.append(f"- 报告日期：{finished or '—'}")
    out.append("- 诊断机构：i2mago GEO 实验室")
    out.append(
        f"- 数据量：{overview.get('answers', 0)} 条回答 / {overview.get('sources', 0)} 条信源"
    )
    out.append("")

    # ------------------------------------------------------------ 01 分析说明
    out.append("## 01 分析说明")
    out.append("")
    out.append("### 报告概述")
    out.append("")
    platform_names = "、".join(_platform(p.get("name", "")) for p in platforms)
    out.append(
        f"本报告基于{name}在 {overview.get('platforms', 0)} 个主流 AI 搜索平台"
        f"（{platform_names}）的表现数据，通过 {overview.get('questions', 0)} 个问题的采集，"
        f"获得 {overview.get('answers', 0)} 条 AI 回答数据，覆盖 {overview.get('domains', 0)} "
        f"个信源站点，分析其在 AI 搜索生态中的{kind}表现与竞争位置。"
    )
    out.append("")

    out.append("### 数据概况")
    out.append("")
    out.append(
        _table(
            ["指标类型", "数值", "说明"],
            [
                ["数据总量", f"{overview.get('answers', 0)} 条", "AI 回答总数"],
                ["关键词数量", f"{overview.get('questions', 0)} 个", "覆盖各维度的检测问题"],
                ["AI 平台数量", f"{overview.get('platforms', 0)} 个", platform_names or "—"],
                ["核心竞品数量", f"{v2.get('competitor_total', 0)} 个", "AI 答案中出现过的同行业品牌"],
                [
                    "信源数量",
                    f"{overview.get('sources', 0)} 个",
                    f"去重后的引用链接，分布在 {overview.get('domains', 0)} 个站点",
                ],
                ["数据完整性", _pct(overview.get("integrity")), "有效答案 ÷ 计划答案"],
            ],
        )
    )
    out.append("")

    out.append("### 核心指标定义")
    out.append("")
    out.append(
        _table(
            ["指标名称", "定义说明", "计算方式"],
            [
                ["可见度", "目标出现在多少条 AI 回答中", "提及目标的答案数 ÷ 有效答案数"],
                ["推荐度", "目标进入可排序推荐名单、并给出明确位次的比例", "带位次的答案数 ÷ 有效答案数"],
                ["信源占比", "目标相关引用在全部引用中的比例", "目标相关引用数 ÷ 总引用数"],
                ["Top1 / Top3 / Top5 占比", "目标排在相应位次的答案比例", "目标进该位次的答案数 ÷ 有效答案数"],
                ["AI 回答数", "各平台成功返回的答案总数", "直接统计"],
            ],
        )
    )
    out.append("")

    queries = payload.get("queries") or []
    if queries:
        out.append("### 问题列表")
        out.append("")
        out.append(
            f"按维度分组，共 {len(queries)} 条。每次采样都用这些问题原样提问，检索词由平台自己规划。"
        )
        out.append("")
        groups: list[tuple[str, list[str]]] = []
        for item in queries:
            key = item.get("cluster") or "未分类"
            for cluster, texts in groups:
                if cluster == key:
                    texts.append(item.get("text") or "")
                    break
            else:
                groups.append((key, [item.get("text") or ""]))
        for cluster, texts in groups:
            out.append(f"**{cluster}**（{len(texts)} 条）")
            out.append("")
            for index, text in enumerate(texts, 1):
                out.append(f"{index}. {text}")
            out.append("")

    # ------------------------------------------------------------ 02 数据总览
    out.append("## 02 数据总览")
    out.append("")
    out.append("### 六大核心指标")
    out.append("")
    out.append(
        _table(
            ["指标", "数值", "口径"],
            [
                ["可见度", _pct(metrics.get("visibility")), "目标出现的答案占比"],
                ["推荐度", _pct(metrics.get("recommend")), "进入推荐名单的占比"],
                ["信源占比", _pct(metrics.get("source_share")), "目标相关引用占全部引用"],
                ["Top1 占比", _pct(metrics.get("top1")), "目标排第 1 的答案占比"],
                ["Top3 占比", _pct(metrics.get("top3")), "目标进前 3 的答案占比"],
                ["Top5 占比", _pct(metrics.get("top5")), "目标进前 5 的答案占比"],
            ],
        )
    )
    out.append("")

    if dimensions:
        out.append("### 分维度表现")
        out.append("")
        out.append(
            _table(
                ["维度", "可见度", "答案数"],
                [[d.get("name", ""), _pct(d.get("visibility")), str(d.get("answers", 0))] for d in dimensions],
            )
        )
        out.append("")
        out.append("条长为可见度，右侧为该维度答案数。")
        out.append("")

    if platforms:
        out.append("### AI 平台详细表现")
        out.append("")
        out.append(
            _table(
                ["平台", "可见度", "推荐度", "信源量占比", "Top1", "Top3", "Top5"],
                [
                    [
                        _platform(p.get("name", "")),
                        _pct(p.get("visibility")),
                        _pct(p.get("recommend")),
                        _pct(p.get("source_share")),
                        _pct(p.get("top1")),
                        _pct(p.get("top3")),
                        _pct(p.get("top5")),
                    ]
                    for p in platforms
                ],
            )
        )
        out.append("")
        out.append("信源量占比 = 该平台答案引用的条目数 ÷ 全部引用数，反映它检索的密度。")
        out.append("")

    # ------------------------------------------------------------ 03 竞品分析
    if metrics or competitors:
        out.append("## 03 竞品分析")
        out.append("")
        out.append(f"共 {v2.get('competitor_total', 0)} 个品牌被提及。")
        out.append("")
        out.append(f"### {name} 与核心竞品对比")
        out.append("")
        rows = [
            [
                f"{name}（检测对象）",
                _pct(metrics.get("visibility")),
                _pct(metrics.get("recommend")),
                _pct(metrics.get("source_share")),
                _pct(metrics.get("top1")),
                _pct(metrics.get("top3")),
                _pct(metrics.get("top5")),
            ]
        ]
        rows += [
            [
                c.get("brand", ""),
                _pct(c.get("visibility")),
                _pct(c.get("recommend")),
                _pct(c.get("source_share")),
                _pct(c.get("top1")),
                _pct(c.get("top3")),
                _pct(c.get("top5")),
            ]
            for c in competitors[:5]
        ]
        out.append(_table(["品牌", "可见度", "推荐度", "信源占比", "Top1", "Top3", "Top5"], rows))
        out.append("")

    competition = narrative.get("competition") or {}
    if competition:
        out.append("### 竞争分析洞察")
        out.append("")
        out.append(f"**竞争现状**　{competition.get('status') or '—'}")
        out.append("")
        for index, item in enumerate(competition.get("focus") or [], 1):
            out.append(f"{index}. {item}")
        out.append("")

    # ------------------------------------------------------------ 04 平台分析
    if platforms:
        out.append("## 04 平台分析")
        out.append("")
        best = platforms[0]
        out.append(f"最佳表现：{_platform(best.get('name', ''))}")
        out.append("")
        out.append("### 各平台详细表现")
        out.append("")
        out.append(
            _table(
                ["平台", "AI 回答数", "可见度", "推荐度", "Top1 占比"],
                [
                    [
                        _platform(p.get("name", "")),
                        str(p.get("answers", 0)),
                        _pct(p.get("visibility")),
                        _pct(p.get("recommend")),
                        _pct(p.get("top1")),
                    ]
                    for p in platforms
                ],
            )
        )
        out.append("")

        total_answers = sum(p.get("answers", 0) or 0 for p in platforms) or 1
        out.append("### 平台数据分布")
        out.append("")
        for p in platforms:
            share = (p.get("answers", 0) or 0) / total_answers * 100
            out.append(f"- {_platform(p.get('name', ''))}：{p.get('answers', 0)} 条（{share:.1f}%）")
        out.append("")

        platform_note = narrative.get("platform") or {}
        if platform_note:
            out.append("### 平台生态分析")
            out.append("")
            if platform_note.get("eco"):
                out.append(str(platform_note["eco"]))
                out.append("")
            if platform_note.get("best"):
                out.append(f"- **最佳平台**：{platform_note['best']}")
            if len(platforms) > 1:
                worst = platforms[-1]
                out.append(
                    f"- **最弱平台**：{_platform(worst.get('name', ''))}（可见度 {_pct(worst.get('visibility'))}）"
                )
            if platform_note.get("advice"):
                out.append(f"- **优化建议**：{platform_note['advice']}")
            out.append("")

    # ------------------------------------------------------------ 05 多维分析
    if dimensions:
        out.append("## 05 多维分析")
        out.append("")
        out.append(f"{len(dimensions)} 个维度。同一套核心指标在不同维度上的落差，就是内容供给的缺口所在。")
        out.append("")
        out.append("### 各维度核心指标")
        out.append("")
        out.append(
            _table(
                ["维度", "答案数", "可见度", "推荐度", "信源占比", "Top1", "Top3", "Top5"],
                [
                    [
                        d.get("name", ""),
                        str(d.get("answers", 0)),
                        _pct(d.get("visibility")),
                        _pct(d.get("recommend")),
                        _pct(d.get("source_share")),
                        _pct(d.get("top1")),
                        _pct(d.get("top3")),
                        _pct(d.get("top5")),
                    ]
                    for d in dimensions
                ],
            )
        )
        out.append("")
        out.append("可见度 0 的维度属于纯缺口：这一维度里 AI 一次都没提到目标。")
        out.append("")

        out.append("### 维度洞察")
        out.append("")
        for d in dimensions:
            visibility = float(d.get("visibility") or 0)
            line = (
                f"- **{d.get('name', '')}**：共 {d.get('answers', 0)} 条答案，"
                f"可见度 {_pct(d.get('visibility'))}、推荐度 {_pct(d.get('recommend'))}、"
                f"Top3 {_pct(d.get('top3'))}"
            )
            if d.get("avg_rank"):
                line += f"（平均位次 {_num(d.get('avg_rank'))}）"
            line += "。"
            if visibility >= 60:
                line += "这一维度已经能稳定被提及，重点是守住位次。"
            elif visibility > 0:
                line += f"离基准 60% 还差 {max(0, 60 - visibility):.1f} 个百分点，属于可争取的缺口。"
            else:
                line += "AI 在这个维度完全没提到目标，属于要先补内容供给的硬缺口。"
            leaders = d.get("leaders") or []
            if leaders:
                line += f"目前占位的是 {'、'.join(leaders)}。"
            out.append(line)
        out.append("")

    # ------------------------------------------------------------ 06 信源分布
    if source_platforms:
        out.append("## 06 信源分布")
        out.append("")
        out.append(f"{overview.get('domains', 0)} 个站点 · {overview.get('sources', 0)} 条引用。")
        out.append("")
        out.append("### Top 10 信源平台")
        out.append("")
        headers = ["信源平台", "类型", "总信源数", f"{name} 占比"] + top_competitors
        rows = []
        for row in source_platforms[:10]:
            by_brand = {item.get("brand"): item for item in (row.get("competitors") or [])}
            rows.append(
                [
                    row.get("platform", ""),
                    _type(row.get("type", "")),
                    str(row.get("count", 0)),
                    _pct(row.get("target_ratio")),
                ]
                + [
                    _pct(by_brand[brand].get("ratio")) if brand in by_brand else "—"
                    for brand in top_competitors
                ]
            )
        out.append(_table(headers, rows))
        out.append("")
        out.append(
            f"占比 = 该平台的引用中，出现在「提及该品牌答案」里的比例。目标占比为 0，"
            f"说明这个平台一次都没引用到与{name}相关的内容。"
        )
        out.append("")

        charts = []
        for p in platforms:
            items = [
                item for item in (p.get("source_top") or []) if item.get("platform") not in LONG_TAIL
            ][:8]
            if items:
                charts.append((_platform(p.get("name", "")), items))
        if charts:
            out.append("### 各平台信源分布")
            out.append("")
            out.append("每个 AI 平台单独一列，取它引用最多的信源平台（不含长尾站点）。")
            out.append("")
            for platform_label, items in charts:
                total = sum(item.get("count", 0) or 0 for item in items)
                out.append(f"**{platform_label}**（{total} 条引用）")
                out.append("")
                for item in items:
                    out.append(f"- {item.get('platform', '')}：{item.get('count', 0)} 条")
                out.append("")

    source_note = narrative.get("source") or {}
    if source_note:
        out.append("### 信源分析洞察")
        out.append("")
        if source_note.get("strength"):
            out.append(f"**优势信源**　{source_note['strength']}")
            out.append("")
        if source_note.get("opportunity"):
            out.append(f"**信源机会**　{source_note['opportunity']}")
            out.append("")

    # ------------------------------------------------------------ 07 策略建议
    diagnosis = narrative.get("diagnosis") or {}
    strategy = narrative.get("strategy") or {}
    if diagnosis or strategy:
        out.append("## 07 策略建议")
        out.append("")
        if diagnosis:
            out.append("### 核心问题诊断")
            out.append("")
            if diagnosis.get("challenge"):
                out.append(f"**关键挑战**　{diagnosis['challenge']}")
                out.append("")
            if diagnosis.get("opportunity"):
                out.append(f"**机会点**　{diagnosis['opportunity']}")
                out.append("")
        if strategy:
            out.append("### 整体优化策略")
            out.append("")
            for key, label in (("short", "短期 · 1 个月内"), ("mid", "中期 · 1–3 个月"), ("long", "长期 · 3–6 个月")):
                if strategy.get(key):
                    out.append(f"**{label}**")
                    out.append("")
                    out.append(str(strategy[key]))
                    out.append("")
            for key, label in (
                ("source_layout", "信源布局"),
                ("moat", "竞争壁垒"),
                ("benchmark", "标杆地位"),
            ):
                if strategy.get(key):
                    out.append(f"**{label}**　{strategy[key]}")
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
