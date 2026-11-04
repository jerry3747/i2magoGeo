"""运行配置。密钥只从环境变量读取。"""

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://i2mago@127.0.0.1:5433/i2magogeo"
    redis_url: str = "redis://127.0.0.1:6379/0"
    session_secret: str = "dev-only-change-me"
    # 数据库连接池。每个进程各持一份，总额要留在 Postgres max_connections 以内。
    db_pool_size: int = 8
    db_max_overflow: int = 12
    # worker 每个进程同时跑 MAX_CONCURRENT_TASKS 个任务，每个任务同一时刻占一条连接。
    # 留 0 表示按并发任务数自动取值（并发数 + 2）。
    worker_db_pool_size: int = 0
    worker_db_max_overflow: int = 4
    # 单个 worker 进程内同时处理几个任务。并发单位是任务，不是进程——
    # 用户点一次检测就占一个槽位，跟起几个进程无关。
    max_concurrent_tasks: int = 6
    # 跑几个 worker 进程。只影响 CPU 并行度（大块 JSON 解析），不是并发上限。
    worker_count: int = 1

    # 管理员邮箱，逗号分隔。启动时把这些账号的 is_admin 置为 true。
    admin_emails: str = ""

    app_env: str = "development"
    app_origin: str = "http://localhost:3000"
    daily_detection_quota: int = 3

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_tls: bool = True

    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-flash"
    moonshot_api_key: str = ""
    kimi_model: str = "kimi-k2.6"
    ark_api_key: str = ""
    ark_model: str = "doubao-seed-2-1-pro-260915"
    doubao_search_api_key: str = ""
    hunyuan_api_key: str = ""
    # 腾讯云大模型统一走 TokenHub（OpenAI 兼容）。联网搜索已内置进模型调用，
    # 通过 web_search_options.enable 开启，来源随答案返回。
    hunyuan_base_url: str = "https://tokenhub.tencentmaas.com/v1"
    hunyuan_model: str = "hy3"
    # 搜索版本：standard（默认，质量更好）或 lite（更便宜）。
    hunyuan_search_source: str = "standard"
    dashscope_api_key: str = ""
    qwen_model: str = "qwen-plus"
    # 千问的联网搜索是模型内置能力，走 DashScope 协议并开启 enable_search。
    # 若要指向千问AI平台的自有 host，覆盖这一项即可。
    qwen_chat_url: str = (
        "https://dashscope.aliyuncs.com/api/v1/services/aigc/text-generation/generation"
    )

    # ---------------------------------------------------------------- 余额查询
    # 后台要显示各平台账户余额，全部走官方接口实时查。推理用的 API Key 和查余额
    # 用的凭证不是一回事，缺了就在页面上标「未配置」，不要用快照糊过去。
    # DeepSeek 和 Kimi 用现有的推理 Key 就能查。
    # 火山引擎（豆包）走 AK/SK 签名，方舟的推理 Key 查不了账单。
    volc_access_key: str = ""
    volc_secret_key: str = ""
    volc_region: str = "cn-beijing"
    # 腾讯云（元宝）同样是 SecretId/SecretKey。
    tencent_secret_id: str = ""
    tencent_secret_key: str = ""
    # 千问只有 CLI 能查余额，且必须先用 qianwen auth login 做管理登录
    # （不支持 API Key）。这里填 CLI 可执行文件路径或命令名。
    qianwen_cli: str = "qianwen"

    # 导出 PDF 时无头浏览器从哪里渲染报告页。走本机回环：服务就在这台机器上，
    # 用 APP_ORIGIN 里的局域网 IP 反而依赖网卡和防火墙。
    export_render_origin: str = "http://127.0.0.1:3000"

    captcha_verify_url: str = ""
    captcha_secret: str = ""

    register_ip_limit: int = 5
    register_fp_limit: int = 3
    register_subnet_limit: int = 20
    login_ip_limit: int = 10
    resend_email_limit: int = 3
    resend_ip_limit: int = 10
    detect_minute_limit: int = 5
    detect_concurrency: int = 3
    export_hour_limit: int = 30
    poll_minute_limit: int = 60
    query_target: int = 30
    # 启用哪些平台，逗号分隔。可选：deepseek,kimi,doubao,yuanbao,qwen。
    # 关掉的平台不会发起任何请求，也不计入报告的「样本不足」判定。
    enabled_platforms: str = "deepseek,kimi,doubao,yuanbao,qwen"
    # 采样并发：每个平台单独配置，默认值就是该平台的上限。
    # 平台之间始终并行，这个值只控制单个平台内部同时跑几个问题。
    concurrency_deepseek: int = 8
    concurrency_doubao: int = 10  # 豆包搜索 API 限 QPS 10
    concurrency_yuanbao: int = 5
    concurrency_qwen: int = 15  # 千问联网搜索限 15 RPS（账号维度）
    concurrency_kimi: int = 1  # Kimi 组织级并发上限为 1
    # 搜索本地化：产品面向国内市场，用各平台自己的 API 参数把信源拉回国内。
    # DeepSeek 的 /v1/tools/search 用 localization 传一个国内 IP。
    search_localization_ip: str = "114.114.114.114"
    # DeepSeek 搜索语法 lang:，限定结果语言。localization 只是 IP 提示，
    # 不限定语言仍会混入日文、英文页面。留空则不追加。
    search_lang: str = "zh"
    # DeepSeek 搜索语法的 -site: 排除项，逗号分隔。
    # 只写顶级域时按后缀排除（hk 会连 hktvmall.com 一起排掉），
    # 写域名则精确排除。query 上限 128 字符，超出部分会被丢弃。
    search_exclude_sites: str = (
        "hk,tw,mo,sg,my,"
        "weee.com,hwahae.com,donki.com,"
        "epochtimes.com,6park.com,wenxuecity.com,huaren.us"
    )
    # 元宝 TokenHub 的 web_search_options.user_location。
    search_region: str = "Beijing"
    search_city: str = "Beijing"

    @property
    def cookie_secure(self) -> bool:
        return self.app_env == "production"

    @property
    def prompt_path(self) -> Path:
        return ROOT / "docs" / "prompts" / "geo-query-designer.md"

    @property
    def report_insight_path(self) -> Path:
        return ROOT / "docs" / "prompts" / "geo-report-insight.md"

    @property
    def content_plan_path(self) -> Path:
        return ROOT / "docs" / "prompts" / "geo-content-plan.md"

    @property
    def brand_prompt_path(self) -> Path:
        # 品牌检测的维度与品类检测不同，用独立提示词。
        return ROOT / "docs" / "prompts" / "geo-brand-query-designer.md"

    @property
    def platform_names(self) -> list[str]:
        """本次启用的平台，按 .env 的 ENABLED_PLATFORMS 决定，顺序固定。"""
        known = ("deepseek", "kimi", "doubao", "yuanbao", "qwen")
        picked = {item.strip().lower() for item in (self.enabled_platforms or "").split(",") if item.strip()}
        return [name for name in known if name in picked]

    def concurrency_for(self, platform: str) -> int:
        """单个平台的采样并发。未配置的平台退回 1。"""
        value = getattr(self, f"concurrency_{platform}", 1)
        try:
            return max(1, int(value))
        except (TypeError, ValueError):
            return 1

    @property
    def public_origin(self) -> str:
        """对外链接只用第一个来源。

        APP_ORIGIN 允许逗号分隔多个地址（局域网 + localhost），
        直接拼进邮件链接会得到「http://a,http://b/verify-email」这种坏地址。
        """
        for item in (self.app_origin or "").split(","):
            origin = item.strip().rstrip("/")
            if origin:
                return origin
        return ""

    @property
    def allowed_origins(self) -> set[str]:
        """允许的来源集合。APP_ORIGIN 支持逗号分隔多个地址，
        且 localhost 与 127.0.0.1 在相同端口下互通。"""
        raw = self.app_origin or ""
        allowed = set()
        for item in raw.split(","):
            origin = item.strip().rstrip("/")
            if not origin:
                continue
            allowed.add(origin)
            parsed = urlparse(origin)
            if parsed.hostname in {"localhost", "127.0.0.1"} and parsed.port:
                peer = "127.0.0.1" if parsed.hostname == "localhost" else "localhost"
                allowed.add(f"{parsed.scheme}://{peer}:{parsed.port}")
            elif parsed.hostname in {"localhost", "127.0.0.1"} and not parsed.port:
                peer = "127.0.0.1" if parsed.hostname == "localhost" else "localhost"
                allowed.add(f"{parsed.scheme}://{peer}")
        return allowed


@lru_cache
def get_settings() -> Settings:
    return Settings()
