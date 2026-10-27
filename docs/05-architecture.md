# i2magoGeo 技术架构

## 1. 技术选型

| 部分 | 选择 |
| --- | --- |
| 前端 | Next.js（`apps/web`），负责页面、表单和进度展示 |
| 接口 | FastAPI（`apps/api`），负责认证、校验、入队和查询 |
| 工作器 | 独立进程消费 Redis 队列，执行认知、问题设计、采样、统计和成报 |
| 数据库 | PostgreSQL，保存业务数据与原始采样 |
| 缓存与队列 | Redis，保存队列、频率计数和短期幂等键 |
| 配置 | 环境变量。密钥、模型名、配额和限流阈值不写入仓库 |

API 进程不调用四平台接口。只有工作器持有平台密钥。浏览器不持有平台密钥，也不直接请求四平台。

本地开发时，Web 与 API 分端口。浏览器只访问 Web 同源；Web 将 `/api` 转发到 FastAPI。Cookie 设在站点域名上，`SameSite=Lax`，生产环境加 `Secure`。跨域凭证不使用 `Access-Control-Allow-Origin: *`。

## 2. 模块

```text
apps/web
  页面与表单校验（与服务端规则重复一遍，服务端为准）

apps/api
  auth          注册、验证、登录、会话
  risk          人机验证、指纹哈希、频率限制、配额冻结
  detections    创建任务、确认类型、取消、重试、进度
  reports       列表与详情
  drafts        草稿的创建、保存、导出
  account       当前用户与配额

apps/worker
  pipeline      按任务状态推进步骤
  cognition     官网有限抓取、认知提取
  queries       调用问题设计模型并做服务端校验
  providers     四平台适配器
  stats         实体、位次、品类命中
  report        按模板写报告与建议
  drafts        从报告缺口起草
```

问题设计模型使用 DeepSeek 官方对话接口（`deepseek-flash`），只负责意图复核、认知提取、问题设计和建议起草。它不代替四个平台的采样。采样必须分别打到各平台自己的搜索接口和对话接口。

## 3. 任务状态机

状态保存在检测任务上。工作器以「当前状态等于期望状态」为条件更新，重复投递不会重跑已完成步骤。

```text
queued
  → running_intent
      → awaiting_confirmation → running_cognition
      → running_cognition
  → running_queries
  → running_sampling
  → running_stats
  → running_report
  → completed | partial

任一运行态 → failed
awaiting_confirmation → cancelled
```

再测任务创建后直接进入 `running_sampling`，不经过意图、认知和问题设计。`running_queries` 对再测不存在。

`completed`：四个平台都至少有一条有效答案，且总有效答案数达到计划答案数的一半及以上。

`partial`：至少一个平台有有效答案，但不满足 `completed`。报告仍可阅读。

`failed`：没有任何有效答案，或在意图、认知、问题设计、统计、成报步骤耗尽重试。冻结配额退回。

`cancelled`：用户取消待确认任务，或待确认超过 24 小时。冻结配额退回。

采样步骤的重试只补失败的「问题 × 平台」记录，不删除已成功的答案。

## 4. 五平台适配

平台是否启用由 `.env` 的 `ENABLED_PLATFORMS` 决定（逗号分隔，可选 `deepseek,kimi,doubao,yuanbao,qwen`）。关掉的平台不会发起任何请求，也不计入报告的「样本不足」判定——它是配置选择，不是采样失败。首页通过公开接口 `GET /api/meta` 读取启用的平台与 `QUERY_TARGET`，展示与实际采样范围一致。

每个适配器实现同一组动作：`search(question) -> results`，`answer(question, results) -> text`。除千问和元宝外，搜索与生成必须是两个独立的 API 调用：先调官方搜索拿到带 `title` 和 `url` 的信源，再把这些信源交给官方对话接口生成答案。

