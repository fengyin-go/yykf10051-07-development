"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    # 允许把业务字段直接平铺在请求体里（如 {"裂缝编号": "...", "起点桩号": "K20+990"}），
    # 路由层统一合并进 values，兼容 {values: {...}} 与平铺两种调用方式。
    model_config = ConfigDict(extra="allow")

    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None

    def merged_values(self) -> dict[str, Any]:
        merged = dict(self.values or {})
        for key, value in self.model_dump(exclude={"values", "remark"}).items():
            if value is not None and key not in merged:
                merged[key] = value
        return merged


class ActionPayload(BaseModel):
    model_config = ConfigDict(extra="allow")

    action: str
    remark: str | None = None


class WorkflowPayload(BaseModel):
    """领办/批次/接收等工作流动作的宽松入参，中英文名键由服务层挑选。"""

    model_config = ConfigDict(extra="allow")
