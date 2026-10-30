"""按当前价目重算历史成本。

单价是最后才配上的，之前落库的样本与事件金额都是 0 / 未计价。这个脚本按
`usage` 重新算一遍，并把结果写回 samples、usage_events、tasks 与报告摘要。

用法：
    python -m scripts.reprice            # 全量重算
    python -m scripts.reprice <task_id>  # 只算某个任务
"""

import sys

from app.db import SessionLocal
from app.models import Report, Sample, Task, UsageEvent
from app.services.pricing import cost_of, price_sample, reset_cache
from app.services.usage import flush_task_cost


def main() -> None:
    reset_cache()
    db = SessionLocal()
    try:
        query = db.query(Sample)
        if len(sys.argv) > 1:
            task = db.get(Task, sys.argv[1])
            if not task:
                raise SystemExit(f"任务不存在：{sys.argv[1]}")
            query = query.filter(Sample.task_id == task.id)
        samples = query.all()

        task_ids = set()
        sample_updated = 0
        for row in samples:
            usage = row.usage or {}
            if not usage:
                continue
            amount, currency, method = price_sample(db, row.provider, usage)
            row.cost_amount = amount
            row.cost_currency = currency
            row.cost_method = method
            task_ids.add(row.task_id)
            sample_updated += 1

        # 事件层：逐条按当前价目重算，口径与写入时一致
        events = db.query(UsageEvent)
        if len(sys.argv) > 1 and task_ids:
            events = events.filter(UsageEvent.task_id.in_(task_ids))
        event_updated = 0
        for event in events.all():
            if event.kind == "chat":
                amount, currency, method = cost_of(
                    db,
                    event.provider,
                    model=event.model,
                    prompt=event.prompt_tokens,
                    completion=event.completion_tokens,
                    cached=event.cached_tokens,
                )
            else:
                amount, currency, method = cost_of(
                    db, event.provider, model=event.model, requests=event.requests
                )
            event.amount = amount
            event.currency = currency
            event.method = method
            event_updated += 1
            if event.task_id:
                task_ids.add(event.task_id)

        db.flush()

        for task_id in task_ids:
            task = db.get(Task, task_id)
            if not task:
                continue
            cost = flush_task_cost(db, task)
            report = db.query(Report).filter(Report.task_id == task_id).first()
            if report:
                summary = dict(report.summary or {})
                summary["cost"] = cost
                report.summary = summary

        db.commit()
        print(f"重算样本 {sample_updated} 条、事件 {event_updated} 条、任务 {len(task_ids)} 个")
        for task_id in sorted(task_ids, key=str):
            task = db.get(Task, task_id)
            if task and task.status in {"completed", "partial"}:
                print(f"  {str(task.id)[:8]} {task.cost_method:9} ¥{float(task.cost_amount):.4f}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
