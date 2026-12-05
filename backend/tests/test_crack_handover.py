"""裂缝桩号-方向联合检索与选段领办交接的验收场景测试。

覆盖任务书的完整链路：
- K20+990 东西行各一条，东行检索不串反向记录；
- K20+990~K21+030 跨 K21+000 分界裂缝在两侧路段均可定位且身份唯一；
- 分界更正后两份合格领办进入同一调度批次；
- 并发领取/办理只产生一个有效主办与一份凭据，胜者由桩号几何规则决定；
- 另一路段按跨分界重叠依据任协办；
- 受理人按选段凭据接收，接收快照可还原当时桩号范围；
- 拆段重开仍只有一个裂缝身份，档案保存主办范围、协办与原检索坐标；
- 归段结果同步到路段划分，交接清单可按路段/方向过滤。
"""
from __future__ import annotations

import threading

import pytest

from app.services import SERVICES
from app.services.station import format_station, parse_station


@pytest.fixture(scope="module")
def svc():
    return SERVICES["crack"]


@pytest.fixture(scope="module")
def seg_svc():
    return SERVICES["segment"]


@pytest.fixture(scope="module")
def world(svc, seg_svc):
    """搭建任务书规定的最小场景（模块内共享，断言各自独立）。"""
    seg_a, msg = seg_svc.create_entry(
        {
            "路段编号": "T-SEG-A",
            "起点桩号": "K20+000",
            "终点桩号": "K21+000",
            "车道数量": 4,
            "负责人": "周段长",
        }
    )
    assert seg_a is not None, msg
    seg_b, msg = seg_svc.create_entry(
        {
            "路段编号": "T-SEG-B",
            "起点桩号": "K21+000",
            "终点桩号": "K22+000",
            "车道数量": 4,
            "负责人": "吴段长",
        }
    )
    assert seg_b is not None, msg
    # K21+000 分界更正（先临时偏移再更正回 K21+000，留痕）。
    seg_a, msg = seg_svc.adjust_boundary(
        seg_a["id"],
        {"起点桩号": "K20+000", "终点桩号": "K21+005", "reason": "临时核对"},
    )
    assert seg_a is not None, msg
    seg_a, msg = seg_svc.adjust_boundary(
        seg_a["id"],
        {"起点桩号": "K20+000", "终点桩号": "K21+000", "reason": "K21+000 分界更正"},
    )
    assert seg_a is not None and seg_a["end_m"] == parse_station("K21+000"), msg

    east, errs = svc.register_crack(
        {
            "裂缝编号": "T-CRACK-990-E",
            "裂缝类型": "横向裂缝",
            "裂缝长度": "6",
            "行车方向": "东行",
            "起点桩号": "K20+990",
            "终点桩号": "K20+990",
        }
    )
    assert east is not None, errs
    west, errs = svc.register_crack(
        {
            "裂缝编号": "T-CRACK-990-W",
            "裂缝类型": "横向裂缝",
            "裂缝长度": "5",
            "行车方向": "西行",
            "起点桩号": "K20+990",
            "终点桩号": "K20+990",
        }
    )
    assert west is not None, errs
    cross, errs = svc.register_crack(
        {
            "裂缝编号": "T-CRACK-CROSS",
            "裂缝类型": "纵向裂缝",
            "裂缝长度": "40",
            "行车方向": "东行",
            "起点桩号": "K20+990",
            "终点桩号": "K21+030",
        }
    )
    assert cross is not None, errs
    return {
        "seg_a": seg_a,
        "seg_b": seg_b,
        "east": east,
        "west": west,
        "cross": cross,
    }


class TestStationHelpers:
    def test_parse_and_format(self):
        assert parse_station("K20+990") == 20990
        assert parse_station("k21+000") == 21000
        assert parse_station("K21+030") == 21030
        assert format_station(20990) == "K20+990"
        assert format_station(21000) == "K21+000"

    def test_direction_aliases(self):
        from app.services.station import normalize_direction

        assert normalize_direction("东") == "东行"
        assert normalize_direction("EAST") == "东行"
        assert normalize_direction("westbound") == "西行"
        assert normalize_direction(None) is None


