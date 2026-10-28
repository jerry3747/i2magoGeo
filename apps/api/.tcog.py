import asyncio, uuid
from app.db import SessionLocal
from app.models import User, Subject, Task, Cognition
from app.worker.pipeline import step_cognition
from app.worker.llm import deepseek_json
from app.worker.providers import default_providers

db = SessionLocal()
me = db.query(User).filter(User.email == '289074986@qq.com').first()
sub = Subject(user_id=me.id, input_text='https://www.philips.com.cn/', detected_type='brand', display_name='', official_url='https://www.philips.com.cn/')
db.add(sub); db.flush()
task = Task(user_id=me.id, subject_id=sub.id, kind='baseline', status='running_cognition', meta={})
db.add(task); db.commit(); tid = str(task.id); db.close()

asyncio.run(step_cognition(tid, deepseek_json, default_providers()))

db = SessionLocal()
c = db.query(Cognition).filter(Cognition.task_id == uuid.UUID(tid)).first()
p = c.payload
print('类型:', db.get(Subject, c.task.subject_id).detected_type if hasattr(c,'task') else '-')
print('display_name:', p.get('display_name'))
print('category:', p.get('category'), '| parent:', p.get('parent_category'))
print('target_aliases:', p.get('target_aliases')[:6])
print('banned:', p.get('banned')[:6])
print('证据条数:', len(p.get('evidence') or []))
db.close()
