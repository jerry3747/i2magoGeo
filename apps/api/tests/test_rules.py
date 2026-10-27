import asyncio

from app.services.classify import classify_input, decide_intent
from app.services.extract import extract_mentions
from app.services.metrics import brand_metrics, category_metrics
from app.services.queries import accept_queries


def test_url_is_brand_and_name_is_category():
    assert classify_input("https://brand.example.com/cup")[0] == "brand"
    assert classify_input("轻便钛合金水杯")[0] == "category"
    assert classify_input("www.example.com")[1] == "如需品牌检测，请加上 https://"


def test_reject_empty_and_symbols():
    for value in ("", "   ", "!!!"):
        try:
            classify_input(value)
        except ValueError:
            continue
        raise AssertionError(value)


def test_intent_conflict_does_not_change_rule():
    rule, conflict, _note = decide_intent("category", {"conflict": True, "suggested_type": "brand", "reason": "这像品牌名"})
    assert rule == "category"
    assert conflict is True
    rule, conflict, note = decide_intent("category", {"unavailable": True})
    assert conflict is False
    assert "沿用规则" in note


def test_top_rank_is_not_first_mention():
    async def llm(system, user):
        if "这里没有列表" in user:
            return {
                "category_hit": True,
                "reason": "答案在讨论水杯",
                "mentions": [{"brand_name": "甲牌", "rank": None, "excerpt": "甲牌很常见"}],
            }
        return {
            "category_hit": True,
            "reason": "有序推荐",
            "mentions": [
                {"brand_name": "甲牌", "rank": 1, "excerpt": "1. 甲牌"},
                {"brand_name": "乙牌", "rank": 2, "excerpt": "2. 乙牌"},
                {"brand_name": "丙牌", "rank": 3, "excerpt": "3. 丙牌"},
            ],
        }

    mentions = asyncio.run(extract_mentions(llm, "甲牌很常见，但这里没有列表。", ["甲牌"], "水杯", []))
    assert mentions[0]["is_target"] is True
    assert mentions[0]["rank"] is None
    ranked = asyncio.run(extract_mentions(llm, "1. 甲牌\n2. 乙牌\n3. 丙牌", ["甲牌"], "水杯", []))
    by_name = {item["brand_name"]: item["rank"] for item in ranked}
    assert by_name["甲牌"] == 1
    assert by_name["乙牌"] == 2


def test_brand_metrics_use_valid_answers_as_denominator():
    samples = [
        {"mentions": [{"is_target": True, "rank": 1, "brand_name": "甲"}], "category_hit": True},
        {"mentions": [{"is_target": True, "rank": None, "brand_name": "甲"}], "category_hit": True},
        {"mentions": [{"is_target": False, "rank": 1, "brand_name": "乙"}], "category_hit": False},
    ]
    metrics = brand_metrics(samples)
    assert metrics["brand_mention"] == {"num": 2, "den": 3, "ratio": 2 / 3}
    assert metrics["top1"]["num"] == 1
    assert metrics["ordered_ratio"]["num"] == 2


def test_category_top_metrics_follow_the_target_not_the_leader():
    """Top1/2/3 是检测对象自己的位次，不是全品类排第一的那个品牌。"""
    samples = [
        # 目标排第一
        {"category_hit": True, "mentions": [{"brand_name": "甲", "rank": 1, "is_target": True}, {"brand_name": "乙", "rank": 2, "is_target": False}]},
        # 目标只是被提到，未排序
        {"category_hit": True, "mentions": [{"brand_name": "甲", "rank": None, "is_target": True}, {"brand_name": "丙", "rank": 1, "is_target": False}]},
        # 没有目标
        {"category_hit": True, "mentions": [{"brand_name": "乙", "rank": 1, "is_target": False}]},
    ]
    metrics = category_metrics(samples)
    assert metrics["category_mention"]["num"] == 3
    assert metrics["brand_presence"]["num"] == 3

    # 目标自己的位次
    assert metrics["target_mention"]["num"] == 2
    assert metrics["top1"]["num"] == 1  # 只有第一条目标排第一
    assert metrics["top2"]["num"] == 0
    assert metrics["top3"]["num"] == 0
    assert metrics["top1"]["den"] == 3

    # 位次的实际占据者另行给出，不混进目标指标
    assert metrics["top_brands"]["top1"] == "乙"  # 乙和丙各占一次第一，乙提及更多
    assert metrics["rank_leader"]["top1"]["brand"] == "乙"
    assert metrics["rank_leader"]["top1"]["num"] == 1


