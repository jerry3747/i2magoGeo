"""检测任务状态机。工作器按当前状态推进，重复投递不覆盖已成功的采样。"""

import asyncio
import logging
import os
import time
from datetime import timedelta
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import Cognition, Mention, Query, QuerySet, Report, Sample, Subject, Task, utcnow
from app.queue import redis_client
from app.quota import settle
from app.services import ratelimit, usage
from app.services.classify import classify_input, decide_intent
from app.services.extract import category_hit_in, consolidate_brand_names, extract_mentions_batch
from app.services.parse_answer import is_refusal
from app.services.queries import (
    accept_brand_questions,
    accept_questions,
    brand_dimension_counts,
    dimension_counts,
    valid_category_aliases,
)
from app.worker.drafting import build_drafts
from app.worker.fetch_site import deepseek_fetch, fetch_site
from app.worker.http_retry import FatalProviderError, with_retry
from app.worker.llm import (
    INTENT_SYSTEM,
    deepseek_json,
    load_brand_query_prompt,
    load_query_prompt,
)
from app.worker.providers import default_providers
from app.worker.reporting import finish_report

logger = logging.getLogger("i2mago.worker")
TERMINAL = {"completed", "partial", "failed", "cancelled"}
AWAIT_HOURS = 24
# 任务锁的存活时间。比单任务最长耗时留足余量；进程崩了靠 TTL 自愈。
TASK_LOCK_TTL = 3600

# 任务状态 → 工作步骤。用于失败时标注真正出错的那一步。
STATUS_STEP = {
    "queued": "running_intent",
    "running_intent": "running_intent",
    "running_cognition": "running_cognition",
    "running_queries": "running_queries",
    "running_sampling": "running_sampling",
    "running_stats": "running_stats",
    "running_report": "running_report",
}


class StepFailed(Exception):
    def __init__(self, step: str, code: str):
        self.step = step
        self.code = code
        super().__init__(code)


async def run_task(task_id: str, providers=None, llm=None) -> None:
    """多 worker 并行消费时的入口：先抢任务锁，抢到才处理。

    队列本身是 brpop，同一条消息只会被一个进程取走；但「重试」「恢复」这类操作
    可能把同一个任务再投一次，那时两个 worker 会同时跑同一单，样本和提及会互相
    覆盖。锁的 TTL 兜住进程崩溃的情况，不需要额外清理。
    """
    client = redis_client()
    lock_key = f"i2mago:lock:task:{task_id}"
    if not client.set(lock_key, str(os.getpid()), nx=True, ex=TASK_LOCK_TTL):
        logger.info("任务 %s 已在其它 worker 处理中，跳过", task_id[:8])
        return
    try:
        await _run_task(task_id, providers, llm)
    finally:
        try:
            client.delete(lock_key)
        except Exception:
            logger.warning("释放任务锁失败 %s", task_id[:8], exc_info=True)


async def _run_task(task_id: str, providers=None, llm=None) -> None:
    llm = llm or deepseek_json
    providers = providers or default_providers()
    # 让内部模型（认知/出题/抽取/洞察）的消耗也能记到这个任务上。
    usage.bind_task(task_id)
    for _ in range(8):
        db = SessionLocal()
        try:
            task = db.get(Task, task_id)
            if not task or task.status in TERMINAL or task.status == "awaiting_confirmation":
                return
            status = task.status
        finally:
            db.close()
        # 当前状态对应的工作步骤。失败时要标在真正出错的那一步，
        # 否则「意图识别」失败会被记成「多平台采样失败」。
        step = STATUS_STEP.get(status, "running_intent")
        try:
            if status in {"queued", "running_intent"}:
                await step_intent(task_id, llm)
            elif status == "running_cognition":
                await step_cognition(task_id, llm, providers)
            elif status == "running_queries":
                await step_queries(task_id, llm)
            elif status == "running_sampling":
                await step_sampling(task_id, providers)
            elif status == "running_stats":
                await step_stats(task_id, llm)
            elif status == "running_report":
                await step_report(task_id)
            else:
                return
        except StepFailed as exc:
            _fail(task_id, exc.step, exc.code)
            return
        except Exception as exc:
            logger.exception("任务步骤失败 task=%s", task_id)
            # 保留底层错误码（如 http_402 余额不足），界面才能说清楚原因。
            code = getattr(exc, "code", "") or "step_failed"
            _fail(task_id, step, code)
            return


