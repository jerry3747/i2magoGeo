import asyncio
import uuid

from app.db import SessionLocal, engine
from app.models import Base, Mention, Report, Sample, Subject, Task, User, utcnow
from app.quota import remaining
from app.security import hash_password
from app.worker.pipeline import run_task


def setup_module():
    Base.metadata.create_all(engine)


def test_category_pipeline_builds_ranked_report():
    db = SessionLocal()
    user = User(email=f"pipe-{uuid.uuid4().hex[:8]}@example.com", password_hash=hash_password("secretpass1"), email_verified_at=utcnow())
    db.add(user)
    db.flush()
    subject = Subject(user_id=user.id, input_text="轻便水杯", detected_type="category", display_name="轻便水杯")
    db.add(subject)
    db.flush()
    task = Task(user_id=user.id, subject_id=subject.id, kind="baseline", status="queued", meta={})
    db.add(task)
    db.commit()
    task_id = str(task.id)
    db.close()

    asyncio.run(run_task(task_id, providers=_providers(), llm=_llm))

    db = SessionLocal()
    task = db.get(Task, uuid.UUID(task_id))
    report = db.query(Report).filter(Report.task_id == task.id).one()
    assert task.status == "completed"
    assert report.template == "category"
    metrics = report.summary["metrics"]
    assert metrics["category_mention"]["num"] == metrics["category_mention"]["den"]
    assert metrics["top_brands"]["top1"] == "甲牌"
    assert metrics["top1"]["den"] == metrics["category_mention"]["den"]
    prose = Sample(
        task_id=task.id,
        query_id=db.query(Sample).filter(Sample.task_id == task.id).first().query_id,
        provider="deepseek",
        status="succeeded",
        answer_text="甲牌很常见，但这里没有列表。",
    )
    # 已有 deepseek 成功记录，上面只是确认解析规则：无序列提及不算 Top1。
    mentions = parse_safe()
    assert mentions[0]["rank"] is None
    db.close()
    assert prose.answer_text


def parse_safe():
    import asyncio

    from app.services.extract import extract_mentions

    async def llm(system, user):
        return {
            "category_hit": True,
            "reason": "答案在讨论水杯",
            "mentions": [{"brand_name": "甲牌", "rank": None, "excerpt": "甲牌很常见"}],
        }

    return asyncio.run(extract_mentions(llm, "甲牌很常见，但这里没有列表。", ["甲牌"], "水杯", []))


async def _llm(system: str, user: str):
    if system.startswith("你是答案解析器"):
        return {
            "category_hit": True,
            "reason": "答案在讨论水杯",
            "mentions": [
                {"brand_name": "甲牌", "rank": 1, "excerpt": "1. 甲牌"},
                {"brand_name": "乙牌", "rank": 2, "excerpt": "2. 乙牌"},
                {"brand_name": "丙牌", "rank": 3, "excerpt": "3. 丙牌"},
            ],
        }
    if system.startswith("你只输出") or system.startswith("只输出 JSON。提取"):
        return {"unavailable": True}
    queries = []
    for index in range(20):
        queries.append(
            {
                "query": f"新手想买轻便水杯，预算三百元时第{index}种情况该怎么选？",
                "intent": "决策",
                "funnel_stage": "考虑",
                "desired_mention_angle": "入门",
                "our_proof_points": [],
                "content_sources": ["测评"],
                "platform_fit": ["DeepSeek"],
            }
        )
    return {"query_clusters": [{"cluster": "选购", "queries": queries}]}


def _providers():
    answer = {"text": "1. 甲牌\n2. 乙牌\n3. 丙牌\n轻便水杯适合新手。", "citations": [{"title": "测评", "url": "https://example.com/a"}], "request_id": "t", "raw": {}}

    class Fake:
        def __init__(self, name):
            self.name = name

        async def search(self, search_text, question):
            return [{"title": "测评", "url": "https://example.com/a", "snippet": "轻便水杯", "source_name": "站", "published_at": "", "raw": {}}]

        async def answer(self, search_text, question, results):
            return answer

    return [Fake(name) for name in ("deepseek", "kimi", "doubao", "yuanbao", "qwen")]