**千问和元宝是例外**：两家的联网搜索都是模型内置能力，没有独立的搜索端点，搜索与生成在一次调用里完成。适配器仍然从响应里取出引用来源（千问 `search_info.search_results`、元宝 `message.search_results`，都含标题与链接）作为可核验信源，保证「答案必须带可核验信源」这一点不破。小红书点点只有对话接口、没有联网搜索能力（内置也没有），不接入。

统一搜索结果字段：`title`、`url`、`snippet`、`source_name`、`published_at`、`raw`。没有的字段留空，不补写。

统一答案字段：`text`、`citations`（标题与 URL）、`provider_request_id`、`raw`。千问与元宝另返回 `sources`，由采样落库时写入 `search_raw`。

默认每个问题最多采用 8 条搜索结果。超时、429、5xx 最多再试 2 次，间隔 2 秒、8 秒。空结果是成功，照样交给生成步骤。生成提示词要求只依据给定资料回答，资料不足就说明不足，需要推荐时按顺序写出，提示词中不出现本次检测的目标品牌名。

### 4.0 信源本地化

产品面向国内市场，检索到的国外信源没有参考价值。本地化一律用各平台自己的 API 参数实现，不在客户端过滤结果、也不用提示词绕：

| 平台 | 参数 | 作用 |
| --- | --- | --- |
| DeepSeek | `localization` + 搜索语法 `lang:` 与 `-site:` | `localization` 传国内 IP 做提示；`lang:zh` 限语言；`-site:` 排除港台澳新马与海外华人站。只有 IP 提示不够，实测仍会混入日文页和港台站 |
| 元宝 | `web_search_options.user_location` | 传 `country=CN` 与城市，检索按国内位置就近 |
| 豆包 | `Filter.IcpHostOnly` | 只返回有 ICP 备案的国内站点。比列举屏蔽域名可靠——外站列不完 |
| Kimi / 千问 | 无对应参数 | 背后的搜索引擎本身中文优先，实测信源已是国内站点 |

豆包搜索用的是 Custom 版（`open.feedcoopapi.com`），该版本本身就面向中国大陆市场，Global 版才是海外版。注意 `Filter.BlockHosts` 是「`|`」分隔的字符串（传数组会报 10400），但它是黑名单思路，永远列不全，已改用 `IcpHostOnly` 做白名单准入。

DeepSeek 支持搜索语法：`site:`、`-site:`、`-词`、`-"短语"`、`"精确短语"`、`lang:`、`after:`、`before:`，query 里的语法会原样透传给搜索服务。我们只用 `lang:zh` 限定语言，不列举站点——列站点永远列不全。

注意 `lang:zh` 只管语言、不管地区：港台繁体站和海外华人电商照样进来。所以还要用 `-site:` 排除，配置项是 `SEARCH_EXCLUDE_SITES`。

只写顶级域时按后缀排除：`-site:hk` 会把 `hktvmall.com`、`wonderfull.hk` 一起排掉，比逐个列域名省得多。当前排除：`hk,tw,mo,sg,my` 加 weee、hwahae、donki、epochtimes、6park、wenxuecity、huaren。

**query 上限 128 字符**，`lang:` 和每条约 15 字符的 `-site:` 加起来很快到顶。修饰符按配置顺序塞，塞不下就丢弃并写日志——搜索词本身优先，不会被语法挤掉。现在实际只能塞下约 10 个条件，所以排除名单要按出现频率排优先级。

搜索字段比完整问题短时，适配器把问题截到该平台上限，优先在句号、逗号或空格处截断，并同时保存完整问题与实际搜索串。再测使用当初保存的搜索串，不再截一遍，避免两次截断不一致。这是长度适配，不是重新设计问题。

### 4.1 DeepSeek

- 搜索：`POST https://api.deepseek.com/v1/tools/search`，Bearer `DEEPSEEK_API_KEY`。请求体使用 `query`、`count=8`、`need_content=false`、`ori_question`。`query` 最长 128 个字符。
- 生成：`POST https://api.deepseek.com/chat/completions`，模型 `DEEPSEEK_MODEL`，默认 `deepseek-flash`。
- 资料只放入用户消息，系统消息只放回答规则。
- 搜索与对话共用同一密钥。