async def run_draft(report_id: str) -> None:
    usage.bind_role("draft")
    db = SessionLocal()
    try:
        report = db.get(Report, report_id)
        if not report:
            return
        task = db.get(Task, report.task_id)
        if not task:
            return
        from app.models import Draft

        if db.query(Draft).filter(Draft.report_id == report.id).count():
            return
        from app.worker.llm import deepseek_json

        await build_drafts(db, report, task.user_id, deepseek_json)
        db.commit()
    finally:
        db.close()


def expire_confirmations() -> None:
    """确认超时清理。多 worker 时只有抢到锁的那个执行，避免 N 份重复查询。"""
    client = redis_client()
    if not client.set("i2mago:lock:expire", str(os.getpid()), nx=True, ex=60):
        return
    db = SessionLocal()
    try:
        cutoff = utcnow() - timedelta(hours=AWAIT_HOURS)
        rows = db.query(Task).filter(Task.status == "awaiting_confirmation", Task.created_at < cutoff).all()
        for task in rows:
            task.status = "cancelled"
            task.finished_at = utcnow()
            settle(db, task.user_id, task.id, "refund")
        db.commit()
    finally:
        db.close()


async def step_intent(task_id: str, llm) -> None:
    usage.bind_role("intent")
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        subject = db.get(Subject, task.subject_id)
        task.status = "running_intent"
        db.commit()
        rule_type, _hint = classify_input(subject.input_text)
        model = await llm(
            INTENT_SYSTEM,
            f"规则初判：{rule_type}\n用户输入：{subject.input_text}",
        )
        final_type, conflict, note = decide_intent(rule_type, model if isinstance(model, dict) else {"unavailable": True})
        meta = dict(task.meta or {})
        meta["intent_note"] = note
        meta["intent_rule"] = rule_type
        if conflict:
            meta["conflict_reason"] = note
            task.meta = meta
            task.status = "awaiting_confirmation"
        else:
            # 判定结果必须落到主体上：品牌检测和品类检测走的是两条不同的认知与
            # 出题路径，类型只写进 meta 而不改 subject，等于白判。
            if subject.detected_type != final_type:
                meta["intent_switched"] = f"{subject.detected_type} -> {final_type}"
                subject.detected_type = final_type
            task.meta = meta
            task.status = "running_cognition"
        db.commit()
    finally:
        db.close()