def test_banned_term_is_removed():
    payload = {
        "query_clusters": [
            {
                "cluster": "选购",
                "queries": [
                    {"query": "甲牌水杯怎么样？", "intent": "决策", "funnel_stage": "考虑", "our_proof_points": [], "content_sources": [], "platform_fit": []},
                    {"query": "新手露营想买轻便水杯，钛合金的值得买吗？", "intent": "决策", "funnel_stage": "考虑", "our_proof_points": ["有检测报告"], "content_sources": ["测评"], "platform_fit": ["DeepSeek"]},
                ],
            }
        ]
    }
    accepted, leaked = accept_queries(payload, ["甲牌"])
    assert leaked == ["甲牌"]
    assert len(accepted) == 1
    assert "甲牌" not in accepted[0]["text"]


def test_specific_category_is_kept_and_parent_only_question_is_dropped():
    payload = {
        "brand_context": {
            "category": "冰感湿巾",
            "parent_category": "湿巾",
            "category_aliases": ["清凉湿巾", "凉感湿巾", "止汗湿巾", "便携湿巾", "降温冰巾"],
        },
        "query_clusters": [
            {
                "cluster": "选购",
                "queries": [
                    {"query": "夏天用的湿巾怎么挑，抽取式和独立装哪个好？", "intent": "决策", "funnel_stage": "考虑", "our_proof_points": [], "content_sources": [], "platform_fit": []},
                    {"query": "冰感湿巾和降温喷雾，出门随身带哪个更实用？", "intent": "比较", "funnel_stage": "考虑", "our_proof_points": [], "content_sources": [], "platform_fit": []},
                    {"query": "高温通勤出汗，有什么能随身快速降温的小东西吗？", "intent": "发现", "funnel_stage": "认知", "our_proof_points": [], "content_sources": [], "platform_fit": []},
                    {"query": "凉感湿巾的纸张厚一点好还是薄一点好？", "intent": "决策", "funnel_stage": "考虑", "our_proof_points": [], "content_sources": [], "platform_fit": []},
                    {"query": "坐飞机高铁能带便携湿巾吗？", "intent": "使用", "funnel_stage": "使用", "our_proof_points": [], "content_sources": [], "platform_fit": []},
                    {"query": "只是想把汗擦干净，普通湿巾和止汗湿巾应该选哪个？", "intent": "替代", "funnel_stage": "考虑", "our_proof_points": [], "content_sources": [], "platform_fit": []},
                ],
            }
        ],
    }
    accepted, leaked = accept_queries(payload, [])
    texts = [item["text"] for item in accepted]
    assert leaked == []
    assert "夏天用的湿巾怎么挑，抽取式和独立装哪个好？" not in texts
    assert "坐飞机高铁能带便携湿巾吗？" not in texts
    assert "只是想把汗擦干净，普通湿巾和止汗湿巾应该选哪个？" not in texts
    assert any("冰感湿巾" in text for text in texts)
    assert any("凉感湿巾" in text for text in texts)
    assert any("快速降温" in text for text in texts)


def test_price_channel_and_stockpile_questions_are_dropped():
    payload = {
        "query_clusters": [
            {
                "cluster": "价格、渠道、囤货与采购",
                "queries": [
                    {"query": "冰感湿巾开封后怎么保存才不会干掉？", "intent": "使用", "funnel_stage": "使用", "our_proof_points": [], "content_sources": [], "platform_fit": []},
                ],
            },
            {
                "cluster": "使用与保存",
                "queries": [
                    {"query": "冰感湿巾一般多少钱一包，在哪里买比较靠谱？", "intent": "售后", "funnel_stage": "决策", "our_proof_points": [], "content_sources": [], "platform_fit": []},
                    {"query": "冰感湿巾擦完皮肤发红，应该怎么处理？", "intent": "避坑", "funnel_stage": "使用", "our_proof_points": [], "content_sources": [], "platform_fit": []},
                ],
            },
        ]
    }
    accepted, _leaked = accept_queries(payload, [])
    texts = [item["text"] for item in accepted]
    assert texts == ["冰感湿巾擦完皮肤发红，应该怎么处理？"]
