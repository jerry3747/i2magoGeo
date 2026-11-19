# i2magoGeo

面向品牌市场与 GEO（Generative Engine Optimization，生成式引擎优化）顾问的诊断台。用户提交官网链接或品类名称后，系统用一套固定的无品牌问题，在多个大模型平台上采样「搜索结果 + 模型答案」，统计品牌被提及和被推荐的比例，并给出可执行的 GEO 优化建议。完成一轮内容优化后，沿用同一套问题再采样，输出前后对比。

## 核心能力

- **品牌诊断 / 品类诊断**：输入官网链接走品牌检测，输入品类名称走品类检测。
- **多平台采样**：覆盖 DeepSeek、Kimi、豆包、元宝、千问五家官方接口，可按需启用。
- **可复现的对比**：再测冻结基线的问题集，保证前后口径一致。
- **搜索引擎与生成分开留档**：除千问、元宝（搜索内置于模型调用）外，每个平台先取官方搜索结果，再交给官方对话接口生成答案，答案必须带可核验信源。
- **异步工作流**：意图识别 → 认知建立 → 问题设计 → 多平台采样 → 统计 → 成报，任务状态机驱动，单平台失败不使整单失败。
- **内容草稿**：从报告缺口起草，仅供人工编辑和导出，不自动发布。
- **风控与配额**：邮箱注册验证、人机验证、指纹风险分、频率限制、每日检测配额。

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

## 快速开始

### 环境要求

- Python 3.10+
- Node.js 18+
- PostgreSQL 17（本项目本地实例使用端口 `5433`，数据库 `i2magogeo`，用户 `i2mago`）
- Redis（端口 `6379`）

### 1. 安装依赖

```bash
# Python 依赖
python -m pip install -r apps/api/requirements.txt

# 前端依赖
cd apps/web && npm install && cd ../..
```

### 2. 准备数据库

创建数据库与用户（示例）：

```sql
CREATE USER i2mago WITH PASSWORD '请自行设置';
CREATE DATABASE i2magogeo OWNER i2mago;
```

表结构由服务启动时自动创建和迁移，无需手动建表。

### 3. 配置环境变量

复制模板并填写：

```bash
cp .env.example .env
```

必须配置：`DATABASE_URL`、`REDIS_URL`、`SESSION_SECRET`、`APP_ORIGIN`，以及你打算启用的平台密钥（见 `.env.example` 注释）。**不要提交 `.env`。**

### 4. 启动服务

Windows（使用仓库自带脚本，自动拉起 Postgres / Redis 检查 / API / Worker / Web）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1
```

或分别启动：

```bash
# API
cd apps/api && python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# Worker
cd apps/api && python -m app.worker
# Web
cd apps/web && npm run start
```

启动后：

- Web：http://127.0.0.1:3000
- API 文档：http://127.0.0.1:8000/docs

> Worker 必须运行，否则检测任务会一直停在「排队中」。并发配置见 `.env` 的 `MAX_CONCURRENT_TASKS` 与 `WORKER_COUNT`。

## 测试

```bash
cd apps/api && python -m pytest
```

## 安全

- 所有密钥仅通过环境变量注入，仓库只提供空值模板 `.env.example`。
- `.env`、`*.pem`、`*.key`、本地数据目录、日志等已在 `.gitignore` 中排除。
- 详细设计见 [`docs/06-security.md`](docs/06-security.md)。

如发现敏感信息误入仓库，请立即通过 GitHub Secret Scanning 报告并轮换对应凭证。

## 许可

见 [LICENSE](LICENSE)（MIT）。