async def step_cognition(task_id: str, llm, providers) -> None:
    usage.bind_role("cognition")
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        subject = db.get(Subject, task.subject_id)
        detected = subject.detected_type
        official = subject.official_url or ""
    finally:
        db.close()

    site = {"ok": False, "text": "", "pages": []}
    if detected == "brand" and official:
        # 品牌检测的官网用 DeepSeek Fetch 渲染，JS 站才能拿到正文。
        # 抓不到才退回原生 HTTP（对纯文本页够用）。
        site = await deepseek_fetch(official)
        if not site.get("ok"):
            site = await fetch_site(official)

    snippets = await _public_snippets(subject_text(db_subject_text(task_id)), providers)
    # 品牌检测的认知必须建立在真实材料上：官网正文和公开检索摘录都没有，
    # 就只能从链接本身猜，猜出来的 category/行业会把后面 30 条问题全带偏。
    # 这种情况直接停在这一步，别继续往下跑。
    if detected == "brand" and not site.get("text") and not snippets:
        raise StepFailed("running_cognition", "cognition_no_material")
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        subject = db.get(Subject, task.subject_id)
        if detected == "brand":
            # 品牌认知只需要知道品牌是干什么的：行业、主营业务、优势。
            # 不需要抠具体产品——泛类问题围绕主营业务品类来设计就够了。
            system = (
                "只输出 JSON。提取 brand_names、company_names、industry、main_business、strengths、category、parent_category、category_aliases、region、proof_points。"
                "industry 是品牌所属行业（如「品牌营销服务」「个护电器」）。"
                "main_business 是品牌主营业务（一句话，如「为消费品牌提供品牌策略与整合营销服务」）。"
                "strengths 是品牌优势（技术、定位、口碑，最多 3 条，来自材料不要编）。"
                "category 是品牌所从事业务对外的行业或品类叫法，用来设计泛类问题："
                "服务型公司用行业叫法（「品牌营销公司」「电商代运营公司」），消费品用品类叫法（「剃须刀」「冰感湿巾」）。"
                "category 不是产品型号，也不要写到具体产品参数层面。"
                "parent_category 是更宽一层，category_aliases 是用户和 AI 都可能用的叫法。"
                "region 是公司所在地或主要服务地区（如「广州」「广东」「全国」），材料里没有就留空字符串，不要猜。"
                "proof_points 只能来自用户材料和给出的网页摘录。信息不足时写入 assumptions，不要编造资质、销量和客户。"
            )
        else:
            system = (
                "只输出 JSON。提取 brand_names、company_names、product_names、exclusive_terms、category、parent_category、category_aliases、proof_points。"
                "category 取用户输入去掉品牌名与公司名后剩下的部分，不要自己加限定语。"
                "输入「博朗剃须刀」→「剃须刀」，不是「电动剃须刀」，也不是「往复式电动剃须刀」；"
                "输入「维达冰感湿巾」→「冰感湿巾」。电动、往复式、便携、男士这些都是限定语，加上去会把品类收窄。"
                "parent_category 是比 category 更宽一层，例如「剃须刀」的 parent_category 是「男士理容电器」，「冰感湿巾」的是「湿巾」。"
                "category_aliases 给出用户和 AI 都可能用的叫法，可以包含带限定语的常见说法，例如「剃须刀」的别名有「电动剃须刀」「刮胡刀」。"
                "具体品类不要放进 product_names 或 exclusive_terms。"
                "category_aliases 只能是同一件东西的叫法，例如冰感湿巾的别名是凉感湿巾、降温湿巾、清凉湿巾。"
                "便携、抽取、独立装只是包装；止汗、消毒、卸妆是另一种用途；冰巾和冰毛巾是另一种产品。这些都不要写入 category_aliases。"
                "proof_points 只能来自用户材料和给出的网页摘录。信息不足时写入 assumptions，不要编造资质、销量和客户。"
            )
        model = await llm(system, _cognition_user(subject, site, snippets))
        # 认知必须基于真实材料：模型不可用、且既没有官网正文也没有检索摘录时，
        # 不能往下走——那等于拿空认知去设计问题，后面全白跑。
        if (not isinstance(model, dict) or model.get("unavailable")) and not (site.get("text") or snippets):
            raise StepFailed("running_cognition", "cognition_llm_unavailable")
        payload = _merge_cognition(subject, site, snippets, model if isinstance(model, dict) else {"unavailable": True})
        # 没有品类/行业就设计不出合格问题，宁可停在这里。
        if not (payload.get("category") or payload.get("industry")):
            raise StepFailed("running_cognition", "cognition_no_category")
        if not (subject.input_text or site.get("text") or snippets):
            raise StepFailed("running_cognition", "no_source_text")
        subject.display_name = payload["display_name"][:200]
        db.query(Cognition).filter(Cognition.task_id == task.id).delete()
        db.add(Cognition(task_id=task.id, payload=payload))
        task.status = "running_queries"
        db.commit()
    finally:
        db.close()


def db_subject_text(task_id: str) -> str:
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        subject = db.get(Subject, task.subject_id)
        return subject.input_text
    finally:
        db.close()


def subject_text(value: str) -> str:
    return value


async def _public_snippets(text: str, providers) -> list[dict]:
    """品类或品牌认知各平台一轮检索，不写入采样表。"""
    snippets = []
    for provider in providers:
        try:
            # 新签名只有一个检索词：检索词由模型自己规划，这里只是给认知补公开材料。
            results = await with_retry(lambda provider=provider: provider.search(text[:128]))
        except Exception as exc:
            # 单平台失败不连坐，但必须留痕——签名对不上这种代码问题
            # 曾经被这句静默吞掉，导致认知在没有材料的情况下继续往下跑。
            logger.warning("认知阶段检索失败 %s：%s", getattr(provider, "name", "?"), exc)
            continue
        for item in results[:3]:
            if item.get("url") and item.get("snippet"):
                snippets.append({"text": item["snippet"][:300], "url": item["url"], "verified": True})
    return snippets


