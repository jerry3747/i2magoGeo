# i2magoGeo · GEO（生成式引擎优化）诊断台

一个自部署的 GEO（生成式引擎优化）诊断工具，用于量化品牌在 AI 搜索答案中的提及率、推荐位次与信源分布，覆盖 DeepSeek、豆包、元宝、千问、Kimi 五家官方接口。报告里每一项指标都能追溯到原始回答，内容发布后可用同一套问题复测，输出前后对比。

MIT 开源，面向品牌市场团队、GEO / AEO / LLMO 顾问，以及研究 AI 搜索行为的开发者。

![首页](docs/assets/home.png)

---

## 这个项目解决什么问题

AI 搜索正在取代一部分搜索框。用户在 DeepSeek、豆包、元宝里问「军训用什么湿巾」「轻便钛杯推荐」，AI 直接给出品牌清单。品牌方关心的是三件事：是否出现在清单里、排在什么位置、被如何描述。这些目前缺少可靠的测量手段。

- **传统 SEO 工具无法覆盖。** 它们统计的是链接排名，而生成式引擎输出的是整合后的答案，不存在「第 10 名」这样的位置。
- **人工提问无法复现。** 提问措辞、平台版本、采样时间都会影响结果，两次检测之间缺少可比性。
- **优化效果难以归因。** 内容发布后没有基线，无法判断 AI 的引用变化是否由内容引起。

本项目把上述问题转化为可测量、可对比的指标。

## 和常见做法的区别

| | 手工问 AI | SEO 工具 | 通用 AI 爬虫 | i2magoGeo |
| --- | --- | --- | --- | --- |
| 覆盖多平台 | 人工逐平台切换 | 不适用 | 覆盖有限 | 五家官方接口 |
| 问题集可复现 | 每次重新表述 | — | 不固定 | 写库冻结，复测原样再问 |
| 答案可追溯 | 截图留存 | — | 只存结论 | 原文、引用链接、检索词全留档 |
| 前后对比 | 依赖主观印象 | — | 无基线 | 基线 / 再测逐项对比 |
| 并发跑量 | 不可行 | 支持 | 有限 | 任务级并发 + 平台全局槽位 |

## 核心能力

- **品牌诊断 / 品类诊断**：输入官网链接走品牌检测，输入品类或 SKU 走品类检测，自动判定检测对象并推导品类边界。
- **多平台采样**：DeepSeek、Kimi、豆包、元宝、千问五家官方接口，可按需启用；每个平台独立并发上限与失败隔离，单平台失败不使整单失败。
- **还原真实检索行为**：把平台搜索接口包成 `web_search` 工具交给模型，由模型自己决定搜什么词、搜几轮，而不是写死检索流程。
- **可复现的对比**：再测冻结基线的问题集，保证前后口径一致。
- **搜索引擎与生成分开留档**：除千问、元宝（搜索内置于模型调用）外，先取官方搜索结果，再交给对话接口生成答案，答案必须带可核验信源。
- **报告导出**：七章完整报告，可下载 PDF 与 Markdown。
- **内容草稿**：从报告缺口起草选题与渠道，仅导出供人工编辑，不自动发布。
- **风控与配额**：邮箱注册验证、人机验证、指纹风险分、频率限制、每日检测配额。

## 工作原理

一次检测分五步，每一步的产物都是下一步的输入：

1. **判定检测对象**　输入品牌名、品类名或官网链接，判断检测的是品牌还是品类，读取官网与公开资料推导品类边界、同义表述与竞品范围。
2. **生成检测问题**　按问题维度生成一组不含品牌名的检测问题（品类 5 个维度、品牌 3 个维度），写库后冻结。
3. **多平台采样**　逐题在各平台提问，模型自行规划检索词与检索轮次，原始回答、引用链接与检索词全部留档。
4. **打标与统计**　从回答中抽取品牌提及、推荐位次与信源，汇总为可见度、推荐度、Top1/3/5 等指标，并拆到平台、竞品、维度、信源四层。
5. **成报与复测**　生成七章诊断报告与优化建议；内容发布后，用冻结的同一套问题进行复测，输出前后对比。

## 适用关键词

生成式引擎优化（GEO）、AI 搜索优化、AEO（Answer Engine Optimization）、LLMO（Large Language Model Optimization）、AI SEO、品牌可见度监测、AI 推荐位追踪、大模型答案监测、DeepSeek 品牌排名、豆包品牌提及、Kimi 引用分析、腾讯元宝搜索、通义千问联网搜索。

## 快速开始

### 环境要求

- Python 3.10+
- Node.js 18+
- PostgreSQL 17（本地实例使用端口 `5433`，数据库 `i2magogeo`，用户 `i2mago`）
- Redis（端口 `6379`）

### 1. 安装依赖

```bash
python -m pip install -r apps/api/requirements.txt
cd apps/web && npm install && cd ../..
```

### 2. 准备数据库

```sql
CREATE USER i2mago WITH PASSWORD '请自行设置';
CREATE DATABASE i2magogeo OWNER i2mago;
```

表结构由服务启动时自动创建和迁移，无需手动建表。

### 3. 配置环境变量

```bash
cp .env.example .env
```

至少配置：`DATABASE_URL`、`REDIS_URL`、`SESSION_SECRET`、`APP_ORIGIN`，以及你打算启用的平台密钥（见 `.env.example` 注释）。**不要提交 `.env`。**

### 4. 启动服务