class TestJointSearch:
    def test_east_search_excludes_same_station_west(self, svc, world):
        result = svc.search_cracks(direction="东行", station="K20+990")
        nos = {item["裂缝编号"] for item in result["items"]}
        assert "T-CRACK-990-E" in nos
        assert "T-CRACK-990-W" not in nos  # 同桩号反向记录不得混入

    def test_west_search_only_west_point(self, svc, world):
        result = svc.search_cracks(direction="西行", station="K20+990")
        assert [item["裂缝编号"] for item in result["items"]] == ["T-CRACK-990-W"]

    def test_cross_crack_locatable_from_both_segments(self, svc, world):
        a = svc.search_cracks(segment_id=world["seg_a"]["id"], direction="东行")
        b = svc.search_cracks(segment_id=world["seg_b"]["id"], direction="东行")
        cross_id = world["cross"]["id"]
        hit_a = next(item for item in a["items"] if item["id"] == cross_id)
        hit_b = next(item for item in b["items"] if item["id"] == cross_id)
        # 两侧都按同一裂缝身份（同一 id / 编号）定位。
        assert hit_a["裂缝编号"] == "T-CRACK-CROSS"
        assert hit_b["裂缝编号"] == "T-CRACK-CROSS"
        assert hit_a["query_match"]["label"] == "K20+990～K21+000"
        assert hit_b["query_match"]["label"] == "K21+000～K21+030"
        # A 段东行结果里不能出现同桩号西行点缝。
        assert all(item["id"] != world["west"]["id"] for item in a["items"])

    def test_search_requires_existing_segment(self, svc):
        with pytest.raises(Exception):
            svc.search_cracks(segment_id=999999)

    def test_register_rejects_duplicate_identity_and_bad_station(self, svc, world):
        entry, errors = svc.register_crack(
            {
                "裂缝编号": "T-CRACK-CROSS",
                "裂缝类型": "x",
                "裂缝长度": "1",
                "行车方向": "东行",
                "起点桩号": "K20+990",
            }
        )
        assert entry is None and any("已存在" in e and "身份" in e for e in errors)
        entry, errors = svc.register_crack(
            {
                "裂缝编号": "T-BAD",
                "裂缝类型": "x",
                "裂缝长度": "1",
                "行车方向": "东行",
                "起点桩号": "K20-990",
            }
        )
        assert entry is None and errors