### 4.2 Kimi

- 搜索：`POST https://api.moonshot.cn/v1/tools/search`，Bearer `MOONSHOT_API_KEY`。请求体使用 `text_query`、`limit=8`、`include_content=false`。
- 不使用内置 `$web_search`（已下线），搜索走独立 REST。
- 生成：`POST https://api.moonshot.cn/v1/chat/completions`，模型 `KIMI_MODEL`。
- 搜索与对话共用同一密钥。

### 4.3 豆包

- 搜索：豆包搜索独立服务 `POST https://open.feedcoopapi.com/search_api/web_search`，Bearer `DOUBAO_SEARCH_API_KEY`。请求体使用 `Query`、`SearchType="web"`、`Count=8`、`NeedSummary=true`、`Filter.NeedUrl=true`。响应在 `Result.WebResults`。
- 生成：火山方舟 OpenAI 兼容接口 `POST https://ark.cn-beijing.volces.com/api/v3/chat/completions`，Bearer `ARK_API_KEY`，模型 `ARK_MODEL`。模型必须已在方舟控制台开通。
- 搜索密钥与对话密钥是两个独立的密钥。不再用 Responses API 的 `web_search` 工具一次调用完成搜索和生成。

### 4.4 元宝

元宝的联网搜索也已内置进腾讯云 TokenHub 的模型调用，与千问一样属于「搜索与生成合在一次调用」。

- 调用：`{HUNYUAN_BASE_URL}/chat/completions`，默认 `https://tokenhub.tencentmaas.com/v1`，Bearer `HUNYUAN_API_KEY`，模型 `HUNYUAN_MODEL`（`hy3`）。
- 开启搜索：请求体加 `web_search_options: {"enable": true}`；需要指定搜索版本时再加 `search_source`（`standard` 默认 / `lite` 更便宜）。**需在控制台「启用管理 > 应用工具」领取联网搜索资源包或开通后付费，否则请求会被接受但不触发搜索。**
- 来源：响应 `choices[0].message.search_results`，每项含 `index`、`url`、`name`（标题）、`snippet`、`site`。
- 显式关闭思维链：`reasoning_effort: "no_think"`，否则 hy3 默认开思考，答案里会混入推理内容，跟其他四平台口径不一致。
- 系统提示词必须写死「先联网检索再回答」。TokenHub 的搜索由模型自主触发，提示词松一点它就会跳过搜索直接凭训练知识作答。
- 无信源即视为失败：`search_results` 为空时抛可重试异常 `no_search`，避免把「没搜过」的答案计入提及率分母。
- 旧的 `SearchPro`（TC3 签名）与 `api.hunyuan.cloud.tencent.com` 都已随原平台迁移下线，适配器不再使用这两个端点，也不再需要 `TENCENTCLOUD_SECRET_ID/SECRET_KEY`。
- 因为搜索与生成绑定，`search()` 恒返回空数组，来源在 `answer()` 的 `sources` 里返回，落库时写入 `search_raw`。
- 产品文案写「元宝（TokenHub 内置联网搜索 + hy3 生成）」。

### 4.5 千问

千问的联网搜索是模型内置能力，官方没有独立的搜索 REST 接口，因此这里是唯一「搜索与生成合在一次调用」的平台。

