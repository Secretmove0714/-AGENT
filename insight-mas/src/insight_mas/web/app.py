from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from insight_mas import __version__
from insight_mas.bootstrap import ApplicationRuntime, build_runtime
from insight_mas.config import RuntimeConfig
from insight_mas.domain.models import Principal
from insight_mas.web.presenter import build_analysis_response
from insight_mas.web.schemas import (
    AgentInfo,
    AnalysisResponse,
    AnalyzeRequest,
    DatasetInfo,
    HealthResponse,
    MetaResponse,
    PromptSuggestion,
    RoleOption,
)


WEB_DIR = Path(__file__).resolve().parent
STATIC_DIR = WEB_DIR / "static"

ROLE_OPTIONS: list[RoleOption] = [
    RoleOption(
        id="analyst",
        label="分析师",
        badge="AN",
        description="可分析销售额、订单量、销量与平均客单价。",
    ),
    RoleOption(
        id="finance",
        label="财务",
        badge="FI",
        description="可访问收入与成本字段，支持毛利分析。",
    ),
    RoleOption(
        id="viewer",
        label="访客",
        badge="VW",
        description="仅允许基础聚合指标，无法访问收入与成本。",
    ),
]

PROMPTS: list[PromptSuggestion] = [
    PromptSuggestion(
        id="region-share",
        label="地区销售占比",
        question="按地区统计销售额，并给出占比",
        roles=["analyst", "finance"],
        category="汇总",
    ),
    PromptSuggestion(
        id="monthly-trend",
        label="2025 月度趋势",
        question="2025 年各月销售额趋势",
        roles=["analyst", "finance"],
        category="趋势",
    ),
    PromptSuggestion(
        id="category-units",
        label="品类销量排名",
        question="各品类销量排名",
        roles=["analyst", "finance", "viewer"],
        category="排名",
    ),
    PromptSuggestion(
        id="channel-orders",
        label="渠道订单量",
        question="按渠道统计订单量",
        roles=["analyst", "finance", "viewer"],
        category="汇总",
    ),
    PromptSuggestion(
        id="average-order",
        label="平均客单价",
        question="平均客单价是多少",
        roles=["analyst", "finance"],
        category="指标",
    ),
    PromptSuggestion(
        id="gross-profit",
        label="地区毛利分析",
        question="按地区统计毛利",
        roles=["finance"],
        category="财务",
    ),
    PromptSuggestion(
        id="clarification",
        label="歧义问题澄清",
        question="分析一下业绩",
        roles=["analyst", "finance", "viewer"],
        category="澄清",
    ),
]

AGENTS: list[AgentInfo] = [
    AgentInfo(id="planner", label="规划", description="理解问题并生成结构化分析计划"),
    AgentInfo(id="data_steward", label="治理", description="解析指标口径并校验字段权限"),
    AgentInfo(id="query", label="查询", description="编译并执行参数化只读 SQL"),
    AgentInfo(id="analytics", label="统计", description="完成受控汇总、占比与证据构建"),
    AgentInfo(id="visualization", label="可视化", description="生成绑定证据的图表规格"),
    AgentInfo(id="reviewer", label="复核", description="独立核验引用、数值与图表"),
    AgentInfo(id="reporter", label="报告", description="渲染结论、方法与证据索引"),
]


class LazyAsgiApp:
    """Defers runtime/PostgreSQL initialization until the first ASGI request."""

    def __init__(self, factory: Callable[[], FastAPI]) -> None:
        self._factory = factory
        self._app: FastAPI | None = None

    async def __call__(
        self, scope: dict[str, Any], receive: Any, send: Any
    ) -> None:
        if self._app is None:
            self._app = self._factory()
        await self._app(scope, receive, send)


def create_app(
    root_dir: Path | str | None = None,
    *,
    runtime: ApplicationRuntime | None = None,
) -> FastAPI:
    configured_root = root_dir or os.getenv("INSIGHT_MAS_PROJECT_ROOT")
    config = RuntimeConfig.for_project(
        Path(configured_root) if configured_root else None
    )
    runtime = runtime or build_runtime(config)
    orchestrator = runtime.orchestrator
    catalog = runtime.catalog
    dataset = catalog.spec.datasets[0]
    row_count = runtime.dataset_rows

    dataset_info = DatasetInfo(
        name=dataset.name,
        engine="PostgreSQL · 只读",
        rows=row_count,
        tables=len(dataset.tables),
        metrics=len(dataset.metrics),
        dimensions=len(dataset.dimensions),
        readonly=True,
    )
    meta = MetaResponse(
        app_name="Insight MAS",
        tagline="多智能体数据分析助手",
        mode_notice="当前为本地演示模式：角色由页面选择并在服务端按目录校验；生产环境应由 SSO/OIDC 身份注入角色。",
        roles=ROLE_OPTIONS,
        prompts=PROMPTS,
        agents=AGENTS,
        dataset=dataset_info,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            runtime.close()

    app = FastAPI(
        title="Insight MAS API",
        version=__version__,
        description="基于 LangGraph、PostgreSQL 与 FastAPI 的受控多智能体数据分析 Web API。",
        docs_url="/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.config = config
    app.state.orchestrator = orchestrator
    app.state.runtime = runtime

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "index.html",
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "favicon.svg",
            media_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @app.get("/api/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        healthy = runtime.healthcheck()
        return HealthResponse(
            status="ok" if healthy else "degraded",
            version=__version__,
            dataset_rows=row_count,
            readonly=True,
            database_backend="postgresql",
            graph_engine="langgraph",
            checkpoint_backend=config.checkpoint_backend,
        )

    @app.get("/api/meta", response_model=MetaResponse, tags=["system"])
    def get_meta() -> MetaResponse:
        return meta

    @app.post("/api/analyze", response_model=AnalysisResponse, tags=["analysis"])
    def analyze(payload: AnalyzeRequest) -> AnalysisResponse:
        principal = Principal(
            user_id=payload.user_id,
            roles=[payload.role],
        )
        state = orchestrator.run(
            payload.question,
            principal,
            session_id=payload.session_id,
        )
        return build_analysis_response(state)

    return app


app = LazyAsgiApp(create_app)
