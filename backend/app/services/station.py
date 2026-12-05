"""桩号与行车方向的领域解析。

桩号统一换算成米制整数坐标：``K20+990 -> 20990``，``K21+000 -> 21000``。
裂缝可以是点（起终点相同）或跨分界区间（起点 < 终点）。
方向只承认东行/西行两类业务取值，别名在登记与检索时归一化，
保证同桩号的反向记录不会串进正向筛选。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

DIRECTION_EAST = "东行"
DIRECTION_WEST = "西行"
DIRECTIONS = (DIRECTION_EAST, DIRECTION_WEST)

_DIRECTION_ALIASES: dict[str, str] = {
    "东行": DIRECTION_EAST,
    "向东": DIRECTION_EAST,
    "往东": DIRECTION_EAST,
    "东": DIRECTION_EAST,
    "east": DIRECTION_EAST,
    "e": DIRECTION_EAST,
    "eastbound": DIRECTION_EAST,
    "东向": DIRECTION_EAST,
    "西行": DIRECTION_WEST,
    "向西": DIRECTION_WEST,
    "往西": DIRECTION_WEST,
    "西": DIRECTION_WEST,
    "west": DIRECTION_WEST,
    "w": DIRECTION_WEST,
    "westbound": DIRECTION_WEST,
    "西向": DIRECTION_WEST,
}

_STATION_RE = re.compile(
    r"^\s*(?:[KkＫｋ]\s*)?(?P<km>\d+)\s*[+＋]\s*(?P<m>\d+(?:\.\d+)?)\s*$"
)
_PLAIN_RE = re.compile(r"^\s*(?P<value>\d+(?:\.\d+)?)\s*$")


class StationError(ValueError):
    """桩号文本无法解析为 Kxx+yyy 形式。"""


@dataclass(frozen=True)
class StationRange:
    """闭区间桩号范围，坐标单位为米。"""

    start_m: int
    end_m: int
    start_label: str
    end_label: str

    @property
    def length_m(self) -> int:
        return max(0, self.end_m - self.start_m)

    @property
    def label(self) -> str:
        return f"{self.start_label}～{self.end_label}"

    def contains(self, meter: int) -> bool:
        return self.start_m <= meter <= self.end_m

    def overlaps(self, other: "StationRange") -> bool:
        return self.start_m <= other.end_m and other.start_m <= self.end_m

    def overlap(self, other: "StationRange") -> "StationRange | None":
        lo = max(self.start_m, other.start_m)
        hi = min(self.end_m, other.end_m)
        if lo > hi:
            return None
        return StationRange(lo, hi, format_station(lo), format_station(hi))

    def to_dict(self) -> dict[str, object]:
        return {
            "start_m": self.start_m,
            "end_m": self.end_m,
            "start_label": self.start_label,
            "end_label": self.end_label,
            "length_m": self.length_m,
            "label": f"{self.start_label}～{self.end_label}",
        }


def parse_station(value: object) -> int:
    """把 ``K20+990`` 之类的桩号解析成米；纯数字按米处理。"""
    if value is None:
        raise StationError("桩号为空")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(round(float(value)))
    text = str(value).strip()
    if not text:
        raise StationError("桩号为空")
    match = _STATION_RE.match(text)
    if match:
        meters = int(match.group("km")) * 1000 + float(match.group("m"))
        return int(round(meters))
    plain = _PLAIN_RE.match(text)
    if plain:
        return int(round(float(plain.group("value"))))
    raise StationError(f"无法识别的桩号：{value!r}（示例：K20+990）")


def format_station(meters: int) -> str:
    """米制坐标格式化为 ``K20+990``。"""
    meters = int(round(meters))
    km, rest = divmod(meters, 1000)
    return f"K{km}+{rest:03d}"


def normalize_direction(value: object) -> str | None:
    """归一化行车方向；空值返回 None，无法识别时抛 StationError 之外的 ValueError。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    key = text.casefold() if text.isascii() else text
    if text in _DIRECTION_ALIASES:
        return _DIRECTION_ALIASES[text]
    if key in _DIRECTION_ALIASES:
        return _DIRECTION_ALIASES[key]
    # 容忍 “东行（K20→K21）” 之类带说明的写法。
    for alias, normalized in _DIRECTION_ALIASES.items():
        if len(alias) >= 1 and alias in text:
            return normalized
    raise ValueError(f"无法识别的行车方向：{value!r}（仅支持 东行/西行）")


def make_range(start: object, end: object | None = None) -> StationRange:
    """由两个桩号文本构造规范化闭区间；终点缺省与起点相同（点裂缝）。"""
    start_m = parse_station(start)
    end_m = parse_station(end) if end not in (None, "") else start_m
    if end_m < start_m:
        start_m, end_m = end_m, start_m
    return StationRange(start_m, end_m, format_station(start_m), format_station(end_m))


def crack_span(row: dict) -> StationRange | None:
    """从裂缝记录读取桩号跨度，优先使用登记时缓存的米制坐标。"""
    start_m = row.get("start_m")
    end_m = row.get("end_m")
    if isinstance(start_m, (int, float)) and isinstance(end_m, (int, float)):
        sm, em = int(start_m), int(end_m)
        if em < sm:
            sm, em = em, sm
        return StationRange(sm, em, format_station(sm), format_station(em))
    start_label = row.get("起点桩号")
    if not start_label:
        return None
    try:
        return make_range(start_label, row.get("终点桩号") or start_label)
    except StationError:
        return None


def segment_span(row: dict) -> StationRange | None:
    """从路段记录读取桩号范围。"""
    start_label = row.get("起点桩号")
    end_label = row.get("终点桩号")
    if not start_label or not end_label:
        return None
    try:
        return make_range(start_label, end_label)
    except StationError:
        return None


def normalize_station_fields(row: dict) -> bool:
    """把行内的 起点桩号/终点桩号 归一化并缓存米制坐标。

    成功归一化返回 True；桩号缺失或无法解析时原样保留并返回 False。
    裂缝与路段记录共用同一套桩号字段，保证两侧坐标口径一致。
    """
    start = row.get("起点桩号")
    if not start:
        return False
    try:
        span = make_range(start, row.get("终点桩号") or start)
    except StationError:
        return False
    row["起点桩号"] = span.start_label
    row["终点桩号"] = span.end_label
    row["start_m"] = span.start_m
    row["end_m"] = span.end_m
    return True