async def step_queries(task_id: str, llm) -> None:
    usage.bind_role("queries")
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        if task.query_set_id:
            task.status = "running_sampling"
            db.commit()
            return
        subject = db.get(Subject, task.subject_id)
        detected = subject.detected_type if subject else "category"
        cognition = db.query(Cognition).filter(Cognition.task_id == task.id).one()
        payload = cognition.payload
        subject_id = task.subject_id
        banned = payload.get("banned") or []
    finally:
        db.close()

    target = get_settings().query_target
    # 品牌与品类检测的问题都不带品牌名——GEO 测的是品牌在泛类问题里能否被
    # 自然提及，问题里一旦带品牌名，AI 必然谈到它，就没有可优化的空间了。
    # 但两者的维度不同：品牌检测要回答「用户在什么问法下会想要一串品牌名」，
    # 品类检测要回答「这个品类里谁在卖」。所以各用一套提示词与校验。
    if detected == "brand":
        system = load_brand_query_prompt()
        user = (
            f"请生成 {target} 条不带品牌名的泛类问题，落在区域榜单、行业实力、业务匹配三个维度。"
            "这是品牌检测：问的是「想找一家公司/一个牌子时会不会想到我们」，不是买什么产品、看什么参数。"
            "不要设计具体产品的问题（价格、参数、型号、续航、维修、清洗、值不值都不要）。"
            "不得出现品牌名、公司名、产品名、型号、独有卖点，也不得出现竞品品牌名。"
            "每条问题都要出现具体行业或品类叫法，不能只写上位说法；区域榜单要带 region 里的地名。\n"
            + str({key: payload.get(key) for key in ("input_text", "display_name", "category", "parent_category", "category_aliases", "banned", "industry", "main_business", "strengths", "region") if payload.get(key)})
        )
        raw = await llm(system, user)
        if not isinstance(raw, dict) or raw.get("unavailable"):
            raise StepFailed("running_queries", "missing_api_key")
        accepted, _leaked = accept_brand_questions(raw, banned, target)
        rounds = 0
        while len(accepted) < target and rounds < 2:
            rounds += 1
            extra = await llm(system, user + "\n已有问题不要重复，只补充不足的问句。\n" + "\n".join(item["text"] for item in accepted))
            if isinstance(extra, dict) and not extra.get("unavailable"):
                more, _leaked_more = accept_brand_questions(extra, banned, target)
                seen = {item["text"] for item in accepted}
                for item in more:
                    if item["text"] not in seen:
                        accepted.append(item)
                        seen.add(item["text"])
        counts = brand_dimension_counts(accepted)
    else:
        system = load_query_prompt()
        user = (
            f"请生成 {target} 条无品牌问题，覆盖购物推荐、场景方案、问题解决、品类认知、产品使用五个维度。"
            "一条问题就是用户原样问 AI 的一句话，写成完整问句，不要再配搜索词。"
            "每个维度各给几条由你根据这个品类的特点决定，不要套固定比例，但每个维度至少 2 条。"
            "购物推荐、品类认知、产品使用必须使用最具体的功能品类，不要升维成更宽的上位品类；"
            "场景方案和问题解决不得出现品类词。\n"
            + str({key: payload.get(key) for key in ("input_text", "display_name", "category", "parent_category", "category_aliases", "banned", "evidence", "assumptions", "industry", "main_business", "strengths") if payload.get(key)})
        )
        raw = await llm(system, user)
        if not isinstance(raw, dict) or raw.get("unavailable"):
            raise StepFailed("running_queries", "missing_api_key")
        accepted, _leaked = accept_questions(raw, banned, target)
        rounds = 0
        while len(accepted) < target and rounds < 2:
            rounds += 1
            extra = await llm(system, user + "\n已有问题不要重复，只补充不足的问句。\n" + "\n".join(item["text"] for item in accepted))
            if isinstance(extra, dict) and not extra.get("unavailable"):
                more, _leaked_more = accept_questions(extra, banned, target)
                seen = {item["text"] for item in accepted}
                for item in more:
                    if item["text"] not in seen:
                        accepted.append(item)
                        seen.add(item["text"])
        counts = dimension_counts(accepted)
    # 模型可能多给，按目标截断，保证「问题数 × 搜索词数 × 平台数 = 采样条数」口径成立。
    accepted = accepted[:target]
    # 下限跟着目标走：目标调小到 12 时，不能再拿 20 这个硬门槛卡住。
    # 目标是 30 时仍保留下限 20，避免模型只给出少量问题就进入采样。
    minimum = min(20, target)
    if len(accepted) < minimum:
        raise StepFailed("running_queries", "not_enough_queries")
    logger.info("问题设计完成：%d 条，维度分布 %s", len(accepted), counts)
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        query_set = QuerySet(subject_id=subject_id, version=1, source_json=raw if isinstance(raw, dict) else {})
        db.add(query_set)
        db.flush()
        for index, item in enumerate(accepted):
            db.add(
                Query(
                    query_set_id=query_set.id,
                    cluster=item["cluster"],
                    position=index,
                    text=item["text"],
                    search_text=item["search_text"],
                    search_texts=item.get("search_texts") or [item["search_text"]],
                    intent=item["intent"],
                    funnel_stage=item["funnel_stage"],
                    desired_mention_angle=item["desired_mention_angle"],
                    proof_points=item["proof_points"],
                    content_sources=item["content_sources"],
                    platform_fit=item["platform_fit"],
                )
            )
        task.query_set_id = query_set.id
        task.status = "running_sampling"
        db.commit()
    finally:
        db.close()


