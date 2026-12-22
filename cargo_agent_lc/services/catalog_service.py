"""工具 Schema 与系统架构页数据。"""
from __future__ import annotations

import os

from .. import config
from ..store import WAREHOUSES
from ..tools import ToolContext, build_tools


def tool_catalog(agent) -> list[dict]:
    context = ToolContext(
        store=agent.store,
        gate=agent.gate,
        memory=agent.memory,
        audit=agent.audit,
    )
    output = []
    for tool in build_tools(context):
        schema = tool.args_schema.model_json_schema()
        output.append({
            "name": tool.name,
            "description": tool.description,
            "params": schema.get("properties", {}),
            "required": schema.get("required", []),
        })
    return output


def system_overview_payload(agent, auth) -> dict:
    knowledge = agent.knowledge.status()
    agents = agent.multi_agent.agent_catalog()
    tools = tool_catalog(agent)
    layers = [
        {
            "id": "experience",
            "title": "交互与账户层",
            "subtitle": "浏览器原生 HTML / CSS / JavaScript",
            "items": ["注册登录", "作业工作台", "调用审计后台", "系统架构页"],
        },
        {
            "id": "api",
            "title": "接口与安全层",
            "subtitle": "FastAPI + 签名 Session",
            "items": ["身份鉴权", "Origin 校验", "共享限流", "仓库级授权"],
        },
        {
            "id": "orchestration",
            "title": "多 Agent 编排层",
            "subtitle": "LangChain / LangGraph + 规则快路径",
            "items": ["意图识别", "槽位补全", "专业 Agent 分派", "请求预算"],
        },
        {
            "id": "control",
            "title": "风险与执行层",
            "subtitle": "确定性 RiskGate + 唯一写入服务",
            "items": ["硬阻断", "审批工单", "原子幂等", "回读校验"],
        },
        {
            "id": "data",
            "title": "数据与知识层",
            "subtitle": "Store / PostgreSQL + 本地 RAG",
            "items": ["批次库存", "哈希链审计", "会话记忆", "制度知识库"],
        },
    ]
    boundaries = [
        {
            "title": "身份与权限边界",
            "tone": "blue",
            "items": [
                "员工可查询库存和发起业务，但不能审批。",
                "主管可审批和驳回，但审批前仍会重新核验库存、配额与仓库范围。",
                "需要审批的操作可指定合格主管；指定工单只接受该主管审批，并支持版本锁改派。",
                "申请人不能审批自己的工单，避免职责重叠。",
                "自助注册不能注入 admin 角色，审批人必须消耗一次性邀请。",
                "员工后台只显示个人记录，主管后台才显示全量账号与业务记录。",
                "浏览器不能通过请求体伪造 operator、approver 或 role。",
            ],
        },
        {
            "title": "模型与数据边界",
            "tone": "green",
            "items": [
                "模型只负责理解语言、补槽和生成结构化提案。",
                "库存事实只能来自 Store、PostgreSQL 或受控工具返回。",
                "模型不能直接调用库存写入方法，也不能自行批准工单。",
                "RAG 只检索本地仓储文档，不代替实时库存查询。",
            ],
        },
        {
            "title": "库存写入边界",
            "tone": "orange",
            "items": [
                "所有写入统一经过 RiskGate、审批和唯一执行服务。",
                "无效 SKU、仓库、数量、同仓调拨和库存不足会被硬阻断。",
                "超过角色数量或金额阈值时生成审批工单。",
                "写入完成后必须通过前后库存差额和批次分配回读校验。",
            ],
        },
        {
            "title": "会话与审计边界",
            "tone": "red",
            "items": [
                "Session 默认 8 小时有效，Cookie 使用 HttpOnly 和 SameSite=Lax。",
                "修改密码、停用或撤销会话后，旧 Cookie 立即失效。",
                "同一会话同一动作在 300 秒内只执行一次，并发请求由原子占位串行化。",
                "关键审计记录使用前序哈希链，写入失败会降级并就绪检查失败。",
            ],
        },
    ]
    skills = [
        {
            "name": "库存查询与预警",
            "description": "查询批次库存、效期和仓库分布，扫描临期与低库存。",
            "examples": ["查一下A仓的牛奶库存", "查看30天内临期商品"],
        },
        {
            "name": "仓储业务办理",
            "description": "把自然语言需求转换为入库、出库和跨仓调拨提案。",
            "examples": ["入库100箱洗衣液到C仓", "从A仓调20箱牛奶到B仓"],
        },
        {
            "name": "盘点与账实校正",
            "description": "读取账面库存并生成盘点调整提案，执行后校验账实一致。",
            "examples": ["盘点A仓，牛奶实盘800箱"],
        },
        {
            "name": "审批与风险控制",
            "description": "按角色配额、金额、库存和仓库范围决定放行、审批或阻断。",
            "examples": ["从A仓出库600箱牛奶", "审批待处理调拨工单"],
        },
        {
            "name": "RAG 制度问答",
            "description": "从本地仓储制度、安全规则和常见问题中检索并返回来源。",
            "examples": ["库存不足怎么处理", "审批规则是什么"],
        },
        {
            "name": "账户与调用审计",
            "description": "个人账号、仓库授权、密码生命周期和调用记录统计。",
            "examples": ["注册员工账号", "查看昨天谁调用了库存工具"],
        },
    ]
    return {
        "project": {
            "name": "货物管理多 Agent",
            "description": "面向仓储业务的受控智能体工作流",
            "architecture": "多 Agent + 确定性风控 + 唯一写入执行",
        },
        "summary": {
            "agents": len(agents),
            "tools": len(tools),
            "knowledge_documents": knowledge["documents"],
            "knowledge_chunks": knowledge["chunks"],
            "registered_users": len(auth.users.list_all()),
            "sku_count": len(agent.store.catalog),
            "model": agent.llm_name,
            "warehouses": list(WAREHOUSES.keys()),
        },
        "layers": layers,
        "agents": [{"name": name, **definition} for name, definition in agents.items()],
        "skills": skills,
        "tools": tools,
        "boundaries": boundaries,
        "knowledge_sources": knowledge["sources"],
        "role_limits": [
            {
                "role": role,
                "display_name": "主管" if role == "supervisor" else "员工",
                "qty": limits["qty"],
                "value": limits["value"],
                "can_approve": limits["can_approve"],
            }
            for role, limits in config.ROLE_LIMITS.items()
            if role in {"warehouse_keeper", "supervisor"}
        ],
        "runtime": {
            "idempotency_seconds": config.IDEM_WINDOW_SECONDS,
            "expiry_warn_days": config.EXPIRY_WARN_DAYS,
            "expiry_urgent_days": config.EXPIRY_URGENT_DAYS,
            "session_max_entries": config.SESSION_MAX_ENTRIES,
            "approver_registration_configured": auth.approver_registration_configured,
            "audit_path": os.getenv("AUDIT_PATH", "data/audit.jsonl"),
            "knowledge_path": knowledge.get("directory") or os.getenv(
                "KNOWLEDGE_PATH", "knowledge"
            ),
            "request_budget": {
                "max_handoffs": config.REQUEST_MAX_HANDOFFS,
                "max_tool_calls": config.REQUEST_MAX_TOOL_CALLS,
                "max_model_calls": config.REQUEST_MAX_MODEL_CALLS,
                "max_tokens": config.REQUEST_MAX_TOKENS,
                "max_seconds": config.REQUEST_MAX_SECONDS,
            },
        },
    }
