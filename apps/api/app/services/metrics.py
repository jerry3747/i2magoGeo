"""报告指标。分母是有效答案数，分子来自已解析的提及。"""

from collections import defaultdict


def _ratio(num: int, den: int) -> dict | None:
    if den <= 0:
        return None
    return {"num": num, "den": den, "ratio": num / den}


def _sample_flags(sample: dict) -> dict:
    mentions = sample.get("mentions") or []
    target_ranks = [item["rank"] for item in mentions if item.get("is_target") and item.get("rank")]
    return {
        "target": any(item.get("is_target") for item in mentions),
        "top": {rank: rank in target_ranks for rank in (1, 2, 3)},
        "ordered": any(item.get("rank") for item in mentions),
        "any_brand": any(item.get("brand_name") for item in mentions),
        "category_hit": bool(sample.get("category_hit")),
        "brands": {},
    }


def _brand_presence(sample: dict) -> dict:
    """每个品牌在一条答案里只保留最靠前的位次。"""
    best: dict[str, int | None] = {}
    for item in sample.get("mentions") or []:
        name = (item.get("brand_name") or "").strip()
        if not name:
            continue
        rank = item.get("rank")
        if name not in best:
            best[name] = rank
            continue
        current = best[name]
        if rank and (current is None or rank < current):
            best[name] = rank
    return best


def brand_metrics(samples: list[dict]) -> dict:
    den = len(samples)
    mention = top1 = top2 = top3 = ordered = 0
    for sample in samples:
        flags = _sample_flags(sample)
        mention += int(flags["target"])
        top1 += int(flags["top"][1])
        top2 += int(flags["top"][2])
        top3 += int(flags["top"][3])
        ordered += int(flags["ordered"])
    return {
        "brand_mention": _ratio(mention, den),
        "top1": _ratio(top1, den),
        "top2": _ratio(top2, den),
        "top3": _ratio(top3, den),
        "ordered_ratio": _ratio(ordered, den),
    }


def category_metrics(samples: list[dict]) -> dict:
    den = len(samples)
    any_brand = 0
    target = 0
    # 目标的位次命中：Top1 指的是检测对象排在第一位的答案数，
    # 不是「全品类排第一的那个品牌」。
    target_top = {1: 0, 2: 0, 3: 0}
    category_hit = 0
    ordered = 0
    brand_counts: dict[str, int] = defaultdict(int)
    brand_is_target: dict[str, bool] = {}
    rank_counts: dict[int, dict[str, int]] = {1: defaultdict(int), 2: defaultdict(int), 3: defaultdict(int)}
    first_seen: dict[str, int] = {}
    for index, sample in enumerate(samples):
        presence = _brand_presence(sample)
        if presence:
            any_brand += 1
        if sample.get("category_hit"):
            category_hit += 1
        if any(rank for rank in presence.values()):
            ordered += 1
        for item in sample.get("mentions") or []:
            name = (item.get("brand_name") or "").strip()
            if name and item.get("is_target"):
                brand_is_target[name] = True
        flags = _sample_flags(sample)
        if flags["target"]:
            target += 1
        for rank in (1, 2, 3):
            if flags["top"][rank]:
                target_top[rank] += 1
        for name, rank in presence.items():
            brand_counts[name] += 1
            first_seen.setdefault(name, index)
            if rank in (1, 2, 3):
                rank_counts[rank][name] += 1

    def pick(rank: int) -> tuple[str | None, dict | None]:
        """该位次上最常出现的品牌，仅用于「谁占了这个位次」的说明。"""
        bucket = rank_counts[rank]
        if not bucket:
            return None, None
        winner = sorted(bucket, key=lambda name: (-bucket[name], -brand_counts[name], first_seen[name], name))[0]
        return winner, _ratio(bucket[winner], den)

    top_names = {}
    leader = {}
    for rank, key in ((1, "top1"), (2, "top2"), (3, "top3")):
        name, ratio = pick(rank)
        top_names[key] = name
        # 该位次的实际占据者，用于说明「这个位次现在被谁占了」。
        leader[key] = {"brand": name, **(ratio or {})}

    ranking = []
    for name, count in sorted(brand_counts.items(), key=lambda item: (-item[1], first_seen[item[0]], item[0])):
        ranking.append(
            {
                "brand": name,
                "mention": _ratio(count, den),
                "top1_count": rank_counts[1][name],
                "top2_count": rank_counts[2][name],
                "top3_count": rank_counts[3][name],
                # 目标品牌与竞品在排行榜里要能区分开。
                "is_target": bool(brand_is_target.get(name)),
            }
        )
    return {
        # 检测对象本身的指标。Top1/2/3 指的是对象自己排在该位次的答案数，
        # 不是「全品类排第一的那个品牌」。
        "target_mention": _ratio(target, den),
        "top1": _ratio(target_top[1], den),
        "top2": _ratio(target_top[2], den),
        "top3": _ratio(target_top[3], den),
        "brand_presence": _ratio(any_brand, den),
        "category_mention": _ratio(category_hit, den),
        "ordered_ratio": _ratio(ordered, den),
        # 每个位次当前被谁占据，用于「这个位置现在是谁的」。
        "top_brands": top_names,
        "rank_leader": leader,
        "ranking": ranking,
    }


def delta_points(baseline: dict | None, current: dict | None) -> float | None:
    if not baseline or not current or not baseline.get("den") or not current.get("den"):
        return None
    return (current["num"] / current["den"] - baseline["num"] / baseline["den"]) * 100


def slice_samples(samples: list[dict], key: str, value: str) -> list[dict]:
    return [sample for sample in samples if sample.get(key) == value]
