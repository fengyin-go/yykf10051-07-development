"""路段划分领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

在通用骨架之外提供 K21+000 之类的分界更正、通用字段更新，以及接收
裂缝交接清单同步过来的归段结果。分界更正会保留历史快照，已生效的
接收记录自带桩号范围快照，不受后续改界影响。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.station import StationError, make_range, normalize_station_fields
from app.store import store


def _now() -> str:
    from datetime import datetime

    return datetime.now().replace(microsecond=0).isoformat()


class SegmentService(BaseModuleService):
    MODULE = "segment"
    ENTITY = "路段"
    OPERATION_TERM = "路段确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "路段编号",
        "起点桩号",
        "终点桩号",
        "车道数量",
        "负责人",
        "附注",
        "归段结果",
    ]
    REQUIRED_FIELDS = ["路段编号", "起点桩号", "终点桩号"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"路段确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def after_create(self, entry: dict[str, Any]) -> None:
        normalize_station_fields(entry)

    def update_entry(
        self, entry_id: int, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            for field in self.LIST_FIELDS:
                if field in values and str(values[field] or "").strip():
                    entry[field] = values[field]
            normalize_station_fields(entry)
            return entry, f"{self.ENTITY} {entry.get('路段编号', entry_id)} 已更新"

    def adjust_boundary(
        self, entry_id: int, data: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """更正路段分界桩号（如把分界更正到 K21+000），并留痕。"""
        start_raw = data.get("起点桩号") or data.get("start_station")
        end_raw = data.get("终点桩号") or data.get("end_station")
        if not str(start_raw or "").strip() or not str(end_raw or "").strip():
            return None, "分界更正需要同时提供起点桩号与终点桩号（示例 K20+000 / K21+000）"
        try:
            new_span = make_range(start_raw, end_raw)
        except StationError as exc:
            return None, f"桩号无法解析：{exc}"
        reason = str(data.get("reason") or data.get("更正原因") or "分界更正").strip()
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            old = {
                "起点桩号": entry.get("起点桩号"),
                "终点桩号": entry.get("终点桩号"),
                "start_m": entry.get("start_m"),
                "end_m": entry.get("end_m"),
            }
            history = entry.setdefault("boundary_history", [])
            history.append(
                {
                    "at": _now(),
                    "reason": reason,
                    "before": old,
                    "after": new_span.to_dict(),
                }
            )
            entry["起点桩号"] = new_span.start_label
            entry["终点桩号"] = new_span.end_label
            entry["start_m"] = new_span.start_m
            entry["end_m"] = new_span.end_m
            entry["boundary_corrected_at"] = _now()
            # 已同步的归段结果来自生效凭据/接收快照，改界不清除；
            # 路由层会在更正提交后调用裂缝侧 sync_attribution 按凭据快照刷新。
            entry["boundary_changed_at"] = _now()
        return entry, (
            f"路段 {entry.get('路段编号', entry_id)} 分界已更正为 "
            f"{new_span.start_label}～{new_span.end_label}（{reason}）；"
            "裂缝归段将按新分界重新检索，历史接收快照不受影响"
        )

    def receive_attribution(
        self, entry_id: int, data: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """路段划分侧接收病害交接清单同步的归段结果并确认。"""
        receiver = str(
            data.get("receiver") or data.get("受理人") or data.get("负责人") or "路段接收人"
        ).strip()
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if not entry.get("归段结果"):
                return None, f"路段 {entry.get('路段编号', entry_id)} 当前没有可接收的归段结果"
            entry["归段接收状态"] = "已接收"
            entry["归段接收人"] = receiver
            entry["归段接收时间"] = _now()
        return entry, (
            f"路段 {entry.get('路段编号', entry_id)} 已接收裂缝交接清单同步的归段结果"
            f"（受理人：{receiver}）"
        )

    # 命名别名：分界更正的常见动词写法。
    def correct_boundary(
        self, entry_id: int, data: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        return self.adjust_boundary(entry_id, data)
