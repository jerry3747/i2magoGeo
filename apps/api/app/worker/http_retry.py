"""带退避的出站请求。缺密钥不重试。"""

import asyncio

import httpx

from app.config import get_settings


class FatalProviderError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class RetryableProviderError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


async def with_retry(action):
    delays = (0, 2, 8)
    last = None
    for delay in delays:
        if delay and get_settings().app_env != "test":
            await asyncio.sleep(delay)
        try:
            return await action()
        except RetryableProviderError as exc:
            last = exc
        except httpx.TimeoutException:
            last = RetryableProviderError("timeout")
        except httpx.TransportError:
            last = RetryableProviderError("transport")
    if last:
        raise last
    raise FatalProviderError("provider_failed")


def raise_for_status(response: httpx.Response) -> None:
    if response.status_code == 429 or response.status_code >= 500:
        raise RetryableProviderError(f"http_{response.status_code}")
    if response.status_code >= 400:
        raise FatalProviderError(f"http_{response.status_code}")


def empty_result() -> dict:
    return {"title": "", "url": "", "snippet": "", "source_name": "", "published_at": "", "raw": {}}


def normalize_result(raw: dict) -> dict:
    return {
        "title": str(raw.get("title") or ""),
        "url": str(raw.get("url") or raw.get("link") or ""),
        "snippet": str(raw.get("snippet") or raw.get("summary") or raw.get("passage") or raw.get("text") or ""),
        "source_name": str(raw.get("source_name") or raw.get("site_name") or raw.get("site") or ""),
        "published_at": str(raw.get("published_at") or raw.get("date") or ""),
        "raw": raw,
    }
