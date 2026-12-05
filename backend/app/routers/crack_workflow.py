"""裂缝桩号-方向联合检索与选段领办交接路由。

路由全部显式注册在通用资源路由之前（见 app/routers/__init__.py），
业务判断全部在 app.services.crack / segment 中完成，本层只做参数搬运。
关键操作同时提供语义化别名路径，便于不同调用方按同一契约接入。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.schemas import EntryPayload, WorkflowPayload
from app.services import SERVICES
from app.services.crack import CrackService, WorkflowError
from app.services.segment import SegmentService

router = APIRouter(tags=["裂缝桩号领办交接"])


def crack_service() -> CrackService:
    return SERVICES["crack"]  # type: ignore[return-value]


def segment_service() -> SegmentService:
    return SERVICES["segment"]  # type: ignore[return-value]


def soft_failure(message: str, **extra: Any) -> JSONResponse:
    return JSONResponse(status_code=200, content={"ok": False, "message": message, **extra})


# ---------------------------------------------------------------------------
# 检索：实际路段 × 桩号 × 行车方向联合筛选
# ---------------------------------------------------------------------------
@router.get("/api/crack/segment-search")
@router.get("/api/crack/search")
def segment_search(
    segment_id: int | None = Query(default=None),
    segment_no: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    station: str | None = Query(default=None),
    station_from: str | None = Query(default=None),
    station_to: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    try:
        return crack_service().search_cracks(
            segment_id=segment_id,
            segment_no=segment_no,
            direction=direction,
            station=station,
            station_from=station_from,
            station_to=station_to,
            keyword=keyword,
            page=page,
            size=size,
        )
    except WorkflowError as exc:
        return soft_failure(str(exc), items=[], total=0, page=page, size=size)  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# 登记带桩号/方向的裂缝
# ---------------------------------------------------------------------------
@router.post("/api/crack/register")
def register_crack(payload: EntryPayload) -> dict[str, Any]:
    entry, errors = crack_service().register_crack(payload.merged_values())
    if entry is None:
        return {"ok": False, "message": "登记校验未通过：" + "；".join(errors), "errors": errors}
    return {"ok": True, "message": f"裂缝 {entry.get('裂缝编号')} 已登记并归一化桩号方向", "entry": entry}


@router.post("/api/crack/demo-scenario")
def load_demo_scenario() -> dict[str, Any]:
    return crack_service().load_demo_scenario()


# ---------------------------------------------------------------------------
# 病害交接清单
# ---------------------------------------------------------------------------
@router.get("/api/crack/handover-list")
@router.get("/api/crack/handover")
def handover_list(
    segment_id: int | None = Query(default=None),
    direction: str | None = Query(default=None),
    status: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    try:
        return crack_service().handover_list(
            segment_id=segment_id,
            direction=direction,
            status=status,
            keyword=keyword,
            page=page,
            size=size,
        )
    except WorkflowError as exc:
        return soft_failure(str(exc), items=[], total=0, page=page, size=size)  # type: ignore[return-value]


@router.get("/api/crack/dossier/{crack_id}")
def crack_dossier(crack_id: int) -> dict[str, Any]:
    entry = crack_service().get_entry(crack_id)
    if entry is None:
        return soft_failure(f"裂缝 {crack_id} 不存在或已归档")  # type: ignore[return-value]
    return {"ok": True, "entry": entry}


# ---------------------------------------------------------------------------
# 领办记录
# ---------------------------------------------------------------------------
@router.get("/api/crack/claims")
def list_claims() -> dict[str, Any]:
    return {"ok": True, "items": crack_service().list_claims(), "total": len(crack_service().list_claims())}


@router.post("/api/crack/claims")
@router.post("/api/crack/claim")
def create_claim_body(payload: WorkflowPayload) -> dict[str, Any]:
    data = payload.model_dump()
    crack_id = data.get("crack_id") or data.get("crackId") or data.get("裂缝id")
    if crack_id is None:
        return soft_failure("提交领办需要 crack_id（裂缝记录 id）")  # type: ignore[return-value]
    entry, message = crack_service().create_claim(int(crack_id), data)
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.post("/api/crack/{crack_id}/claims")
@router.post("/api/crack/{crack_id}/claim")
def create_claim(crack_id: int, payload: WorkflowPayload) -> dict[str, Any]:
    entry, message = crack_service().create_claim(crack_id, payload.model_dump())
    return {"ok": entry is not None, "message": message, "entry": entry}


# ---------------------------------------------------------------------------
# 调度批次
# ---------------------------------------------------------------------------
@router.get("/api/crack/batches")
@router.get("/api/crack/dispatch-batches")
def list_batches() -> dict[str, Any]:
    batches = crack_service().list_batches()
    return {"ok": True, "items": batches, "total": len(batches)}


@router.get("/api/crack/batches/{batch_id}")
@router.get("/api/crack/dispatch-batches/{batch_id}")
def get_batch(batch_id: int) -> dict[str, Any]:
    batch = crack_service().get_batch(batch_id)
    if batch is None:
        return soft_failure(f"调度批次 {batch_id} 不存在")  # type: ignore[return-value]
    return {"ok": True, "entry": batch}


@router.post("/api/crack/batches")
@router.post("/api/crack/dispatch-batches")
def submit_batch(payload: WorkflowPayload) -> dict[str, Any]:
    batch, message = crack_service().submit_batch(payload.model_dump())
    return {"ok": batch is not None, "message": message, "entry": batch}


@router.post("/api/crack/batches/{batch_id}/process")
@router.post("/api/crack/batches/{batch_id}/handle")
@router.post("/api/crack/batches/{batch_id}/dispatch")
@router.post("/api/crack/dispatch-batches/{batch_id}/process")
@router.post("/api/crack/dispatch-batches/{batch_id}/dispatch")
def process_batch(batch_id: int) -> dict[str, Any]:
    credential, message = crack_service().process_batch(batch_id)
    return {"ok": credential is not None, "message": message, "entry": credential}


# ---------------------------------------------------------------------------
# 主办凭据与受理接收
# ---------------------------------------------------------------------------
@router.get("/api/crack/credentials")
def list_credentials() -> dict[str, Any]:
    credentials = crack_service().list_credentials()
    return {"ok": True, "items": credentials, "total": len(credentials)}


@router.get("/api/crack/credentials/{credential_id}")
def get_credential(credential_id: int) -> dict[str, Any]:
    credential = crack_service().get_credential(credential_id)
    if credential is None:
        return soft_failure(f"主办凭据 {credential_id} 不存在")  # type: ignore[return-value]
    return {"ok": True, "entry": credential}


@router.post("/api/crack/credentials/{credential_id}/receive")
@router.post("/api/crack/credentials/{credential_id}/confirm")
@router.post("/api/crack/credentials/{credential_id}/accept")
def receive_credential(credential_id: int, payload: WorkflowPayload) -> dict[str, Any]:
    receipt, message = crack_service().receive_credential(
        credential_id, payload.model_dump()
    )
    return {"ok": receipt is not None, "message": message, "entry": receipt}


@router.get("/api/crack/receipts")
def list_receipts() -> dict[str, Any]:
    receipts = crack_service().list_receipts()
    return {"ok": True, "items": receipts, "total": len(receipts)}


@router.post("/api/crack/receipts")
def create_receipt(payload: WorkflowPayload) -> dict[str, Any]:
    """以凭据 id 在请求体中指定受理（``{credential_id, receiver}``）的别名入口。"""
    data = payload.model_dump()
    credential_id = data.get("credential_id") or data.get("credentialId") or data.get("凭据id")
    if credential_id is None:
        return soft_failure("受理接收需要 credential_id（主办凭据 id）")  # type: ignore[return-value]
    receipt, message = crack_service().receive_credential(int(credential_id), data)
    return {"ok": receipt is not None, "message": message, "entry": receipt}


# ---------------------------------------------------------------------------
# 路段分界更正与归段结果接收（路段划分侧）
# ---------------------------------------------------------------------------
@router.post("/api/segment/{segment_id}/boundary")
def adjust_segment_boundary(segment_id: int, payload: WorkflowPayload) -> dict[str, Any]:
    entry, message = segment_service().adjust_boundary(segment_id, payload.model_dump())
    if entry is not None:
        # 分界更正后按凭据/接收快照刷新路段划分上的归段结果同步。
        crack_service().sync_attribution()
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.put("/api/segment/{segment_id}")
def update_segment(segment_id: int, payload: EntryPayload) -> dict[str, Any]:
    entry, message = segment_service().update_entry(segment_id, payload.merged_values())
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.post("/api/segment/{segment_id}/receive-attribution")
def receive_segment_attribution(segment_id: int, payload: WorkflowPayload) -> dict[str, Any]:
    entry, message = segment_service().receive_attribution(
        segment_id, payload.model_dump()
    )
    return {"ok": entry is not None, "message": message, "entry": entry}