async def step_sampling(task_id: str, providers) -> None:
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        queries = db.query(Query).filter(Query.query_set_id == task.query_set_id).order_by(Query.position).all()
        pending = []
        for query in queries:
            # 一个问题是"用户真实问了一次"，只采一次。检索词交给平台模型自己规划，
            # 不再用问题集里的三个变体——那三个变体只作为内容团队的关键词资产保留。
            for provider in providers:
                existing = (
                    db.query(Sample)
                    .filter(
                        Sample.task_id == task.id,
                        Sample.query_id == query.id,
                        Sample.provider == provider.name,
                        Sample.variant == 0,
                    )
                    .first()
                )
                if existing and existing.status == "succeeded":
                    continue
                pending.append((query.id, query.text, provider.name))
        task_pk = task.id
    finally:
        db.close()
    provider_map = {provider.name: provider for provider in providers}
    # 采样两层并发：
    #   平台之间并行 —— 一个平台慢不拖累其他平台；
    #   平台内部按关键词并发 —— 并发数取 .env 里该平台自己的 CONCURRENCY_<平台>。
    settings = get_settings()
    buckets: dict[str, list] = {}
    for item in pending:
        buckets.setdefault(item[2], []).append(item)

    async def run_one(query_id, question, provider_name) -> None:
        provider = provider_map[provider_name]
        started = time.monotonic()
        try:
            # 只把问题交给平台：要不要联网、搜什么词、搜几轮，由它的模型决定。
            # 先占一个全局槽位：多个任务并行时，平台的总并发不能超过它自己的限额。
            limit = settings.concurrency_for(provider_name)
            slot = await ratelimit.acquire(provider_name, limit)
            try:
                answer = await with_retry(lambda: provider.run(question))
            finally:
                ratelimit.release(slot)
            text = (answer.get("text") or "").strip()
            results = answer.get("citations") or []
            queries = answer.get("queries") or []
            rounds = int(answer.get("rounds") or 0)
            cost = time.monotonic() - started
            # 没触发检索：答案照收。这既可能是问题写成咨询型，也可能是平台判断
            # 无需联网——两种情况都是用户真实会看到的回答。
            if not rounds:
                logger.warning("%s 未触发检索，答案仍保留 %.1fs | %s", provider_name, cost, question[:20])
            _save_sample(
                task_pk, query_id, provider_name,
                "failed" if is_refusal(text) else "succeeded",
                results, text, answer, "refusal" if is_refusal(text) else "",
                0, queries, rounds,
            )
            logger.info(
                "%s %d 轮 %d 词 %d 源 %.1fs | %s",
                provider_name, rounds, len(queries), len(results), cost, question[:20],
            )
        except FatalProviderError as exc:
            _save_sample(task_pk, query_id, provider_name, "failed", [], "", {}, exc.code, 0, [], 0)
            logger.warning("%s 失败 %s %.1fs | %s", provider_name, exc.code, time.monotonic() - started, question[:20])
        except Exception as exc:
            # RetryableProviderError 自带 code（timeout / no_search 等），保留具体原因。
            code = getattr(exc, "code", "") or "provider_failed"
            _save_sample(task_pk, query_id, provider_name, "failed", [], "", {}, code, 0, [], 0)
            logger.warning("%s 失败 %s %.1fs | %s", provider_name, code, time.monotonic() - started, question[:20])

    async def run_provider(provider_name: str, items: list) -> None:
        """单个平台内部：按该平台配置的并发数跑完自己那批问题。"""
        limit = settings.concurrency_for(provider_name)
        gate = asyncio.Semaphore(limit)
        logger.info("平台 %s 开始采样 %d 条，并发 %d", provider_name, len(items), limit)

        async def worker(item) -> None:
            async with gate:
                await run_one(*item)

        await asyncio.gather(*(worker(item) for item in items))
        logger.info("平台 %s 采样完成 %d 条", provider_name, len(items))

    await asyncio.gather(*(run_provider(name, items) for name, items in buckets.items()))
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        task.status = "running_stats"
        db.commit()
    finally:
        db.close()


