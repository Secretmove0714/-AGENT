"""HTTP 请求/响应与审批决策的强类型契约。"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

AVATAR_DATA_URL_MAX_LENGTH = 3_000_000


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repeat_of: str | None = Field(default=None, min_length=32, max_length=64)
    repeat_reason: str | None = Field(default=None, max_length=300)
    request_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{8,80}$")
    text: str = Field(min_length=1, max_length=500, description="用户自然语言指令")
    session_id: str = Field(default="default", min_length=1, max_length=128)
    approver_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        description="可选：指定一名合格主管审批本次超权限操作",
    )


class ChatResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str
    reply: str
    session_id: str
    intent: str
    slots: dict[str, Any] = Field(default_factory=dict)
    plan: list[str] = Field(default_factory=list)
    path: str
    architecture: str = "multi_agent"
    agents: list[str] = Field(default_factory=list)
    trace: list[dict[str, Any]] = Field(default_factory=list)
    risk: dict[str, Any] | None = None
    results: list[dict[str, Any]] = Field(default_factory=list)
    verify: dict[str, Any] | None = None
    ticket_id: str | None = None
    assignment_mode: str | None = None
    assigned_approver_id: str | None = None
    assigned_approver_name: str | None = None
    replayed: bool = False
    budget: dict[str, Any] | None = None


class ApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticket_id: str = Field(min_length=1, max_length=64)
    comment: str | None = Field(default=None, max_length=500)
    expected_version: int | None = Field(default=None, ge=1)


class RejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticket_id: str = Field(min_length=1, max_length=64)
    comment: str | None = Field(default=None, max_length=500)
    expected_version: int | None = Field(default=None, ge=1)


class AssignApproverRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approver_id: str = Field(min_length=1, max_length=64)
    expected_version: int | None = Field(default=None, ge=1)
    reason: str = Field(min_length=1, max_length=500)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nickname: str | None = Field(default=None, min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256, repr=False)


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nickname: str = Field(min_length=2, max_length=24)
    password: str = Field(min_length=8, max_length=128, repr=False)
    role: Literal["warehouse_keeper", "supervisor"] = "warehouse_keeper"
    approver_code: str | None = Field(default=None, max_length=128, repr=False)
    avatar_data_url: str | None = Field(
        default=None,
        max_length=AVATAR_DATA_URL_MAX_LENGTH,
        repr=False,
    )


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=256, repr=False)
    new_password: str = Field(min_length=8, max_length=128, repr=False)


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_password: str = Field(min_length=8, max_length=128, repr=False)


class UserStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["active", "disabled"]


class UserWarehousesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    warehouses: list[Literal["WH-A", "WH-B", "WH-C"]] = Field(max_length=3)


class InviteCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expires_in_minutes: int = Field(default=60, ge=1, le=43_200)
    max_uses: int = Field(default=1, ge=1, le=100)


class ApprovalDecision(BaseModel):
    model_config = ConfigDict(extra="allow")

    ticket_id: str
    status: str
    approver: str
    approved: bool
    reply: str = ""