class TestClaimBatchCredentialReceipt:
    def test_concurrent_claims_two_segments_one_crack(self, svc, world):
        cross_id = world["cross"]["id"]
        out: dict[str, tuple] = {}
        barrier = threading.Barrier(2)

        def claim(seg_key: str, claimant: str, station: str) -> None:
            barrier.wait()
            obj, msg = svc.create_claim(
                cross_id,
                {
                    "segment_id": world[seg_key]["id"],
                    "direction": "东行",
                    "claimant": claimant,
                    "station": station,
                },
            )
            out[seg_key] = (obj, msg)

        threads = [
            threading.Thread(target=claim, args=("seg_a", "周段长班组", "K20+990")),
            threading.Thread(target=claim, args=("seg_b", "吴段长班组", "K21+030")),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        claim_a, msg_a = out["seg_a"]
        claim_b, msg_b = out["seg_b"]
        assert claim_a is not None, msg_a
        assert claim_b is not None, msg_b
        cross_claims = [c for c in svc.list_claims() if c["crack_id"] == cross_id]
        assert len(cross_claims) == 2
        assert {c["segment_id"] for c in cross_claims} == {
            world["seg_a"]["id"],
            world["seg_b"]["id"],
        }
        assert all(c["qualified"] for c in cross_claims)

    def test_duplicate_concurrent_claim_same_segment_merges(self, svc, world):
        cross_id = world["cross"]["id"]
        before = len([c for c in svc.list_claims() if c["crack_id"] == cross_id])
        results: list[int | None] = []
        barrier = threading.Barrier(2)

        def dup() -> None:
            barrier.wait()
            obj, _ = svc.create_claim(
                cross_id, {"segment_id": world["seg_a"]["id"], "claimant": "重复班组"}
            )
            results.append(obj["id"] if obj else None)

        threads = [threading.Thread(target=dup) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        after = [c for c in svc.list_claims() if c["crack_id"] == cross_id]
        assert len(after) == before  # 同路段并发领取归并，不新增
        assert results[0] == results[1]

    def test_batch_process_deterministic_single_credential(self, svc, world):
        cross_id = world["cross"]["id"]
        claims = [c for c in svc.list_claims() if c["crack_id"] == cross_id]
        # 若上一个测试已建过批次（模块共享），直接找已有批次；否则提交。
        batches = [b for b in svc.list_batches() if b["crack_id"] == cross_id]
        if batches:
            batch = batches[-1]
        else:
            batch, msg = svc.create_batch([c["id"] for c in claims])
            assert batch is not None, msg

        # 并发办理两次：只能产生一份凭据。
        cred_ids: list[int] = []
        barrier = threading.Barrier(2)

        def process() -> None:
            barrier.wait()
            cred, _ = svc.process_batch(batch["id"])
            if cred:
                cred_ids.append(cred["id"])

        threads = [threading.Thread(target=process) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        credentials = [c for c in svc.list_credentials() if c["crack_id"] == cross_id]
        assert len(credentials) == 1
        assert set(cred_ids) == {credentials[0]["id"]}
        cred = credentials[0]

        # 起点锚点 K20+990 在 A 段 -> A 唯一主办；B 按跨分界重叠协办。
        assert cred["lead"]["segment_id"] == world["seg_a"]["id"]
        assert cred["lead"]["scope"]["label"] == "K20+990～K21+000"
        assert cred["lead"]["scope"]["length_m"] == 10
        assert len(cred["co_organizers"]) == 1
        co = cred["co_organizers"][0]
        assert co["segment_id"] == world["seg_b"]["id"]
        assert co["scope"]["label"] == "K21+000～K21+030"
        assert "重叠" in co["basis"]
        # 规则确定性说明与原检索坐标保存。
        assert cred["rule_code"] == "crack_anchor_start_segment"
        assert cred["original_search_coordinates"]["station"] == "K20+990"
        assert len(cred["all_search_coordinates"]) == 2
        assert len(cred["selections"]) == 2
        # 串行重复办理幂等。
        again, msg = svc.process_batch(batch["id"])
        assert again["id"] == cred["id"]
        assert "未重复签发" in msg

    def test_receive_creates_effective_snapshot_receipt(self, svc, world):
        cross_id = world["cross"]["id"]
        cred = [c for c in svc.list_credentials() if c["crack_id"] == cross_id][-1]
        receipt, msg = svc.receive_credential(cred["id"], {"receiver": "受理人-测试"})
        assert receipt is not None, msg
        assert receipt["status"] == "已生效"
        labels = {item["adopted_scope"]["label"] for item in receipt["items"]}
        assert labels == {"K20+990～K21+000", "K21+000～K21+030"}
        assert receipt["receiver"] == "受理人-测试"
        # 重复接收幂等。
        again, _ = svc.receive_credential(cred["id"], {"receiver": "受理人-测试"})
        assert again["id"] == receipt["id"]

    def test_reopen_after_split_keeps_one_identity_and_dossier(self, svc, seg_svc, world):
        cross_id = world["cross"]["id"]
        # 拆段：新增中段并把 A 缩到 K20+000~K20+500。
        mid, msg = seg_svc.create_entry(
            {
                "路段编号": "T-SEG-MID",
                "起点桩号": "K20+500",
                "终点桩号": "K21+000",
                "负责人": "中段组",
            }
        )
        assert mid is not None, msg
        updated, msg = seg_svc.adjust_boundary(
            world["seg_a"]["id"],
            {"起点桩号": "K20+000", "终点桩号": "K20+500", "reason": "拆段"},
        )
        assert updated is not None, msg
        svc.sync_attribution()

        reopened = svc.get_entry(cross_id)
        assert reopened["id"] == cross_id
        assert reopened["裂缝编号"] == "T-CRACK-CROSS"  # 仍是同一裂缝身份
        dossier = reopened["handover"]
        assert len(dossier["credentials"]) == 1
        assert len(dossier["receipts"]) == 1
        assert dossier["lead_scope"]["label"] == "K20+990～K21+000"
        assert dossier["co_organizers"][0]["segment_no"] == "T-SEG-B"
        assert dossier["original_search_coordinates"]["station"] == "K20+990"
        # 生效接收记录在改界后仍还原当时范围。
        receipt = dossier["receipt"]
        assert {i["adopted_scope"]["label"] for i in receipt["items"]} == {
            "K20+990～K21+000",
            "K21+000～K21+030",
        }

    def test_handover_list_and_segment_sync(self, svc, seg_svc, world):
        result = svc.handover_list(segment_id=world["seg_b"]["id"])
        row = next(r for r in result["items"] if r["crack_id"] == world["cross"]["id"])
        assert row["handover_status"] == "接收生效"
        assert {g["role"] for g in row["groups"]} == {"主办", "协办"}
        # 方向过滤不含西行点缝。
        east = svc.handover_list(direction="东行")
        assert all(r["裂缝编号"] != "T-CRACK-990-W" for r in east["items"])
        # 归段结果同步到路段记录。
        seg_a = seg_svc.get_entry(world["seg_a"]["id"])
        seg_b = seg_svc.get_entry(world["seg_b"]["id"])
        assert "T-CRACK-CROSS｜主办" in seg_a["归段结果"]
        assert "T-CRACK-CROSS｜协办" in seg_b["归段结果"]
        accepted, msg = seg_svc.receive_attribution(world["seg_a"]["id"], {"receiver": "路段接收人"})
        assert accepted is not None, msg
        assert accepted["归段接收状态"] == "已接收"

    def test_historical_occupation_blocks_new_batch(self, svc, world):
        cross_id = world["cross"]["id"]
        # 拆出的中段与跨缝在 K20+990~K21+000 仍重叠，可以新领办；
        # 但裂缝已有生效凭据，新批次必须被历史占用规则拦截。
        mid = next(s for s in SERVICES["segment"].list_entries(size=200)[0]
                   if s.get("路段编号") == "T-SEG-MID")
        claim, msg = svc.create_claim(
            cross_id, {"segment_id": mid["id"], "claimant": "中段补测组", "direction": "东行"}
        )
        assert claim is not None, msg
        batch, message = svc.create_batch([claim["id"]])
        assert batch is None and "历史占用" in message

    def test_demo_scenario_idempotent(self, svc):
        first = svc.load_demo_scenario()
        second = svc.load_demo_scenario()
        assert first["ok"] and second["ok"]
        assert len(second["segments"]) == 2 and len(second["cracks"]) == 3
        codes = {c["裂缝编号"] for c in second["cracks"]}
        assert {
            "CRACK-K20990-E",
            "CRACK-K20990-W",
            "CRACK-K20990-K21030",
        } <= codes