def _save_sample(
    task_id, query_id, provider, status, results, text, answer, error_code,
    variant=0, queries=None, rounds=0,
) -> None:
    db = SessionLocal()
    try:
        row = (
            db.query(Sample)
            .filter(
                Sample.task_id == task_id,
                Sample.query_id == query_id,
                Sample.provider == provider,
                Sample.variant == variant,
            )
            .first()
        )
        if not row:
            row = Sample(
                task_id=task_id,
                query_id=query_id,
                provider=provider,
                variant=variant,
                status=status,
            )
            db.add(row)
        row.status = status
        # 千问把搜索来源随答案一起返回，search() 为空，这里兜底取 answer.sources。
        row.search_raw = results or (answer or {}).get("sources") or []
        row.answer_text = text or ""
        row.citations = (answer or {}).get("citations") or []
        # 模型自己用的检索词与轮次，报告里要展示「AI 实际怎么搜的」。
        row.search_queries = queries or []
        row.search_rounds = int(rounds or 0)
        row.provider_request_id = str((answer or {}).get("request_id") or "")[:128]
        row.error_code = error_code or ""

        # 用量与成本：samples 存聚合快照，usage_events 存逐次明细。
        usage = (answer or {}).get("usage") or {}
        chat = usage.get("chat") or {}
        row.usage = usage if usage else {}
        row.prompt_tokens = int(chat.get("prompt_tokens") or 0)
        row.completion_tokens = int(chat.get("completion_tokens") or 0)
        row.cached_tokens = int(chat.get("cached_tokens") or 0)
        row.chat_calls = int(chat.get("calls") or 0)
        row.search_calls = int((usage.get("search") or {}).get("calls") or 0)
        if usage:
            from app.services.pricing import price_sample

            amount, currency, method = price_sample(db, provider, usage)
            row.cost_amount = amount
            row.cost_currency = currency
            row.cost_method = method
        db.flush()
        if usage:
            from app.services.usage import record

            record(
                db,
                provider=provider,
                usage=usage,
                role="sample",
                task_id=task_id,
                sample_id=row.id,
            )
        db.commit()
    finally:
        db.close()


async def step_stats(task_id: str, llm) -> None:
    usage.bind_role("stats")
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        cognition = _cognition_for(db, task)
        payload = cognition.payload if cognition else {}
        targets = payload.get("target_aliases") or []
        category = payload.get("category") or ""
        category_aliases = payload.get("category_aliases") or []
        samples = db.query(Sample).filter(Sample.task_id == task.id, Sample.status == "succeeded").all()
        sample_ids = [sample.id for sample in samples]
        if sample_ids:
            db.query(Mention).filter(Mention.sample_id.in_(sample_ids)).delete(synchronize_session=False)
        # 所有答案一次性交给内部模型。DeepSeek 上下文足够大（百万级），
        # 160 条答案一次传完没问题，比逐条调用快一到两个数量级。
        answers = [sample.answer_text or "" for sample in samples]
        results = await extract_mentions_batch(llm, answers, targets, category, category_aliases)
        if results is None:
            # 内部模型不可用就无法做统计，这一步失败并可重试。
            raise StepFailed("running_stats", "stats_llm_unavailable")
        # 同一品牌会有多种写法（「紫鹿」「紫鹿0酒精」），单条答案里看不出来，
        # 抽完后在整个任务范围内让模型归并一次；模型不可用时退回代码规则。
        all_names = [
            item["brand_name"]
            for mentions in results
            for item in mentions
            if item.get("brand_name")
        ]
        canon = await consolidate_brand_names(llm, all_names, category, {})
        merged = {name: rep for name, rep in canon.items() if rep != name}
        if merged:
            logger.info("品牌名归并 %d 个写法 -> %d 个品牌：%s", len(merged), len(set(merged.values())), merged)
        for sample, mentions in zip(samples, results):
            # 品类命中改由答案原文判定：出现具体品类或同义叫法就算命中。
            # 模型自己的 category_hit 会漂移，不同维度标准不一致。
            hit_tokens = [category, *category_aliases]
            # 字符串规则给确定性下限：出现品类名或邻近的功能+核心词必命中。
            # 模型判断补上限：清单式回答只列品牌（「1. 博朗9系 2. 飞利浦7系」）
            # 时正文里没有品类词，字符串抓不到，但显然在讲这个品类。
            string_hit = category_hit_in(sample.answer_text or "", hit_tokens)
            model_hit = any(bool(item.get("category_hit")) for item in mentions)
            hit = string_hit or model_hit
            seen_names = set()
            for item in mentions:
                item["category_hit"] = hit
                raw_name = item["brand_name"]
                name = canon.get(raw_name, raw_name) if raw_name else raw_name
                if name and name in seen_names:
                    # 归并后同一答案里出现重复，只保留第一次（位次更靠前）。
                    continue
                if name:
                    seen_names.add(name)
                db.add(
                    Mention(
                        sample_id=sample.id,
                        brand_name=name[:200],
                        is_target=item["is_target"],
                        rank=item["rank"],
                        category_hit=item["category_hit"],
                        excerpt=item["excerpt"],
                        reason=item["reason"],
                    )
                )
        task.status = "running_report"
        db.commit()
    finally:
        db.close()


