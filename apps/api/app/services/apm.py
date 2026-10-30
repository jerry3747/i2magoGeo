"""进程内的请求延迟采样。

单进程部署（scripts/start-all.ps1 只起一个 uvicorn），所以用 deque 就够，
零依赖、不占网络往返。将来若改成 --workers N，把 record/snapshot 换成 Redis
List 即可，接口不变。
"""

import time
from collections import deque

# (时间戳, 方法, 路径, 状态码, 毫秒)
_samples: deque = deque(maxlen=1000)

# 轮询接口会把延迟统计稀释掉，不计入。
SKIP_PATHS = ("/api/admin/monitor", "/api/account")


def record(method: str, path: str, status: int, ms: float) -> None:
    _samples.append((time.time(), method, path, status, ms))


def _percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * ratio))))
    return round(ordered[index], 1)


def snapshot(minutes: int = 5) -> dict:
    cutoff = time.time() - minutes * 60
    rows = [row for row in _samples if row[0] >= cutoff]
    durations = [row[4] for row in rows]
    errors: dict[str, int] = {}
    for row in rows:
        if row[3] >= 400:
            key = str(row[3])
            errors[key] = errors.get(key, 0) + 1
    window = max(1.0, min(minutes * 60, (time.time() - rows[0][0]) if rows else minutes * 60))
    return {
        "count": len(rows),
        "p50": _percentile(durations, 0.5),
        "p95": _percentile(durations, 0.95),
        "max": round(max(durations), 1) if durations else 0.0,
        "rps": round(len(rows) / window, 2),
        "errors_by_status": errors,
        "window_minutes": minutes,
    }


def top_paths(limit: int = 5) -> list[dict]:
    """按平均耗时排的接口 Top N，用来发现哪个接口在拖后腿。"""
    buckets: dict[tuple[str, str], list[float]] = {}
    for _ts, method, path, _status, ms in _samples:
        key = (method, path)
        buckets.setdefault(key, []).append(ms)
    rows = [
        {"method": method, "path": path, "count": len(values), "avg_ms": round(sum(values) / len(values), 1)}
        for (method, path), values in buckets.items()
    ]
    rows.sort(key=lambda item: item["avg_ms"], reverse=True)
    return rows[:limit]


def process_metrics() -> dict:
    """CPU / 内存。psutil 缺失时返回 null，页面显示「—」，绝不 500。"""
    try:
        import psutil  # type: ignore
    except ImportError:
        return {"available": False, "cpu_percent": None, "rss_mb": None, "threads": None}

    process = psutil.Process()
    with process.oneshot():
        return {
            "available": True,
            "cpu_percent": round(process.cpu_percent(interval=None), 1),
            "rss_mb": round(process.memory_info().rss / 1024 / 1024, 1),
            "threads": process.num_threads(),
        }


def system_metrics() -> dict:
    try:
        import psutil  # type: ignore
    except ImportError:
        return {"available": False}

    return {
        "available": True,
        "cpu_percent": round(psutil.cpu_percent(interval=None), 1),
        "memory_percent": round(psutil.virtual_memory().percent, 1),
        "load": [round(value, 2) for value in (psutil.getloadavg() if hasattr(psutil, "getloadavg") else ())],
    }
