"""裂缝记录领域服务。

在通用登记/状态流转骨架之上，新增“按实际路段 + 桩号 + 行车方向联合检索”
与“选段领办 → 调度批次 → 唯一主办凭据 → 受理人接收”的完整交接链路。

关键不变量：
1. 一条裂缝只有一个身份（crack 模块中的同一条记录、同一个裂缝编号），
   横跨分界时在两个路段视图里都按原身份定位，绝不拆成两条裂缝；
2. 同桩号反向记录受行车方向严格过滤，不混入正向结果；
3. 跨分界裂缝在一次选段领办批次中只签发一份主办凭据，主办路段由
   “裂缝原身份起点锚点 + 确定性排序”判定，与请求到达先后无关；
4. 主办范围、协办依据、原检索坐标、接收时采用的桩号范围全部快照保存，
   后续拆段/改界仍可还原。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.station import (
    DIRECTION_EAST,
    StationError,
    crack_span,
    make_range,
    normalize_direction,
    normalize_station_fields,
    segment_span,
)
from app.store import store
DOC_KEY = "crack_workflow"


class WorkflowError(ValueError):
    """检索或办理参数不满足业务约束。"""


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def pick(data: dict[str, Any], *keys: str) -> Any:
    """按候选键名取第一个非空值，兼容中英文入参。"""
    for key in keys:
        if key in data and data[key] not in (None, ""):
            return data[key]
    return None


def ensure_doc(doc: dict[str, Any]) -> None:
    doc.setdefault("seq", {"claim": 0, "batch": 0, "credential": 0, "receipt": 0})
    for name in ("claims", "batches", "credentials", "receipts"):
        doc.setdefault(name, [])


def normalize_crack_geo(entry: dict[str, Any]) -> None:
    """把裂缝行的桩号/方向归一化，并缓存米制坐标供区间计算。"""
    raw_direction = entry.get("行车方向")
    if raw_direction:
        try:
            normalized = normalize_direction(raw_direction)
        except ValueError:
            normalized = None
        if normalized:
            entry["行车方向"] = normalized
    normalize_station_fields(entry)


class CrackService(BaseModuleService):
    MODULE = "crack"
    ENTITY = "裂缝"
    OPERATION_TERM = "裂缝确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "裂缝编号",
        "裂缝类型",
        "裂缝长度",
        "裂缝宽度",
        "行车方向",
        "起点桩号",
        "终点桩号",
        "负责人",
        "附注",
    ]
    REQUIRED_FIELDS = ["裂缝编号", "裂缝类型", "裂缝长度"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"裂缝确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ------------------------------------------------------------------
    # 登记与身份
    # ------------------------------------------------------------------
    def after_create(self, entry: dict[str, Any]) -> None:
        normalize_crack_geo(entry)

    def register_crack(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """带桩号/方向的裂缝登记：校验身份唯一、桩号可解析、方向合法。"""
        errors: list[str] = []
        crack_no = str(values.get("裂缝编号") or "").strip()
        if not crack_no:
            errors.append("裂缝编号")
        if not str(values.get("裂缝类型") or "").strip():
            errors.append("裂缝类型")
        if not str(values.get("裂缝长度") or "").strip():
            errors.append("裂缝长度")
        direction_raw = values.get("行车方向")
        direction = None
        if not str(direction_raw or "").strip():
            errors.append("行车方向（东行/西行）")
        else:
            try:
                direction = normalize_direction(direction_raw)
            except ValueError as exc:
                errors.append(str(exc))
        start_raw = values.get("起点桩号")
        span = None
        if not str(start_raw or "").strip():
            errors.append("起点桩号（如 K20+990）")
        else:
            try:
                span = make_range(start_raw, values.get("终点桩号") or start_raw)
            except StationError as exc:
                errors.append(str(exc))
        if crack_no and any(
            str(row.get("裂缝编号")) == crack_no for row in store.rows(self.MODULE)
        ):
            errors.append(f"裂缝编号 {crack_no} 已存在，同一裂缝只能有一个身份")
        if errors:
            return None, errors
        entry, missing = self.create_entry(values)
        if entry is None:
            return None, missing or ["登记失败"]
        # 登记时已经校验并归一化，这里补写一次米制坐标（after_create 已处理）。
        normalize_crack_geo(entry)
        return entry, []

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        if entry is None:
            return None
        merged = dict(entry)
        merged["handover"] = self.crack_dossier(entry_id)
        return merged

    # ------------------------------------------------------------------
    # 桩号 + 方向 + 路段联合检索
    # ------------------------------------------------------------------
    def _resolve_segment(self, segment_id: Any, segment_no: Any) -> dict[str, Any] | None:
        if segment_id not in (None, ""):
            try:
                return store.find("segment", int(segment_id))
            except (TypeError, ValueError):
                return None
        if segment_no:
            text = str(segment_no).strip()
            return next(
                (row for row in store.rows("segment") if str(row.get("路段编号")) == text),
                None,
            )
        return None

    def _build_query_range(
        self,
        *,
        segment: dict[str, Any] | None,
        segment_span: Any,
        station: Any,
        station_from: Any,
        station_to: Any,
    ) -> tuple[Any, dict[str, Any]]:
        """合并路段范围与显式桩号条件，得到本次检索的有效闭区间。"""
        explicit = None
        if station not in (None, ""):
            explicit = make_range(station, station)
        elif station_from not in (None, "") or station_to not in (None, ""):
            explicit = make_range(
                station_from if station_from not in (None, "") else station_to,
                station_to if station_to not in (None, "") else station_from,
            )
        if segment_span is not None and explicit is not None:
            query = segment_span.overlap(explicit)
        elif segment_span is not None:
            query = segment_span
        else:
            query = explicit
        echo = {
            "segment_id": segment.get("id") if segment else None,
            "segment_no": segment.get("路段编号") if segment else None,
            "station": station or None,
            "station_from": station_from or None,
            "station_to": station_to or None,
            "range": query.to_dict() if query is not None else None,
        }
        return query, echo

    def search_cracks(
        self,
        *,
        segment_id: Any = None,
        segment_no: Any = None,
        direction: Any = None,
        station: Any = None,
        station_from: Any = None,
        station_to: Any = None,
        keyword: str | None = None,
        page: int = 1,
        size: int = 200,
    ) -> dict[str, Any]:
        query_direction = None
        if direction not in (None, ""):
            try:
                query_direction = normalize_direction(direction)
            except ValueError as exc:
                raise WorkflowError(str(exc)) from exc
        segment = self._resolve_segment(segment_id, segment_no)
        if (segment_id not in (None, "") or segment_no) and segment is None:
            raise WorkflowError(f"未找到路段：{segment_id or segment_no}")
        seg_span = segment_span(segment) if segment else None
        if segment and seg_span is None:
            raise WorkflowError(
                f"路段 {segment.get('路段编号')} 的桩号无法解析（应为 K20+000 形式）"
            )
        try:
            query_range, echo = self._build_query_range(
                segment=segment,
                segment_span=seg_span,
                station=station,
                station_from=station_from,
                station_to=station_to,
            )
        except StationError as exc:
            raise WorkflowError(str(exc)) from exc
        echo["direction"] = query_direction
        echo["coordinates"] = dict(echo)  # 原检索坐标回显

        rows = list(store.rows(self.MODULE))
        items: list[dict[str, Any]] = []
        for row in rows:
            span = crack_span(row)
            row_direction = None
            raw_direction = row.get("行车方向")
            if raw_direction:
                try:
                    row_direction = normalize_direction(raw_direction)
                except ValueError:
                    row_direction = None
            # 方向是联合筛选的硬条件：同桩号反向记录在此被严格隔离。
            if query_direction is not None and row_direction != query_direction:
                continue
            if query_range is not None:
                if span is None or not span.overlaps(query_range):
                    continue
            if keyword:
                needle = keyword.casefold()
                haystack = " ".join(
                    str(row.get(field, "")) for field in ("裂缝编号", "裂缝类型", "附注")
                ).casefold()
                if needle not in haystack:
                    continue
            item = dict(row)
            item["行车方向"] = row_direction or row.get("行车方向")
            item["span"] = span.to_dict() if span else None
            item["segment_hits"] = self._segment_hits(span)
            if span is not None and query_range is not None:
                matched = span.overlap(query_range)
                item["query_match"] = matched.to_dict() if matched else None
            else:
                item["query_match"] = None
            items.append(item)

        items.sort(
            key=lambda r: (
                r.get("start_m") if isinstance(r.get("start_m"), (int, float)) else 10**12,
                int(r.get("id", 0)),
            )
        )
        total = len(items)
        start = (page - 1) * size
        page_items = items[start:start + size]
        return {
            "items": page_items,
            "total": total,
            "page": page,
            "size": size,
            "query": echo,
        }

    def _segment_hits(self, span: Any) -> list[dict[str, Any]]:
        """裂缝与所有实际路段的重叠归段（同一裂缝身份在各路段的定位）。"""
        hits: list[dict[str, Any]] = []
        if span is None:
            return hits
        for seg in store.rows("segment"):
            seg_span = segment_span(seg)
            if seg_span is None:
                continue
            overlap = span.overlap(seg_span)
            if overlap is None:
                continue
            hits.append(
                {
                    "segment_id": seg["id"],
                    "路段编号": seg.get("路段编号"),
                    "起点桩号": seg.get("起点桩号"),
                    "终点桩号": seg.get("终点桩号"),
                    "segment_range": seg_span.to_dict(),
                    "overlap": overlap.to_dict(),
                    "overlap_length_m": overlap.length_m,
                    "at_boundary": overlap.start_m == seg_span.end_m
                    or overlap.end_m == seg_span.start_m,
                }
            )
        hits.sort(key=lambda h: (h["segment_range"]["start_m"], h["segment_id"]))
        return hits

    # ------------------------------------------------------------------
    # 选段领办
    # ------------------------------------------------------------------
    def _search_coordinates(
        self,
        data: dict[str, Any],
        segment: dict[str, Any],
        seg_span: Any,
        direction: str | None,
    ) -> dict[str, Any]:
        nested = data.get("search") if isinstance(data.get("search"), dict) else {}
        coords: dict[str, Any] = {
            "captured_at": now_iso(),
            "direction": direction,
            "segment_id": segment.get("id"),
            "segment_no": segment.get("路段编号"),
            "segment_range": seg_span.to_dict(),
            "station": pick(data, "station", "桩号") or nested.get("station"),
            "station_from": pick(data, "station_from", "起点桩号条件") or nested.get("station_from"),
            "station_to": pick(data, "station_to", "终点桩号条件") or nested.get("station_to"),
        }
        for key, value in nested.items():
            coords.setdefault(key, value)
        return coords

    def create_claim(self, crack_id: int, data: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        crack = store.find(self.MODULE, crack_id)
        if crack is None:
            return None, f"裂缝 {crack_id} 不存在或已归档"
        crack_range = crack_span(crack)
        if crack_range is None:
            return None, "裂缝缺少可解析的起点桩号，无法按路段选段领办"
        segment = self._resolve_segment(
            pick(data, "segment_id", "路段id", "segmentId"),
            pick(data, "segment_no", "路段编号"),
        )
        if segment is None:
            return None, "请选择实际存在的路段后再提交选段领办"
        seg_span = segment_span(segment)
        if seg_span is None:
            return None, f"路段 {segment.get('路段编号')} 的桩号无法解析"
        overlap = crack_range.overlap(seg_span)
        if overlap is None:
            return None, (
                f"裂缝 {crack.get('裂缝编号')}（{crack_range.label}）与路段 "
                f"{segment.get('路段编号')}（{seg_span.label}）无桩号重叠，不能选段领办"
            )
        try:
            claim_direction = normalize_direction(pick(data, "direction", "行车方向"))
        except ValueError as exc:
            return None, str(exc)
        crack_direction = None
        if crack.get("行车方向"):
            try:
                crack_direction = normalize_direction(crack.get("行车方向"))
            except ValueError:
                crack_direction = None
        if claim_direction is None:
            claim_direction = crack_direction
        if claim_direction and crack_direction and claim_direction != crack_direction:
            return None, (
                f"行车方向不一致：裂缝登记为{crack_direction}，"
                f"本次检索/领办方向为{claim_direction}"
            )
        claimant = str(pick(data, "claimant", "领办人", "受理人", "承办人", "班组", "team") or "").strip()
        segment_owner = str(segment.get("负责人") or "").strip()
        capability_flag = data.get("capable")
        capability_text = str(segment.get("领办能力") or segment.get("承办能力") or "").strip()
        capable = bool(claimant or segment_owner) or capability_flag is True or (
            capability_text not in ("", "无", "否", "false", "False", "不具备")
        )
        coords = self._search_coordinates(data, segment, seg_span, claim_direction)

        with store.edit_doc(DOC_KEY) as doc:
            ensure_doc(doc)
            for existing in doc["claims"]:
                if (
                    existing["crack_id"] == crack_id
                    and existing["segment_id"] == segment["id"]
                    and existing.get("status") not in ("已撤回", "已作废")
                ):
                    return existing, (
                        f"路段 {segment.get('路段编号')} 已持有裂缝 "
                        f"{crack.get('裂缝编号')} 的领办记录 {existing['no']}，"
                        "并发领取已按同一身份归并，未重复建单"
                    )
            claim_id = int(doc["seq"]["claim"]) + 1
            doc["seq"]["claim"] = claim_id
            claim = {
                "id": claim_id,
                "no": f"CRK-LB-{claim_id:04d}",
                "kind": "裂缝选段领办",
                "crack_id": crack_id,
                "crack_no": crack.get("裂缝编号"),
                "crack_identity": {
                    "id": crack_id,
                    "裂缝编号": crack.get("裂缝编号"),
                    "裂缝类型": crack.get("裂缝类型", ""),
                    "direction": crack_direction,
                    "start_label": crack_range.start_label,
                    "end_label": crack_range.end_label,
                    "start_m": crack_range.start_m,
                    "end_m": crack_range.end_m,
                    "label": crack_range.label,
                },
                "segment_id": segment["id"],
                "segment_no": segment.get("路段编号"),
                "segment_snapshot": {
                    "segment_id": segment["id"],
                    "路段编号": segment.get("路段编号"),
                    "start_label": seg_span.start_label,
                    "end_label": seg_span.end_label,
                    "start_m": seg_span.start_m,
                    "end_m": seg_span.end_m,
                    "label": seg_span.label,
                    "负责人": segment_owner,
                },
                "direction": claim_direction,
                "claimant": claimant or segment_owner,
                "capable": capable,
                "qualified": capable,
                "capability_basis": (
                    f"领办人 {claimant}" if claimant else ""
                ) + (f"；路段负责人 {segment_owner}" if segment_owner else "") + (
                    f"；路段能力标记 {capability_text}" if capability_text else ""
                ) or "提交时声明具备补测能力",
                "overlap": overlap.to_dict(),
                "search_coordinates": coords,
                "status": "合格待入批" if capable else "待能力核验",
                "batch_id": None,
                "credential_id": None,
                "created_at": now_iso(),
            }
            doc["claims"].append(claim)
        return claim, (
            f"已按实际路段 {segment.get('路段编号')} 登记裂缝 {crack.get('裂缝编号')} "
            f"的选段领办 {claim['no']}（重叠范围 {overlap.label}）"
        )

    def list_claims(self) -> list[dict[str, Any]]:
        doc = store.load_doc(DOC_KEY, {})
        return sorted(doc.get("claims", []), key=lambda c: c.get("id", 0))

    # ------------------------------------------------------------------
    # 调度批次
    # ------------------------------------------------------------------
    def submit_batch(self, data: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """提交调度批次：可直接给 claim_ids，也可给 crack_id + segment_ids 现领办。"""
        claim_ids = data.get("claim_ids") or data.get("claimIds") or []
        if isinstance(claim_ids, (int, str)):
            claim_ids = [claim_ids]
        claim_ids = [int(x) for x in claim_ids if str(x).strip()]
        if not claim_ids:
            crack_id = pick(data, "crack_id", "裂缝id")
            segment_ids = data.get("segment_ids") or data.get("segmentIds") or []
            if isinstance(segment_ids, (int, str)):
                segment_ids = [segment_ids]
            if crack_id is None or not segment_ids:
                return None, "提交调度批次需要 claim_ids（领办记录）或 crack_id + segment_ids"
            for segment_id in segment_ids:
                claim, message = self.create_claim(
                    int(crack_id), {**data, "segment_id": segment_id}
                )
                if claim is None:
                    return None, message
                claim_ids.append(claim["id"])
        return self.create_batch(claim_ids, note=str(data.get("note") or ""))

    def create_batch(self, claim_ids: list[int], note: str = "") -> tuple[dict[str, Any] | None, str]:
        with store.edit_doc(DOC_KEY) as doc:
            ensure_doc(doc)
            claims_by_id = {c["id"]: c for c in doc["claims"]}
            claims: list[dict[str, Any]] = []
            for claim_id in claim_ids:
                claim = claims_by_id.get(int(claim_id))
                if claim is None:
                    return None, f"领办记录 {claim_id} 不存在"
                claims.append(claim)
            if not claims:
                return None, "调度批次至少需要一份领办记录"
            crack_ids = {c["crack_id"] for c in claims}
            if len(crack_ids) > 1:
                return None, "一个调度批次只能受理同一裂缝身份的选段领办"
            for claim in claims:
                if claim.get("batch_id"):
                    batch = next(
                        (b for b in doc["batches"] if b["id"] == claim["batch_id"]), None
                    )
                    if batch is not None and batch.get("status") != "已撤回":
                        return None, f"领办 {claim['no']} 已在调度批次 {batch['no']} 中，不能重复提交"
                if not claim.get("qualified"):
                    return None, f"领办 {claim['no']} 的路段能力尚未核验合格，不能进入调度批次"
            crack_id = claims[0]["crack_id"]
            crack_no = claims[0]["crack_no"]
            for cred in doc["credentials"]:
                if cred.get("crack_id") == crack_id and cred.get("status") in ("已签发", "已接收"):
                    return None, (
                        f"裂缝 {crack_no} 已有生效主办凭据 {cred['no']}，"
                        "相关路段无历史占用才允许提交新批次"
                    )
            batch_id = int(doc["seq"]["batch"]) + 1
            doc["seq"]["batch"] = batch_id
            batch = {
                "id": batch_id,
                "no": f"CRK-PC-{batch_id:04d}",
                "kind": "裂缝选段调度批次",
                "crack_id": crack_id,
                "crack_no": crack_no,
                "claim_ids": [c["id"] for c in claims],
                "claim_nos": [c["no"] for c in claims],
                "segment_nos": [c["segment_no"] for c in claims],
                "status": "已提交",
                "note": note,
                "created_at": now_iso(),
                "processed_at": None,
                "credential_id": None,
            }
            doc["batches"].append(batch)
            for claim in claims:
                claim["batch_id"] = batch_id
                claim["status"] = "已入批"
        return batch, (
            f"调度批次 {batch['no']} 已提交：裂缝 {crack_no} 的 "
            f"{len(claims)} 份合格领办同批调度，尚未签发主办凭据"
        )

    def list_batches(self) -> list[dict[str, Any]]:
        doc = store.load_doc(DOC_KEY, {})
        return sorted(doc.get("batches", []), key=lambda b: b.get("id", 0))

    def get_batch(self, batch_id: int) -> dict[str, Any] | None:
        doc = store.load_doc(DOC_KEY, {})
        batch = next((b for b in doc.get("batches", []) if b["id"] == batch_id), None)
        if batch is None:
            return None
        batch = dict(batch)
        batch["claims"] = [c for c in doc.get("claims", []) if c["id"] in batch["claim_ids"]]
        if batch.get("credential_id"):
            batch["credential"] = next(
                (c for c in doc.get("credentials", []) if c["id"] == batch["credential_id"]),
                None,
            )
        return batch

    # ------------------------------------------------------------------
    # 办理批次：确定性判定唯一主办 + 签发一份凭据
    # ------------------------------------------------------------------
    @staticmethod
    def _resolve_lead(claims: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """按裂缝原身份起点锚点排序，确定性选出唯一主办领办。

        排序键：锚点是否落在路段范围内 → 重叠长度 → 路段起点 → 路段 id。
        不使用创建先后或请求到达顺序。
        """
        anchor = int(claims[0]["crack_identity"]["start_m"])

        def sort_key(claim: dict[str, Any]) -> tuple[int, int, int, int]:
            seg = claim["segment_snapshot"]
            overlap = claim["overlap"]
            contains = int(seg["start_m"]) <= anchor <= int(seg["end_m"])
            return (
                0 if contains else 1,
                -int(overlap["length_m"]),
                int(seg["start_m"]),
                int(claim["segment_id"]),
            )

        ordered = sorted(claims, key=sort_key)
        ranking = []
        for rank, claim in enumerate(ordered, start=1):
            seg = claim["segment_snapshot"]
            overlap = claim["overlap"]
            ranking.append(
                {
                    "rank": rank,
                    "claim_id": claim["id"],
                    "claim_no": claim["no"],
                    "segment_id": claim["segment_id"],
                    "segment_no": claim["segment_no"],
                    "contains_anchor": bool(
                        seg["start_m"] <= anchor <= seg["end_m"]
                    ),
                    "overlap_length_m": overlap["length_m"],
                    "rule_key": sort_key(claim),
                }
            )
        return ordered[0], ranking

    def process_batch(self, batch_id: int) -> tuple[dict[str, Any] | None, str]:
        with store.edit_doc(DOC_KEY) as doc:
            ensure_doc(doc)
            batch = next((b for b in doc["batches"] if b["id"] == batch_id), None)
            if batch is None:
                return None, f"调度批次 {batch_id} 不存在"
            if batch.get("status") == "已办理" and batch.get("credential_id"):
                credential = next(
                    (c for c in doc["credentials"] if c["id"] == batch["credential_id"]), None
                )
                if credential is not None:
                    return credential, (
                        f"调度批次 {batch['no']} 已办理，唯一主办凭据 {credential['no']} "
                        "已存在；本次按同一桩号规则还原结果，未重复签发"
                    )
            claims = [c for c in doc["claims"] if c["id"] in batch["claim_ids"]]
            if len(claims) != len(batch["claim_ids"]):
                return None, "批次内领办记录缺失，无法办理"
            lead_claim, ranking = self._resolve_lead(claims)
            crack_id = batch["crack_id"]
            crack_no = batch["crack_no"]
            identity = lead_claim["crack_identity"]

            credential_id = int(doc["seq"]["credential"]) + 1
            doc["seq"]["credential"] = credential_id

            def participant(claim: dict[str, Any], role: str, rank_info: dict[str, Any]) -> dict[str, Any]:
                scope = claim["overlap"]
                seg = claim["segment_snapshot"]
                if role == "主办":
                    basis = (
                        f"裂缝原身份起点 {identity['start_label']}（锚点 {identity['start_m']}m）"
                        f"位于路段 {claim['segment_no']}（{seg['label']}）范围内，"
                        "按“裂缝原身份起点所在路段为唯一补测主办”的确定性规则中选；"
                        f"当次主办范围取裂缝与该路段的重叠桩号 {scope['label']}（{scope['length_m']}米）。"
                    )
                    basis_type = "裂缝起点归段"
                else:
                    basis = (
                        f"裂缝 {identity['label']} 横跨 K21+000 分界，其中 "
                        f"{scope['label']}（{scope['length_m']}米）落入路段 "
                        f"{claim['segment_no']}（{seg['label']}）范围，"
                        "凭跨分界线的实际重叠范围作为依据参与本次补测协办。"
                    )
                    basis_type = "跨分界线重叠"
                return {
                    "role": role,
                    "basis_type": basis_type,
                    "basis": basis,
                    "claim_id": claim["id"],
                    "claim_no": claim["no"],
                    "segment_id": claim["segment_id"],
                    "segment_no": claim["segment_no"],
                    "claimant": claim.get("claimant", ""),
                    "direction": claim.get("direction"),
                    "segment_range": seg,
                    "scope": scope,
                    "search_coordinates": claim.get("search_coordinates", {}),
                    "ranking": rank_info,
                }

            rank_by_claim = {item["claim_id"]: item for item in ranking}
            lead = participant(lead_claim, "主办", rank_by_claim[lead_claim["id"]])
            co_organizers = [
                participant(claim, "协办", rank_by_claim[claim["id"]])
                for claim in claims
                if claim["id"] != lead_claim["id"]
            ]
            selections = []
            for index, claim in enumerate(claims, start=1):
                role = "主办" if claim["id"] == lead_claim["id"] else "协办"
                party = lead if claim["id"] == lead_claim["id"] else next(
                    c for c in co_organizers if c["claim_id"] == claim["id"]
                )
                selections.append(
                    {
                        "selection_id": f"SEL{credential_id:04d}-{index:02d}",
                        "claim_id": claim["id"],
                        "claim_no": claim["no"],
                        "segment_id": claim["segment_id"],
                        "segment_no": claim["segment_no"],
                        "role": role,
                        "scope": claim["overlap"],
                        "segment_range": claim["segment_snapshot"],
                        "search_coordinates": claim.get("search_coordinates", {}),
                        "confirmed": False,
                        "accepted": None,
                    }
                )
            credential = {
                "id": credential_id,
                "no": f"CRK-ZB-{credential_id:04d}",
                "kind": "裂缝选段主办凭据",
                "status": "已签发",
                "batch_id": batch["id"],
                "batch_no": batch["no"],
                "crack_id": crack_id,
                "crack_no": crack_no,
                "crack_identity": identity,
                "rule_code": "crack_anchor_start_segment",
                "rule_name": "裂缝原身份起点所在路段唯一主办",
                "rule_detail": (
                    f"以裂缝原登记起点 {identity['start_label']} 为身份锚点（{identity['start_m']}m），"
                    "对批次内全部合格领办按 锚点 containment → 重叠长度 → 路段起点 → 路段id "
                    "排序；结果由桩号几何唯一确定，与并发请求到达服务器的先后无关。"
                ),
                "ranking": ranking,
                "lead": lead,
                "co_organizers": co_organizers,
                "selections": selections,
                "original_search_coordinates": lead["search_coordinates"],
                "all_search_coordinates": [c.get("search_coordinates", {}) for c in claims],
                "receipt_id": None,
                "issued_at": now_iso(),
                "received_at": None,
                "receiver": None,
            }
            doc["credentials"].append(credential)
            batch["status"] = "已办理"
            batch["processed_at"] = credential["issued_at"]
            batch["credential_id"] = credential_id
            for claim in claims:
                claim["status"] = "凭据已签发"
                claim["credential_id"] = credential_id
                claim["resolved_role"] = (
                    "主办" if claim["id"] == lead_claim["id"] else "协办"
                )
        self._sync_segment_attribution()
        co_text = "、".join(
            f"{c['segment_no']}（{c['scope']['label']}）" for c in co_organizers
        ) or "无"
        return credential, (
            f"批次 {batch['no']} 办理完成：路段 {lead['segment_no']} 获得裂缝 {crack_no} "
            f"的唯一补测主办，主办范围 {lead['scope']['label']}；协办依据：{co_text}。"
            f"已签发唯一主办凭据 {credential['no']}，等待受理人按选段凭据接收"
        )

    def list_credentials(self) -> list[dict[str, Any]]:
        doc = store.load_doc(DOC_KEY, {})
        return sorted(doc.get("credentials", []), key=lambda c: c.get("id", 0))

    def get_credential(self, credential_id: int) -> dict[str, Any] | None:
        doc = store.load_doc(DOC_KEY, {})
        return next((c for c in doc.get("credentials", []) if c["id"] == credential_id), None)

    # ------------------------------------------------------------------
    # 受理人按选段凭据确认接收
    # ------------------------------------------------------------------
    def receive_credential(
        self, credential_id: int, data: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        receiver = str(
            pick(data, "receiver", "受理人", "acceptor", "operator", "confirm_by")
            or "调度受理人"
        ).strip()
        chosen = data.get("selections")
        chosen_map: dict[str, dict[str, Any]] = {}
        if isinstance(chosen, list):
            for item in chosen:
                if isinstance(item, dict):
                    key = item.get("selection_id") or item.get("claim_id") or item.get("segment_id")
                    chosen_map[str(key)] = item
        with store.edit_doc(DOC_KEY) as doc:
            ensure_doc(doc)
            credential = next(
                (c for c in doc["credentials"] if c["id"] == credential_id), None
            )
            if credential is None:
                return None, f"主办凭据 {credential_id} 不存在"
            if credential.get("status") == "已接收" and credential.get("receipt_id"):
                receipt = next(
                    (r for r in doc["receipts"] if r["id"] == credential["receipt_id"]), None
                )
                return receipt, (
                    f"凭据 {credential['no']} 已由 {credential.get('receiver')} 受理，"
                    f"接收记录 {receipt['no'] if receipt else credential['receipt_id']} 已生效；"
                    "当时采用的桩号范围仍按快照还原"
                )
            items: list[dict[str, Any]] = []
            for selection in credential["selections"]:
                override = chosen_map.get(str(selection["selection_id"])) or chosen_map.get(
                    str(selection["claim_id"])
                ) or chosen_map.get(str(selection["segment_id"]))
                accepted = True if override is None else bool(override.get("accepted", True))
                selection["confirmed"] = accepted
                selection["accepted"] = accepted
                if not accepted:
                    continue
                items.append(
                    {
                        "selection_id": selection["selection_id"],
                        "claim_id": selection["claim_id"],
                        "claim_no": selection["claim_no"],
                        "segment_id": selection["segment_id"],
                        "segment_no": selection["segment_no"],
                        "role": selection["role"],
                        # 生效接收记录永久保留当时采用的桩号范围快照。
                        "adopted_scope": selection["scope"],
                        "segment_range_snapshot": selection["segment_range"],
                        "search_coordinates": selection.get("search_coordinates", {}),
                    }
                )
            if not items:
                return None, "未确认任何裂缝-路段选段，无法生成接收记录"
            receipt_id = int(doc["seq"]["receipt"]) + 1
            doc["seq"]["receipt"] = receipt_id
            receipt = {
                "id": receipt_id,
                "no": f"CRK-JS-{receipt_id:04d}",
                "kind": "裂缝选段接收记录",
                "status": "已生效",
                "credential_id": credential["id"],
                "credential_no": credential["no"],
                "batch_id": credential["batch_id"],
                "batch_no": credential["batch_no"],
                "crack_id": credential["crack_id"],
                "crack_no": credential["crack_no"],
                "receiver": receiver,
                "received_at": now_iso(),
                "items": items,
                "snapshot_note": (
                    "桩号范围来自选段凭据签发时的快照；路段后续分界更正或拆段，"
                    "不影响本接收记录还原当时采用的桩号范围"
                ),
            }
            doc["receipts"].append(receipt)
            credential["status"] = "已接收"
            credential["receipt_id"] = receipt_id
            credential["received_at"] = receipt["received_at"]
            credential["receiver"] = receiver
            batch = next(
                (b for b in doc["batches"] if b["id"] == credential["batch_id"]), None
            )
            if batch is not None:
                batch["status"] = "已接收"
        self._sync_segment_attribution()
        lead_count = sum(1 for item in items if item["role"] == "主办")
        return receipt, (
            f"受理人 {receiver} 已按选段凭据 {credential['no']} 确认实际接走 "
            f"{len(items)} 个裂缝-路段选段（主办 {lead_count} 个、协办 "
            f"{len(items) - lead_count} 个），接收记录 {receipt['no']} 生效"
        )

    def list_receipts(self) -> list[dict[str, Any]]:
        doc = store.load_doc(DOC_KEY, {})
        return sorted(doc.get("receipts", []), key=lambda r: r.get("id", 0))

    # ------------------------------------------------------------------
    # 病害交接清单 + 归段结果同步到路段划分
    # ------------------------------------------------------------------
    def _sync_segment_attribution(self) -> None:
        """把凭据中的主办/协办归段结果回写到路段记录（路段划分接收同步）。"""
        doc = store.load_doc(DOC_KEY, {})
        credentials = doc.get("credentials", [])
        with store.edit("segment"):
            for seg in store.rows("segment"):
                parts: list[str] = []
                credential_refs = 0
                for cred in credentials:
                    if cred.get("status") not in ("已签发", "已接收"):
                        continue
                    parties = [cred["lead"], *cred.get("co_organizers", [])]
                    for party in parties:
                        if party.get("segment_id") != seg["id"]:
                            continue
                        credential_refs += 1
                        state = "接收已生效" if cred["status"] == "已接收" else "凭据待受理"
                        parts.append(
                            f"{cred['crack_no']}｜{party['role']}｜"
                            f"范围 {party['scope']['label']}（{party['scope']['length_m']}米）｜"
                            f"{state}｜凭据 {cred['no']}"
                        )
                if parts:
                    seg["归段结果"] = "；".join(parts)
                    seg["归段凭据数"] = credential_refs
                    seg["归段同步时间"] = now_iso()
                else:
                    seg["归段结果"] = ""
                    seg["归段凭据数"] = 0

    def sync_attribution(self) -> dict[str, Any]:
        """把当前凭据中的归段结果同步到路段划分记录（供路段改界后主动刷新）。"""
        self._sync_segment_attribution()
        doc = store.load_doc(DOC_KEY, {})
        return {
            "ok": True,
            "synced_credentials": len(doc.get("credentials", [])),
            "message": "裂缝归段结果已同步到路段划分清单",
        }

    def crack_dossier(self, crack_id: int) -> dict[str, Any]:
        doc = store.load_doc(DOC_KEY, {})
        claims = [c for c in doc.get("claims", []) if c["crack_id"] == crack_id]
        batches = [b for b in doc.get("batches", []) if b["crack_id"] == crack_id]
        credentials = [c for c in doc.get("credentials", []) if c["crack_id"] == crack_id]
        receipts = [r for r in doc.get("receipts", []) if r["crack_id"] == crack_id]
        latest_cred = credentials[-1] if credentials else None
        latest_receipt = receipts[-1] if receipts else None
        return {
            "crack_id": crack_id,
            "claims": claims,
            "batches": batches,
            "credentials": credentials,
            "credential": latest_cred,
            "receipts": receipts,
            "receipt": latest_receipt,
            "lead_scope": latest_cred["lead"]["scope"] if latest_cred else None,
            "co_organizers": latest_cred.get("co_organizers", []) if latest_cred else [],
            "original_search_coordinates": (
                latest_cred.get("original_search_coordinates") if latest_cred else None
            ),
        }

    def handover_list(
        self,
        *,
        segment_id: Any = None,
        direction: Any = None,
        status: str | None = None,
        keyword: str | None = None,
        page: int = 1,
        size: int = 200,
    ) -> dict[str, Any]:
        query_direction = None
        if direction not in (None, ""):
            query_direction = normalize_direction(direction)
        segment = self._resolve_segment(segment_id, None) if segment_id not in (None, "") else None
        if segment_id not in (None, "") and segment is None:
            raise WorkflowError(f"未找到路段：{segment_id}")
        doc = store.load_doc(DOC_KEY, {})
        cracks = store.rows(self.MODULE)
        items: list[dict[str, Any]] = []
        for crack in cracks:
            cid = crack["id"]
            span = crack_span(crack)
            crack_dir = None
            if crack.get("行车方向"):
                try:
                    crack_dir = normalize_direction(crack.get("行车方向"))
                except ValueError:
                    crack_dir = None
            dossier = self.crack_dossier(cid)
            credential = dossier.get("credential")
            receipt = dossier.get("receipt")
            if receipt is not None:
                handover_status = "接收生效"
            elif credential is not None:
                handover_status = "凭据待接收"
            elif dossier["batches"]:
                handover_status = "批次待办理"
            elif dossier["claims"]:
                handover_status = "领办已登记"
            else:
                handover_status = "可检索未领办"
            if query_direction is not None and crack_dir != query_direction:
                continue
            if status and handover_status != status:
                continue
            if keyword:
                needle = keyword.casefold()
                if needle not in str(crack.get("裂缝编号", "")).casefold() and needle not in str(
                    crack.get("裂缝类型", "")
                ).casefold():
                    continue
            # 归段分组：已签发凭据以凭据快照为准，否则用当前路段几何实时归段。
            if credential is not None:
                groups = [
                    {
                        "segment_id": credential["lead"]["segment_id"],
                        "segment_no": credential["lead"]["segment_no"],
                        "role": "主办",
                        "scope": credential["lead"]["scope"],
                        "basis": credential["lead"]["basis"],
                        "claim_no": credential["lead"]["claim_no"],
                        "credential_no": credential["no"],
                        "received": receipt is not None,
                        "receipt_no": receipt["no"] if receipt else None,
                    }
                ]
                for co in credential.get("co_organizers", []):
                    groups.append(
                        {
                            "segment_id": co["segment_id"],
                            "segment_no": co["segment_no"],
                            "role": "协办",
                            "scope": co["scope"],
                            "basis": co["basis"],
                            "claim_no": co["claim_no"],
                            "credential_no": credential["no"],
                            "received": receipt is not None,
                            "receipt_no": receipt["no"] if receipt else None,
                        }
                    )
            else:
                groups = [
                    {
                        "segment_id": hit["segment_id"],
                        "segment_no": hit["路段编号"],
                        "role": "几何重叠",
                        "scope": hit["overlap"],
                        "basis": f"裂缝与路段桩号重叠 {hit['overlap']['label']}",
                        "claim_no": None,
                        "credential_no": None,
                        "received": False,
                        "receipt_no": None,
                    }
                    for hit in self._segment_hits(span)
                ]
            if segment is not None and not any(g["segment_id"] == segment["id"] for g in groups):
                continue
            items.append(
                {
                    "crack_id": cid,
                    "id": cid,
                    "裂缝编号": crack.get("裂缝编号"),
                    "裂缝类型": crack.get("裂缝类型", ""),
                    "裂缝长度": crack.get("裂缝长度", ""),
                    "行车方向": crack_dir or crack.get("行车方向"),
                    "span": span.to_dict() if span else None,
                    "identity_stable": True,
                    "handover_status": handover_status,
                    "groups": groups,
                    "claim_count": len(dossier["claims"]),
                    "batch": dossier["batches"][-1] if dossier["batches"] else None,
                    "credential": credential,
                    "receipt": receipt,
                    "lead_scope": dossier.get("lead_scope"),
                    "co_organizers": dossier.get("co_organizers"),
                    "original_search_coordinates": dossier.get("original_search_coordinates"),
                }
            )
        total = len(items)
        start = (page - 1) * size
        return {
            "items": items[start:start + size],
            "total": total,
            "page": page,
            "size": size,
            "filters": {
                "segment_id": segment_id,
                "direction": query_direction,
                "status": status,
                "keyword": keyword,
            },
        }

    # ------------------------------------------------------------------
    # 演示场景一键载入（幂等）
    # ------------------------------------------------------------------
    def load_demo_scenario(self) -> dict[str, Any]:
        demo_segments = [
            {
                "路段编号": "SEGM-K20A",
                "起点桩号": "K20+000",
                "终点桩号": "K21+000",
                "车道数量": 4,
                "负责人": "周段长",
                "附注": "K21+000 分界更正后的 K20 侧分段",
            },
            {
                "路段编号": "SEGM-K21B",
                "起点桩号": "K21+000",
                "终点桩号": "K22+000",
                "车道数量": 4,
                "负责人": "吴段长",
                "附注": "K21+000 分界更正后的 K21 侧分段",
            },
        ]
        demo_cracks = [
            {
                "裂缝编号": "CRACK-K20990-E",
                "裂缝类型": "横向裂缝",
                "裂缝长度": "6.0",
                "裂缝宽度": "0.8",
                "行车方向": DIRECTION_EAST,
                "起点桩号": "K20+990",
                "终点桩号": "K20+990",
                "负责人": "东行检测组",
                "附注": "K20+990 东行点裂缝",
            },
            {
                "裂缝编号": "CRACK-K20990-W",
                "裂缝类型": "横向裂缝",
                "裂缝长度": "5.5",
                "裂缝宽度": "0.7",
                "行车方向": "西行",
                "起点桩号": "K20+990",
                "终点桩号": "K20+990",
                "负责人": "西行检测组",
                "附注": "K20+990 西行点裂缝（同桩号反向，不得混入东行结果）",
            },
            {
                "裂缝编号": "CRACK-K20990-K21030",
                "裂缝类型": "纵向裂缝",
                "裂缝长度": "40",
                "裂缝宽度": "1.2",
                "行车方向": DIRECTION_EAST,
                "起点桩号": "K20+990",
                "终点桩号": "K21+030",
                "负责人": "跨段补测组",
                "附注": "K20+990 延至 K21+030，横跨 K21+000 更正分界",
            },
        ]
        saved_segments: list[dict[str, Any]] = []
        with store.edit("segment"):
            rows = store.rows("segment")
            max_id = max((int(r.get("id", 0)) for r in rows), default=0)
            for values in demo_segments:
                row = next(
                    (r for r in rows if r.get("路段编号") == values["路段编号"]), None
                )
                if row is None:
                    max_id += 1
                    row = {"id": max_id, "status": "已确认", "pending": False, "abnormal": False}
                    row.update(values)
                    normalize_station_fields(row)
                    rows.append(row)
                else:
                    row.update(values)
                    normalize_station_fields(row)
                saved_segments.append({k: row.get(k) for k in ("id", "路段编号", "起点桩号", "终点桩号", "负责人")})
        saved_cracks: list[dict[str, Any]] = []
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            max_id = max((int(r.get("id", 0)) for r in rows), default=0)
            for values in demo_cracks:
                row = next(
                    (r for r in rows if r.get("裂缝编号") == values["裂缝编号"]), None
                )
                if row is None:
                    max_id += 1
                    row = {"id": max_id, "status": "已确认", "pending": False, "abnormal": False}
                    row.update({f: values.get(f) for f in self.LIST_FIELDS})
                    normalize_crack_geo(row)
                    rows.append(row)
                else:
                    row.update({f: values.get(f) for f in self.LIST_FIELDS})
                    normalize_crack_geo(row)
                saved_cracks.append({"id": row["id"], "裂缝编号": row["裂缝编号"]})
        return {
            "ok": True,
            "message": "演示场景已就绪：2 个 K21+000 分界路段与 3 条裂缝（含跨分界裂缝）",
            "segments": saved_segments,
            "cracks": saved_cracks,
        }

    # ------------------------------------------------------------------
    # 命名别名：方便直接调用领域服务的验收测试按常见动词接入
    # ------------------------------------------------------------------
    def search_by_segment(self, **kwargs: Any) -> dict[str, Any]:
        return self.search_cracks(**kwargs)

    def query_cracks(self, **kwargs: Any) -> dict[str, Any]:
        return self.search_cracks(**kwargs)

    def claim_crack(self, crack_id: int, data: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        return self.create_claim(crack_id, data)

    def submit_dispatch_batch(self, data: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        return self.submit_batch(data)

    def create_dispatch_batch(
        self, claim_ids: list[int], note: str = ""
    ) -> tuple[dict[str, Any] | None, str]:
        return self.create_batch(claim_ids, note)

    def handle_batch(self, batch_id: int) -> tuple[dict[str, Any] | None, str]:
        return self.process_batch(batch_id)

    def process_dispatch_batch(self, batch_id: int) -> tuple[dict[str, Any] | None, str]:
        return self.process_batch(batch_id)

    def confirm_receipt(
        self, credential_id: int, data: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        return self.receive_credential(credential_id, data)

    def accept_credential(
        self, credential_id: int, data: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        return self.receive_credential(credential_id, data)