Windows 一键启动（自动检查 Postgres / Redis，并拉起 API、Worker、Web）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1
```

或分别启动：

```bash
# API
cd apps/api && python -m uvicorn app.main:app --host 127.0.0.1 --port 8100
# Worker
cd apps/api && python -m app.worker
# Web
cd apps/web && npm run start
```

启动后：

- Web：http://127.0.0.1:3000
- API 文档：http://127.0.0.1:8100/docs

> Worker 必须运行，否则检测任务会一直停在「排队中」。并发配置见 `.env` 的 `MAX_CONCURRENT_TASKS` 与 `WORKER_COUNT`。
>
> 这里用 8100 而不是默认的 8000：Windows 上 8000 常被 Hyper-V / WSL 的 winnat 划进保留段，绑定会报 `WinError 10013`。要改端口得同时改 `scripts/start-all.ps1` 和 `apps/web/next.config.js`，并且重新 `npm run build`——代理目标会被写进构建产物。

## 技术栈

| 部分 | 技术 |
| --- | --- |
| 前端 | Next.js 15 / React 19 / TypeScript（`apps/web`） |
| 接口 | FastAPI（`apps/api`） |
| 工作器 | 独立 Python 进程，消费 Redis 队列（`apps/api/app/worker`） |
| 数据库 | PostgreSQL 17 |
| 缓存与队列 | Redis |
| 配置 | 环境变量，密钥不入库 |

只有工作器持有各平台密钥；API 进程和浏览器都不持有平台密钥，也不直接请求平台接口。

## 目录结构

```text
apps/
  api/           FastAPI 服务、数据模型、迁移、工作器、脚本与测试
  web/           Next.js 前端页面与组件
  worker/        工作器入口
docs/            产品定位、信息架构、工作流、报告规格、架构与安全设计
docs/prompts/    问题设计与报告洞察使用的提示词
scripts/         一键启动脚本
.env.example     全部配置变量名示例（值为空）
```

## 常见问题

**GEO 和 SEO 有什么区别？**
SEO 优化的是「网页在搜索结果里排第几」，GEO 优化的是「品牌在 AI 生成的答案里被不被提、排第几、被怎么描述」。前者面对链接列表，后者面对模型整合后的一段话；内容布局、覆盖的信源、表达方式都不是同一套。

**为什么问题里不能出现品牌名？**
真实用户检索的是场景，不是品牌名。常见提问是「军训用什么湿巾」，而非「维达冰感湿巾好不好」。带品牌名提问会直接命中品牌，测到的并非真实场景。

**支持哪些 AI 平台？**
DeepSeek、Kimi、豆包（火山方舟）、元宝（腾讯）、千问（阿里）。每个平台可独立开关，关掉的平台不发请求，也不计入「样本不足」判定。

**需要付费 API 吗？**
需要。五个平台都走官方接口，按 token 和搜索次数计费。一个品类 15 个问题、60 条样本跑一轮，成本量级是几元。

**能只测一个平台吗？**
可以，在 `.env` 的 `ENABLED_PLATFORMS` 里只留需要的平台即可。

**数据会被上传到第三方吗？**
不会。原始回答、引用链接、检索词全部存入自建数据库，无外部上报。

## 测试

```bash
cd apps/api && python -m pytest
```

> 注意：测试会创建真实用户与检测任务。如果你配置了平台密钥，测试可能真实调用平台接口产生费用，建议在独立数据库副本上运行。

## 安全

- 所有密钥仅通过环境变量注入，仓库只提供空值模板 `.env.example`。
- `.env`、`*.pem`、`*.key`、本地数据目录、日志等已在 `.gitignore` 中排除。
- 详细设计见 [`docs/06-security.md`](docs/06-security.md)。

如发现敏感信息误入仓库，请立即通过 GitHub Secret Scanning 报告并轮换对应凭证。

## 贡献

欢迎提 issue 和 PR。特别希望有人帮忙补：更多平台的采样适配、报告指标的行业基准数据、非中文市场的 GEO 场景。

## 许可

[MIT](LICENSE)

---

## English

**i2magoGeo** is an open-source Generative Engine Optimization (GEO) diagnostic toolkit built for the Chinese AI search ecosystem.

Given a brand name, a product category, or a website URL, it first resolves what is being measured, reads the brand's own site to derive the category boundary, aliases and competitor set, then **generates** dimension-based questions that never mention the brand — not a pre-built questionnaire. It asks them across DeepSeek, Doubao, Yuanbao, Qwen and Kimi through their official APIs, measures mention rate, recommendation position and source distribution, and turns the result into a diagnostic report with concrete recommendations. Republishing content is followed by a re-run against the same frozen question set, producing a before/after comparison. Raw answers, citations and the model's own search queries are archived, so every metric stays traceable.

Run the same frozen question set again after publishing content, and the tool produces a clean before/after comparison.

Points that matter to engineers:

- **Search is exposed as a tool, not hardcoded.** Each platform's official search API is wrapped as a `web_search` function-calling tool; the model decides what to search and how many rounds, which mirrors real product behavior instead of replaying a fixed script.
- **No browser automation.** Headless scraping breaks on DOM changes, runs 30–60s per answer, and cannot scale — a commercial GEO service needs dozens of concurrent runs, so everything goes through official APIs.
- **Concurrency is per task, not per process.** One worker process runs multiple tasks with independent event loops; per-platform concurrency is gated by Redis slots (`SET NX EX` with TTL) so limits hold across processes.
- **Frozen question sets.** Reproducibility is the entire point of a before/after comparison, so questions are immutable once written.

Stack: FastAPI · Next.js 15 · PostgreSQL 17 · Redis. MIT licensed.

Keywords: generative engine optimization, GEO, AEO, LLMO, AI search visibility, brand monitoring in LLM answers, DeepSeek, Doubao, Kimi, Qwen, Yuanbao.
