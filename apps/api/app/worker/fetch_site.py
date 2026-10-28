"""抓取用户提交的公开官网。优先用 DeepSeek Fetch 渲染，抓不到才退回原生 HTTP。

DeepSeek Fetch 由 DeepSeek 的渲染引擎出 Markdown，能处理 JS 站点；
原生 HTTP 只适合做文本页，抓 JS 官网基本拿不到内容。
"""

import re
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.config import get_settings

PAGE_TIMEOUT = 10


async def deepseek_fetch(url: str) -> dict:
    """用 DeepSeek 的 /v1/tools/fetch 抓一个页面，返回 {ok, text, pages}。

    失败（密钥缺失、目标拒绝、非 200）返回 ok=False，调用方决定退回原生抓取。
    """
    settings = get_settings()
    if not settings.deepseek_api_key:
        return {"ok": False, "text": "", "pages": []}
    if not url.lower().startswith(("http://", "https://")):
        return {"ok": False, "text": "", "pages": []}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                "https://api.deepseek.com/v1/tools/fetch",
                headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
                json={"url": url[:8192]},
            )
    except httpx.HTTPError:
        return {"ok": False, "text": "", "pages": []}
    if response.status_code != 200:
        return {"ok": False, "text": "", "pages": []}
    payload = response.json()
    text = (payload.get("content") or "").strip()
    if not text:
        return {"ok": False, "text": "", "pages": []}
    title = str(payload.get("title") or "").strip()
    return {"ok": True, "text": text[:12000], "pages": [{"url": url, "title": title}]}
LINK_RE = re.compile(r'href=["\']([^"\']+)["\']', re.IGNORECASE)


def _host(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


async def fetch_site(url: str) -> dict:
    """返回 {ok, text, pages}。失败不向外扩散成通用爬虫。"""
    if not url.lower().startswith(("http://", "https://")):
        return {"ok": False, "text": "", "pages": []}
    origin = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    robots = RobotFileParser()
    try:
        async with httpx.AsyncClient(timeout=PAGE_TIMEOUT, follow_redirects=True) as client:
            robot_response = await client.get(urljoin(origin, "/robots.txt"))
            if robot_response.status_code == 200:
                robots.parse(robot_response.text.splitlines())
            if not _allowed(robots, url):
                return {"ok": False, "text": "", "pages": []}
            pages = []
            first = await _read(client, url, robots)
            if first:
                pages.append(first)
            if first:
                for link in _links(first["html"], origin)[:5]:
                    page = await _read(client, link, robots)
                    if page:
                        pages.append(page)
    except httpx.HTTPError:
        return {"ok": False, "text": "", "pages": []}
    text = "\n".join(page["text"] for page in pages)[:12000]
    return {"ok": bool(text), "text": text, "pages": [{"url": page["url"], "title": page["title"]} for page in pages]}


def _allowed(robots: RobotFileParser, url: str) -> bool:
    try:
        return robots.can_fetch("i2magoGeo", url)
    except Exception:
        return True


async def _read(client: httpx.AsyncClient, url: str, robots: RobotFileParser) -> dict | None:
    if not _allowed(robots, url):
        return None
    try:
        response = await client.get(url)
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    content_type = response.headers.get("content-type", "")
    if "html" not in content_type and "text" not in content_type:
        return None
    if _host(str(response.url)) != _host(url):
        return None
    html = response.text
    title = ""
    matched = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    if matched:
        title = re.sub(r"\s+", " ", matched.group(1)).strip()
    text = re.sub(r"(?is)<script.*?>.*?</script>|<style.*?>.*?</style>", " ", html)
    text = re.sub(r"(?is)<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return {"url": str(response.url), "title": title, "text": text[:4000], "html": html}


def _links(html: str, origin: str) -> list[str]:
    found = []
    host = _host(origin)
    for href in LINK_RE.findall(html or ""):
        absolute = urljoin(origin, href)
        if _host(absolute) != host:
            continue
        if absolute.startswith(("mailto:", "javascript:")):
            continue
        if absolute not in found:
            found.append(absolute)
    return found