async def step_report(task_id: str) -> None:
    usage.bind_role("report")
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        if db.query(Report).filter(Report.task_id == task.id).first():
            return
        cognition = _cognition_for(db, task)
        payload = cognition.payload if cognition else {}
        subject = db.get(Subject, task.subject_id)
        template = "brand" if subject.detected_type == "brand" else "category"
        baseline = None
        if task.kind == "retest" and task.baseline_task_id:
            baseline_task = db.get(Task, task.baseline_task_id)
            if not baseline_task or baseline_task.query_set_id != task.query_set_id:
                raise StepFailed("running_report", "query_set_mismatch")
            baseline = db.query(Report).filter(Report.task_id == baseline_task.id).first()
            template = "brand" if subject.detected_type == "brand" else "category"
        verified = [item.get("text") for item in payload.get("evidence") or [] if item.get("verified") and item.get("text")]
        # 检测对象名：品类检测用用户输入的原词（「博朗剃须刀」），品牌检测的输入
        # 是官网链接，用认知出的品牌名（「i2mago」），否则内容规划会拿网址当标题。
        is_brand = subject.detected_type == "brand"
        object_name = (
            payload.get("display_name") if is_brand else payload.get("input_text")
        ) or payload.get("input_text") or payload.get("display_name") or ""
        target = {
            "name": str(object_name),
            "display_name": str(payload.get("display_name") or (subject.display_name if subject else "") or ""),
            "input_text": str(payload.get("input_text") or ""),
            "category": str(payload.get("category") or ""),
            "aliases": [str(item) for item in payload.get("target_aliases") or []],
        }
        # 报告的第二层数据（指标口径、竞品、平台、信源、洞察）必须在落库前算完。
        # 否则会出现「报告已生成、新版数据还没写进去」的空窗，页面会误报旧版。
        v2 = None
        try:
            from app.services.report_v2 import enrich

            rows = (
                db.query(Query)
                .filter(Query.query_set_id == task.query_set_id)
                .order_by(Query.position)
                .all()
            )
            questions = [{"text": row.text, "cluster": row.cluster} for row in rows]
            v2 = await enrich(db, task.id, deepseek_json, target.get("name") or "", questions)
        except Exception:
            # 这一步失败不影响报告主体，页面会退回「旧版」提示。
            logger.exception("报告 v2 数据生成失败 task=%s", task_id)
            db.rollback()

        status = finish_report(db, task, template, verified, baseline, target, v2)
        if status != "failed":
            task.finished_at = utcnow()
        db.commit()
    finally:
        db.close()


def _cognition_for(db: Session, task: Task) -> Cognition | None:
    source_id = task.baseline_task_id or task.id
    if task.kind == "retest" and task.baseline_task_id:
        source_id = task.baseline_task_id
    return db.query(Cognition).filter(Cognition.task_id == source_id).first()


def _fail(task_id: str, step: str, code: str) -> None:
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        if not task or task.status in TERMINAL:
            return
        task.status = "failed"
        # 步骤未知时标成意图识别，而不是一律记成多平台采样。
        task.error_code = step if step in set(STATUS_STEP.values()) else "running_intent"
        meta = dict(task.meta or {})
        meta["error_detail"] = code
        task.meta = meta
        task.finished_at = utcnow()
        # 失败任务的 token 也已经烧掉了，成本必须留下痕迹。
        try:
            usage.flush_task_cost(db, task)
        except Exception:
            logger.warning("失败任务成本汇总失败 task=%s", task_id, exc_info=True)
        settle(db, task.user_id, task.id, "refund")
        db.commit()
    finally:
        db.close()