- 调用：`POST {QWEN_CHAT_URL}`，默认 `https://dashscope.aliyuncs.com/api/v1/services/aigc/text-generation/generation`，Bearer `DASHSCOPE_API_KEY`，模型 `QWEN_MODEL`。请求体为 DashScope 协议：`input.messages` + `parameters.enable_search=true`。
- 必须走 DashScope 协议。OpenAI 兼容的 Chat Completions 虽然也支持 `enable_search`，但**不返回搜索来源**，无法满足「答案必须带可核验信源」。
- `parameters.search_options` 设 `enable_source=true`（返回来源）、`forced_search=true`（强制检索，避免模型自行判断跳过）、`search_strategy="turbo"`。
- 来源从响应 `output.search_info.search_results` 读取，每项含 `index`、`title`、`url`、`site_name`。
- 因为搜索与生成绑定，适配器的 `search()` 恒返回空数组，来源在 `answer()` 里随答案一起返回；采样落库时用 `answer.sources` 兜底写入 `search_raw`。

## 5. 认知阶段的外部读取

品类认知在问题设计之前，向四个平台各做一轮检索，查询串来自用户输入的品类名，不使用后来的 30 条问题。这轮检索只服务于认知和别名种子，不进入提及率分母，也不写入基线 `samples`。再测不重复这轮检索。

品牌认知在官网抓取之外，可以用同一方式补一轮公开检索。检索到的句子只有带来源 URL 的才算已核实证据。

### 5.1 官网抓取

仅品牌检测、且用户提交了 `http` 或 `https` 链接时抓取。

- 只请求用户提交的注册域，最多首页加 5 个同域 HTML 链接。
- 先读 `robots.txt`，不允许的路径不请求。
- 单页超时 10 秒，总预算 30 秒。不执行页面脚本。
- 响应不是 HTML、需要登录或证书失败：记为官网不可读，按工作流决定是失败还是仅靠检索继续。
- 抓取结果只用于该用户的这次认知，不进入公开索引。

## 6. 数据实体

标识使用 UUID。时间使用带时区的时间戳。

### 6.1 用户与会话

`users`：`id`、`email`、`password_hash`、`email_verified_at`、`status`（active / blocked）、`created_at`。

`email_tokens`：`id`、`user_id`、`token_hash`、`purpose`、`expires_at`、`used_at`。

`sessions`：`id`、`user_id`、`token_hash`、`expires_at`、`revoked_at`。

### 6.2 风控与配额

`fingerprints`：`id`、`user_id` 可空、`signal_hash`、`risk_score`、`created_at`。不存画布原图或未哈希的原始信号串。

`risk_events`：`id`、`user_id` 可空、`ip`、`signal_hash`、`action`、`outcome`、`reason_code`、`created_at`。

`quota_ledger`：`id`、`user_id`、`task_id` 可空、`delta`、`reason`（freeze / consume / refund）、`created_at`。余额为流水之和。日配额按账户时区的自然日统计已消耗次数，默认每天 3 次，由 `DAILY_DETECTION_QUOTA` 配置。

### 6.3 检测

`subjects`：`id`、`user_id`、`input_text`、`detected_type`（brand / category）、`display_name`、`official_url` 可空、`created_at`。

`tasks`：`id`、`user_id`、`subject_id`、`kind`（baseline / retest）、`status`、`baseline_task_id` 可空、`query_set_id` 可空、`idempotency_key`、`error_code` 可空、`created_at`、`finished_at`。

`cognitions`：`id`、`task_id`、`payload`（JSON，含禁用词、锚点、假设、证据原文与 URL）、`created_at`。

`query_sets`：`id`、`subject_id`、`version`、`source_json`（模型原始 JSON）、`created_at`。

`queries`：`id`、`query_set_id`、`cluster`、`position`、`text`、`search_text`、`intent`、`funnel_stage`、`desired_mention_angle`、`proof_points`、`content_sources`、`platform_fit`。

`samples`：`id`、`task_id`、`query_id`、`provider`（deepseek / kimi / doubao / yuanbao）、`status`（succeeded / failed）、`search_raw`、`answer_text`、`citations`、`provider_request_id`、`error_code`、`created_at`。唯一约束：`(task_id, query_id, provider)`。

`mentions`：`id`、`sample_id`、`brand_name`、`is_target`、`rank` 可空（1、2、3 或空）、`category_hit` 可空、`excerpt`、`reason`。