def _merge_cognition(subject: Subject, site: dict, snippets: list[dict], model: dict) -> dict:
    context = {}
    if isinstance(model, dict):
        # 认知模型有时把字段放在 brand_context 里，有时直接放在顶层。
        context = model.get("brand_context") or model
    names = []
    for key in ("brand_names", "company_names", "product_names", "exclusive_terms"):
        for item in context.get(key) or []:
            if item and item not in names:
                names.append(str(item))
    category = str(context.get("category") or "")
    if subject.detected_type == "brand":
        host = urlparse(subject.official_url or subject.input_text).netloc
        label = host.replace("www.", "").split(".")[0]
        if label and label not in names:
            names.insert(0, label)
        display = (context.get("brand_names") or [label or subject.input_text])[0]
        targets = list(context.get("brand_names") or ([label] if label else []))
    else:
        # 品类优先从用户输入里推导：去掉品牌与公司名后剩下的就是品类。
        # 「博朗剃须刀」→「剃须刀」，「维达冰感湿巾」→「冰感湿巾」。
        # 模型容易自作主张加限定语（电动、往复式），把品类收窄成技术子类。
        derived = subject.input_text or ""
        brand_tokens = [
            str(item)
            for key in ("brand_names", "company_names")
            for item in context.get(key) or []
            if item
        ]
        for token in sorted(brand_tokens, key=len, reverse=True):
            derived = derived.replace(token, "")
        derived = derived.strip(" 　·-—_/（）()[]【】")
        if 2 <= len(derived) <= 20:
            category = derived
        display = category or subject.input_text
        category = category or subject.input_text
        # 检测对象始终是用户输入本身。输入的品类名里常带品牌（「维达冰感湿巾」），
        # 这时要检测的就是它，其它品牌都是竞品；只有输入与 category 完全相同的
        # 纯品类（如「冰感湿巾」）才没有目标品牌。
        targets = []
        if subject.input_text and subject.input_text.strip() != category.strip():
            # 只用品牌名与产品名做目标别名。exclusive_terms 是卖点与技术词
            # （「声波震动科技」「三刀头浮动系统」），当别名会让答案里提一句技术
            # 就算命中目标，把目标提及率虚高。
            object_names = [
                str(item)
                for key in ("brand_names", "product_names")
                for item in context.get(key) or []
                if item
            ]
            for item in [subject.input_text.strip(), *object_names]:
                if item and item != category and item not in targets:
                    targets.append(item)
        names = [name for name in names if name != category]
    aliases = valid_category_aliases(category, str(context.get("parent_category") or ""), context.get("category_aliases") or [])
    # 具体品类要写进问题，不能因为出现在产品名里就被禁用。
    names = [name for name in names if name not in {category, *aliases}]
    evidence = []
    if site.get("text"):
        evidence.append({"text": site["text"][:500], "url": subject.official_url, "verified": True})
    evidence.extend(snippets)
    assumptions = list(model.get("assumptions") or []) if isinstance(model, dict) else []
    if model.get("unavailable"):
        assumptions.append("意图或认知模型不可用，仅保留用户输入和抓取到的原文")
    if subject.detected_type == "brand" and not site.get("ok"):
        assumptions.append("官网未能读取，认知不把缺失页面写成事实")
    result = {
        "display_name": str(display)[:200],
        "input_text": subject.input_text,
        "category": category,
        "parent_category": str(context.get("parent_category") or ""),
        "category_aliases": aliases,
        "aliases": names,
        "target_aliases": [str(item) for item in targets],
        "banned": names,
        "evidence": evidence,
        "assumptions": assumptions,
    }
    if subject.detected_type == "brand":
        # 品牌认知只关心品牌是干什么的：行业、主营业务、优势。
        # 泛类问题围绕主营业务品类来设计，不需要具体产品。
        result.update(
            {
                "industry": str(context.get("industry") or ""),
                "main_business": str(context.get("main_business") or ""),
                "strengths": [str(item) for item in context.get("strengths") or []][:3],
                # 区域榜单要按城市/省份出题，没有 region 就只能写全国范围。
                "region": str(context.get("region") or ""),
            }
        )
    return result


def _cognition_user(subject: Subject, site: dict, snippets: list[dict]) -> str:
    return "\n".join(
        [
            f"类型：{subject.detected_type}",
            f"用户输入：{subject.input_text}",
            f"官网摘录：{(site.get('text') or '')[:3000]}",
            "公开检索摘录：" + "\n".join(f"{item.get('url')} {item.get('text')}" for item in snippets[:8]),
        ]
    )