### 6.4 报告与草稿

`reports`：`id`、`task_id`、`template`（brand / category / compare）、`baseline_report_id` 可空、`summary`（JSON 指标，分子分母原值）、`advice`（JSON）、`created_at`。

`drafts`：`id`、`user_id`、`report_id`、`cluster`、`draft_type`、`title`、`body`、`evidence`（JSON）、`status`（draft / exported）、`updated_at`。

指标 JSON 保存分子、分母和未四舍五入的比例。展示层再格式化成 1 位小数。

## 7. 接口清单

除登录、注册、验证和重新发送外，下列接口都要求有效会话。变更类请求校验 `Origin`。错误体为 `{ "error": { "code": "...", "message": "..." } }`。

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| POST | `/api/auth/register` | 注册并发送验证信。人机验证与指纹信号放在请求体 |
| POST | `/api/auth/verify-email` | 提交验证令牌 |
| POST | `/api/auth/resend-verification` | 重新发送验证信 |
| POST | `/api/auth/login` | 登录，成功写 Cookie |
| POST | `/api/auth/logout` | 销毁会话 |
| GET | `/api/account` | 邮箱、验证状态、剩余配额、进行中的任务数 |
| POST | `/api/detections` | 创建基线检测。头 `Idempotency-Key`。立即返回任务 id |
| GET | `/api/detections/{id}` | 状态、当前步骤、四平台完成数与失败数 |
| POST | `/api/detections/{id}/confirm-type` | 待确认时提交 brand 或 category |
| POST | `/api/detections/{id}/cancel` | 取消待确认任务 |
| POST | `/api/detections/{id}/retry` | 从失败步骤继续 |
| GET | `/api/reports` | 当前用户的历史列表，支持类型与状态筛选 |
| GET | `/api/reports/{id}` | 报告详情、切片指标、摘录与引用 |
| POST | `/api/reports/{id}/retests` | 从基线创建再测 |
| POST | `/api/reports/{id}/drafts` | 为该报告排队生成草稿 |
| GET | `/api/drafts` | 草稿列表 |
| GET | `/api/drafts/{id}` | 草稿与证据 |
| PATCH | `/api/drafts/{id}` | 保存标题和正文 |
| POST | `/api/drafts/{id}/export` | 导出 Markdown，并把状态标为 exported |

创建检测的请求体：`input_text`、`client_type`（brand / category，仅作对照）、`captcha_token`、`fingerprint`。服务端重新判定类型。`client_type` 与规则不一致时仍以规则为准，冲突留给意图步骤，不在这个接口里改类型。

进度接口不返回搜索原文和完整答案；这些只出现在报告详情。列表接口不返回答案全文。

资源只按 `user_id` 过滤。用别人的任务 id、报告 id 或草稿 id 访问，返回 404。

## 8. 环境变量

| 变量 | 用途 |
| --- | --- |
| `DATABASE_URL` | PostgreSQL |
| `REDIS_URL` | 队列与计数 |
| `SESSION_SECRET` | 会话签名 |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_MODEL` | 搜索、生成，以及内部的问题设计 |
| `MOONSHOT_API_KEY` / `KIMI_MODEL` | Kimi |
| `ARK_API_KEY` / `ARK_MODEL` | 豆包 |
| `TENCENTCLOUD_SECRET_ID` / `TENCENTCLOUD_SECRET_KEY` | 元宝搜索 |
| `HUNYUAN_API_KEY` / `HUNYUAN_MODEL` | 混元生成 |
| `CAPTCHA_SECRET` | 人机验证服务端校验 |
| `DAILY_DETECTION_QUOTA` | 每用户每日检测次数，默认 3 |
| `APP_ORIGIN` | 允许的站点来源，用于 Cookie 与 Origin 校验 |

仓库提供变量名示例时使用空值，不提供真实密钥。
