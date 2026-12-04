"""共同授权凭据与同月独家经营资格的端到端领域测试。

逐条覆盖任务陈述中的业务规则：
- 一项产权多位共有权利人，凭据必须让所有仍有资格者针对同一用途确认；
- 不同用途同意不能合并；
- 回执失联重进只能看到本人决定与有效版本，重试幂等、不代签；
- 经核实撤回的同意不能给新申请重用；
- 两份完整授权的独家申请同时待办时可查明本月资格方，另一方等候或重新约期；
- 签订前锁定并消费有效凭据，同月同范围独家资格只给签成一家，
  签成方进入销售准备，另一方仍可回查本人原同意与待签去向；
- 凭据记录持久化，重新打开数据库仍可回查。
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def client(reset_store):
    from fastapi.testclient import TestClient
    from app.main import app as fastapi_app
    return TestClient(fastapi_app)


SCOPE = {
    "合作用途": "苏绣联名丝巾独家销售",
    "授权地区": "江苏省苏州市",
    "授权月份": "2026-09",
}
HOLDERS = ["沈墨", "苏青"]
TEAM_A = "锦绣江南文创团队"
TEAM_B = "吴中织造合作团队"


def create_rights(client, holders=HOLDERS):
    """登记一项两位共有权利人的产权，返回产权 id。"""
    resp = client.post("/api/rights", json={
        "values": {
            "权利类型": "刺绣外观设计专利",
            "登记号": "PAT-SUXIU-2026",
            "登记编号": "RIGH-JAC-0001",
            "权利人": "、".join(holders),
            "保护期限": "10年",
            "负责人": "沈墨",
        }
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True, data["message"]
    rights = data["entry"]
    assert rights["共有权利人"] == holders
    return rights["id"]


def create_exclusive_application(client, team, rights_id, accepted_at=None, scope=None):
    scope = scope or SCOPE
    values = {
        "合作方": team,
        "合作内容": f"{scope['合作用途']}协议（{team}）",
        "签署日期": "2026-09-10",
        "协议期限": "2026-09-01至2026-09-30",
        "登记编号": f"COOP-{team[:2]}-001",
        "产权id": rights_id,
        "是否独家": "是",
        **scope,
    }
    if accepted_at:
        values["受理时间"] = accepted_at
    resp = client.post("/api/cooperation", json={"values": values})
    data = resp.json()
    assert data["ok"] is True, data["message"]
    app = data["entry"]
    assert app["授权月份"] == "2026-09"  # 月份归一化
    if accepted_at:
        assert app["受理时间"] == accepted_at
    return app["id"]


def accept(client, coop_id, actor="经办人周衡"):
    resp = client.post(f"/api/cooperation/{coop_id}/accept", json={"经办人": actor})
    data = resp.json()
    assert data["ok"] is True, data["message"]
    return data["entry"]


def create_credential_for_app(client, coop_id):
    resp = client.post(f"/api/cooperation/{coop_id}/authorization-credentials", json={})
    data = resp.json()
    assert data["ok"] is True, data["message"]
    return data["entry"]


def confirm_all(client, cred_id, holders=HOLDERS):
    receipts = {}
    for holder in holders:
        resp = client.post(
            f"/api/authorization-credentials/{cred_id}/confirm",
            json={"权利人": holder},
        )
        data = resp.json()
        assert data["ok"] is True, data["message"]
        receipts[holder] = data["entry"]["确认位"] and next(
            s["回执号"] for s in data["entry"]["确认位"] if s["权利人"] == holder
        )
    return receipts


def verify_credential_complete(client, cred_id):
    resp = client.get(f"/api/authorization-credentials/{cred_id}")
    cred = resp.json()
    assert cred["状态"] == "有效"
    assert cred["完整授权"] is True
    return cred


# ---------------------------------------------------------------------------
# 1. 产权登记支持多位共有权利人并持久化结构化清单
# ---------------------------------------------------------------------------

def test_rights_registration_persists_multiple_co_owners(client):
    rid = create_rights(client)
    resp = client.get(f"/api/rights/{rid}")
    rights = resp.json()
    assert rights["权利人"] == "沈墨、苏青"
    assert rights["共有权利人"] == ["沈墨", "苏青"]
    assert [h["权利人"] for h in rights["权利人清单"]] == HOLDERS

    # 列表接口仍能按权利人文本检索到（通用筛选按 LIST_FIELDS 子串匹配）
    resp = client.get("/api/rights", params={"权利人": "沈墨"})
    assert resp.json()["total"] == 1
    resp = client.get("/api/rights", params={"共有权利人": "苏青"})
    assert resp.json()["total"] == 1


# ---------------------------------------------------------------------------
# 2. 一张凭据必须让所有共有权利人针对同一用途确认；用途不同不能合并
# ---------------------------------------------------------------------------

def test_credential_waits_for_all_holders_and_purpose_is_bound(client):
    rid = create_rights(client)
    resp = client.post("/api/authorization-credentials", json={
        "产权id": rid,
        "合作用途": "苏绣联名丝巾独家销售",
        "授权地区": "江苏省苏州市",
        "授权月份": "2026-09",
    })
    assert resp.json()["ok"] is True
    cred = resp.json()["entry"]
    cid = cred["id"]
    assert [s["权利人"] for s in cred["确认位"]] == HOLDERS
    assert cred["状态"] == "待确认"
    assert cred["完整授权"] is False

    # 只有一位确认时凭据仍不完整
    r = client.post(f"/api/authorization-credentials/{cid}/confirm",
                    json={"权利人": "沈墨"}).json()
    assert r["ok"] is True
    cred = client.get(f"/api/authorization-credentials/{cid}").json()
    assert cred["完整授权"] is False
    assert cred["状态"] == "待确认"
    assert any(s["权利人"] == "苏青" and s["状态"] == "待确认" for s in cred["确认位"])

    # 另一用途必须另开凭据，同意不合并、不搬运
    r2 = client.post("/api/authorization-credentials", json={
        "产权id": rid,
        "合作用途": "苏绣纹样数字藏品授权",
        "授权地区": "浙江省杭州市",
        "授权月份": "2026-10",
    }).json()
    assert r2["ok"] is True
    cred2 = r2["entry"]
    assert cred2["id"] != cid
    assert all(s["状态"] == "待确认" for s in cred2["确认位"])
    assert len(cred2["同意记录"]) == 0


# ---------------------------------------------------------------------------
# 3. 回执失联重进：只看本人决定与有效版本；重试幂等且不代签
# ---------------------------------------------------------------------------

def test_lost_receipt_reentry_shows_only_my_decision_and_retry_is_idempotent(client):
    rid = create_rights(client)
    cred = client.post("/api/authorization-credentials", json={
        "产权id": rid, **SCOPE,
    }).json()["entry"]
    cid = cred["id"]

    # 沈墨完成确认，回执在返回途中失联
    first = client.post(f"/api/authorization-credentials/{cid}/confirm",
                       json={"权利人": "沈墨"}).json()
    assert first["ok"] is True
    receipt = next(
        s["回执号"] for s in first["entry"]["确认位"] if s["权利人"] == "沈墨"
    )

    # 重新进入：按本人身份回查，只能看到自己的决定与有效版本
    mine = client.get("/api/my-authorizations?权利人=沈墨").json()
    assert mine["total"] == 1
    item = mine["decisions"][0]
    assert item["本人决定"]["状态"] == "已同意"
    assert item["本人决定"]["回执号"] == receipt
    assert item["有效版本"] == 1
    # 本人视图不得泄漏另一位权利人的任何决定
    assert "苏青" not in str(mine)
    assert item["本人同意记录"][0]["决定"] == "同意"

    # 沈墨重试：幂等返回原回执，不新增同意记录
    retry = client.post(f"/api/authorization-credentials/{cid}/confirm",
                        json={"权利人": "沈墨"}).json()
    assert retry["ok"] is True
    assert "幂等" in retry["message"]
    again = client.get(f"/api/authorization-credentials/{cid}").json()
    shen = next(s for s in again["确认位"] if s["权利人"] == "沈墨")
    su = next(s for s in again["确认位"] if s["权利人"] == "苏青")
    assert shen["回执号"] == receipt
    assert su["状态"] == "待确认"  # 重试没有替苏青代签
    assert len([e for e in again["同意记录"] if e["权利人"] == "沈墨"]) == 1

    # 非共有权利人不能借确认通道代签
    proxy = client.post(f"/api/authorization-credentials/{cid}/confirm",
                       json={"权利人": "外人钱七"}).json()
    assert proxy["ok"] is False
    assert "不能代为确认" in proxy["message"]
    final = client.get(f"/api/authorization-credentials/{cid}").json()
    assert all(e["权利人"] in HOLDERS for e in final["同意记录"])

    # 别名路由同样可查本人记录
    alias = client.get("/api/holders/沈墨/consents").json()
    assert alias["total"] == 1


# ---------------------------------------------------------------------------
# 4. 经核实撤回的同意不能给新申请重用；驳回撤回则恢复
# ---------------------------------------------------------------------------

def test_verified_withdrawn_consent_cannot_be_reused_for_new_application(client):
    rid = create_rights(client)

    # 旧申请 A 与凭据 C1：两位权利人都同意
    app_a = create_exclusive_application(client, TEAM_A, rid,
                                         accepted_at="2026-09-01T09:00:00")
    accept(client, app_a)
    c1 = create_credential_for_app(client, app_a)["id"]
    confirm_all(client, c1)
    verify_credential_complete(client, c1)

    # 沈墨撤回，经办人核实确认
    wd = client.post(f"/api/authorization-credentials/{c1}/withdraw",
                     json={"权利人": "沈墨", "原因": "合作条件变更"}).json()
    assert wd["ok"] is True
    cred = client.get(f"/api/authorization-credentials/{c1}").json()
    withdraw_event = next(e for e in cred["同意记录"] if e["决定"] == "撤回")
    assert withdraw_event["记录状态"] == "撤回待核实"
    assert cred["完整授权"] is False

    verified = client.post(
        f"/api/consents/{withdraw_event['同意记录id']}/verify-withdrawal",
        json={"结论": "确认撤回", "核实人": "经办人周衡"},
    ).json()
    assert verified["ok"] is True, verified["message"]
    cred = client.get(f"/api/authorization-credentials/{c1}").json()
    assert cred["状态"] == "已失效"
    assert cred["完整授权"] is False
    assert any(e["记录状态"] == "撤回已核实" for e in cred["同意记录"])

    # 试图把含核实撤回同意的旧凭据用于签订旧申请 -> 拒绝且点明不可重用
    sign_old = client.post(f"/api/cooperation/{app_a}/sign", json={}).json()
    assert sign_old["ok"] is False
    assert "撤回已核实" in sign_old["message"]
    assert "不能给新申请重用" in sign_old["message"]

    # 新申请 A2 就同一范围重新发起凭据：必须两位重新确认，旧记录不携带
    app_a2 = create_exclusive_application(client, "锦绣江南新团队", rid,
                                          accepted_at="2026-09-02T09:00:00")
    accept(client, app_a2)
    c2 = create_credential_for_app(client, app_a2)["id"]
    c2_detail = client.get(f"/api/authorization-credentials/{c2}").json()
    assert c2_detail["同意记录"] == []
    assert all(s["状态"] == "待确认" for s in c2_detail["确认位"])
    confirm_all(client, c2)
    verify_credential_complete(client, c2)

    # 新凭据签订成功（沈墨作出的是全新同意，而非复用被撤回记录）
    signed = client.post(f"/api/cooperation/{app_a2}/sign", json={}).json()
    assert signed["ok"] is True, signed["message"]
    assert "锁定并消费" in signed["message"]
    cred2 = client.get(f"/api/authorization-credentials/{c2}").json()
    assert cred2["状态"] == "已消费"
    assert cred2["消费申请id"] == app_a2
    assert all(e["记录状态"] == "有效" for e in cred2["同意记录"]
               if e["决定"] == "同意")


def test_rejected_withdrawal_restores_valid_credential(client):
    rid = create_rights(client)
    cred = client.post("/api/authorization-credentials", json={
        "产权id": rid, **SCOPE,
    }).json()["entry"]
    cid = cred["id"]
    confirm_all(client, cid)
    assert client.get(f"/api/authorization-credentials/{cid}").json()["状态"] == "有效"

    client.post(f"/api/authorization-credentials/{cid}/withdraw",
                json={"权利人": "苏青"})
    cred = client.get(f"/api/authorization-credentials/{cid}").json()
    wid = next(e["同意记录id"] for e in cred["同意记录"] if e["决定"] == "撤回")
    rejected = client.post(f"/api/consents/{wid}/verify-withdrawal", json={
        "结论": "驳回", "核实人": "经办人周衡", "备注": "撤回系误操作",
    }).json()
    assert rejected["ok"] is True
    cred = client.get(f"/api/authorization-credentials/{cid}").json()
    assert cred["状态"] == "有效"
    assert cred["完整授权"] is True
    su = next(s for s in cred["确认位"] if s["权利人"] == "苏青")
    assert su["状态"] == "已同意"


# ---------------------------------------------------------------------------
# 5. 核心场景：两份完整授权的独家申请同时待办，查明资格方；
#    签成一家进销售准备，另一家可回查原同意与待签去向
# ---------------------------------------------------------------------------

def test_two_complete_applications_only_one_wins_month_and_loser_can_trace(client):
    rid = create_rights(client)

    # 团队 A：旧协议申请，受理在先，两位权利人均已同意
    app_a = create_exclusive_application(client, TEAM_A, rid,
                                         accepted_at="2026-09-01T09:00:00")
    accept(client, app_a)
    c_a = create_credential_for_app(client, app_a)["id"]
    confirm_all(client, c_a)
    verify_credential_complete(client, c_a)

    # 另一家团队 B：相同地区和月份的约定，同时受理（略晚），同样取得完整授权
    app_b = create_exclusive_application(client, TEAM_B, rid,
                                         accepted_at="2026-09-01T09:30:00")
    accept(client, app_b)
    c_b = create_credential_for_app(client, app_b)["id"]
    confirm_all(client, c_b)
    verify_credential_complete(client, c_b)

    # 经办人查明范围竞争：两份完整授权同时待办，受理在先的 A 为本月资格方
    elig = client.get(
        "/api/exclusive-eligibility",
        params={"合作用途": SCOPE["合作用途"], "授权地区": SCOPE["授权地区"],
                "授权月份": SCOPE["授权月份"]},
    ).json()
    assert elig["存在竞争"] is True
    assert elig["完整授权待办数"] == 2
    assert elig["本月资格方申请id"] == app_a
    assert elig["资格查明依据"] == "受理在先"
    ranked = [c for c in elig["候选申请"] if c["完整授权"]]
    ranked.sort(key=lambda c: c["排序"])
    assert ranked[0]["申请id"] == app_a
    assert ranked[0]["合作方"] == TEAM_A
    assert ranked[1]["申请id"] == app_b

    # 冲突清单接口也能查到该范围
    conflicts = client.get("/api/exclusive-scopes/conflicts").json()
    assert conflicts["total"] == 1
    assert conflicts["items"][0]["范围键"] == elig["范围键"]

    # 经办人核定 A 为本月资格方（核定不等于授权，签订才生效）
    adj = client.post(f"/api/cooperation/{app_a}/adjudicate", json={
        "决定": "核定获胜", "经办人": "经办人周衡",
    }).json()
    assert adj["ok"] is True
    assert adj["entry"]["经办核定结果"] == "核定为本月资格方"

    # A 签订：锁定并消费 C_A，取得本月独家资格，进入销售准备
    signed_a = client.post(f"/api/cooperation/{app_a}/sign",
                           json={"经办人": "经办人周衡"}).json()
    assert signed_a["ok"] is True, signed_a["message"]
    assert "锁定并消费" in signed_a["message"]
    app_a_view = client.get(f"/api/cooperation/{app_a}").json()
    assert app_a_view["status"] == "已确认"
    assert app_a_view["独家资格状态"] == "已获本月独家资格"
    assert app_a_view["销售准备id"] is not None

    # 凭据 C_A 已消费且绑定 A
    c_a_detail = client.get(f"/api/authorization-credentials/{c_a}").json()
    assert c_a_detail["状态"] == "已消费"
    assert c_a_detail["消费申请id"] == app_a
    assert c_a_detail["锁定时间"] and c_a_detail["消费时间"]

    # 销售准备台账只有获胜方 A 一条
    sales = client.get("/api/sales-preparations").json()
    assert sales["total"] == 1
    prep = sales["items"][0]
    assert prep["合作方"] == TEAM_A
    assert prep["状态"] == "销售准备中"
    assert prep["授权月份"] == "2026-09"

    # B 再签必然被独家唯一性拒绝
    signed_b = client.post(f"/api/cooperation/{app_b}/sign", json={}).json()
    assert signed_b["ok"] is False
    assert TEAM_A in signed_b["message"]
    assert "独家经营资格已由" in signed_b["message"]

    # B 的状态与待签去向已被系统改写为等候
    app_b_view = client.get(f"/api/cooperation/{app_b}").json()
    assert app_b_view["status"] == "待确认"  # 未签订
    assert app_b_view["独家资格状态"] == "继续等候"
    assert TEAM_A in app_b_view["待签去向"]

    # B 方权利人仍能回查本人已经取得的原同意（C_B 仍有效、未消费）
    mine = client.get("/api/my-authorizations?权利人=苏青").json()
    credential_ids = {d["凭据id"] for d in mine["decisions"]}
    assert {c_a, c_b} <= credential_ids
    b_item = next(d for d in mine["decisions"] if d["凭据id"] == c_b)
    assert b_item["本人决定"]["状态"] == "已同意"
    assert b_item["凭据状态"] == "有效"
    assert b_item["本人决定"]["回执号"]

    # B 的申请-凭据组合视图给出待签去向
    view_b = client.get(f"/api/cooperation/{app_b}/authorization").json()
    assert view_b["application"]["id"] == app_b
    assert view_b["credential"]["id"] == c_b
    assert view_b["credential"]["状态"] == "有效"

    # 通用动作入口同样支持独家签订闸门（对已获胜场景的 B 走 actions）
    generic_b = client.post(f"/api/cooperation/{app_b}/actions",
                            json={"action": "签订协议"}).json()
    assert generic_b["ok"] is False
    assert "独家经营资格已由" in generic_b["message"]


# ---------------------------------------------------------------------------
# 6. 经办人对落败方选择「重新约期」：换月后旧凭据不覆盖新月份
# ---------------------------------------------------------------------------

def test_loser_can_reschedule_to_new_month_and_must_reauthorize(client):
    rid = create_rights(client)
    app_a = create_exclusive_application(client, TEAM_A, rid,
                                         accepted_at="2026-09-01T09:00:00")
    accept(client, app_a)
    c_a = create_credential_for_app(client, app_a)["id"]
    confirm_all(client, c_a)

    app_b = create_exclusive_application(client, TEAM_B, rid,
                                         accepted_at="2026-09-01T09:30:00")
    accept(client, app_b)
    c_b = create_credential_for_app(client, app_b)["id"]
    confirm_all(client, c_b)

    # 经办人先把 B 标记继续等候，再决定重新约期到 10 月
    wait = client.post(f"/api/cooperation/{app_b}/adjudicate",
                       json={"决定": "继续等候"}).json()
    assert wait["ok"] is True
    assert wait["entry"]["独家资格状态"] == "继续等候"

    rs = client.post(f"/api/cooperation/{app_b}/reschedule",
                     json={"目标月份": "2026年10月"}).json()
    assert rs["ok"] is True, rs["message"]
    b = client.get(f"/api/cooperation/{app_b}").json()
    assert b["授权月份"] == "2026-10"
    assert b["独家资格状态"] == "需重新约期"
    assert b["授权凭据id"] is None
    assert str(c_b) in b["待签去向"] or "原共同授权凭据" in b["待签去向"]

    # 旧 9 月凭据仍持久保留且未被消费
    old = client.get(f"/api/authorization-credentials/{c_b}").json()
    assert old["授权月份"] == "2026-09"
    assert old["状态"] == "有效"

    # 针对 10 月新范围建立新凭据，全体重新确认后 B 可在 10 月签约
    new_cred = client.post(
        f"/api/cooperation/{app_b}/authorization-credentials", json={}
    ).json()
    assert new_cred["ok"] is True, new_cred["message"]
    c_b2 = new_cred["entry"]["id"]
    assert c_b2 != c_b
    assert new_cred["entry"]["授权月份"] == "2026-10"
    confirm_all(client, c_b2)
    signed = client.post(f"/api/cooperation/{app_b}/sign").json()
    assert signed["ok"] is True, signed["message"]
    assert signed["entry"]["独家资格状态"] == "已获本月独家资格"


# ---------------------------------------------------------------------------
# 7. 用途不一致的凭据不能用于签订（同意不能合并）
# ---------------------------------------------------------------------------

def test_signing_rejects_credential_with_different_purpose(client):
    rid = create_rights(client)
    # 为用途 P1 建立完整凭据
    c1 = client.post("/api/authorization-credentials", json={
        "产权id": rid,
        "合作用途": "用途甲-线下展演",
        "授权地区": "江苏省苏州市",
        "授权月份": "2026-09",
    }).json()["entry"]["id"]
    confirm_all(client, c1)

    # 用途 P2 的申请直接挂上 C1（模拟错误合并）
    resp = client.post("/api/cooperation", json={"values": {
        "合作方": "错配团队",
        "合作内容": "用途乙-数字传播",
        "签署日期": "2026-09-10",
        "是否独家": "是",
        "合作用途": "用途乙-数字传播",
        "授权地区": "江苏省苏州市",
        "授权月份": "2026-09",
        "产权id": rid,
        "授权凭据id": c1,
    }})
    app_id = resp.json()["entry"]["id"]
    blocked = client.post(f"/api/cooperation/{app_id}/sign", json={}).json()
    assert blocked["ok"] is False
    assert "不一致" in blocked["message"] or "不能合并" in blocked["message"]


# ---------------------------------------------------------------------------
# 8. 未取得完整授权不能签订；锁定后签约消费
# ---------------------------------------------------------------------------

def test_signing_requires_complete_credential_and_lock_flow(client):
    rid = create_rights(client)
    app_id = create_exclusive_application(client, TEAM_A, rid)
    accept(client, app_id)
    cid = create_credential_for_app(client, app_id)["id"]

    # 无人确认 -> 签订被拒
    blocked = client.post(f"/api/cooperation/{app_id}/sign").json()
    assert blocked["ok"] is False
    assert "尚未完整有效" in blocked["message"] or "不能签订" in blocked["message"]

    # 只确认一位 -> 仍被拒
    client.post(f"/api/authorization-credentials/{cid}/confirm",
                json={"权利人": "沈墨"})
    blocked2 = client.post(f"/api/cooperation/{app_id}/sign").json()
    assert blocked2["ok"] is False
    assert "苏青" in blocked2["message"]

    # 第二位确认后，先显式锁定，再签订
    client.post(f"/api/authorization-credentials/{cid}/confirm",
                json={"权利人": "苏青"})
    locked = client.post(f"/api/authorization-credentials/{cid}/lock",
                         json={"申请id": app_id}).json()
    assert locked["ok"] is True
    assert locked["entry"]["状态"] == "已锁定"
    signed = client.post(f"/api/cooperation/{app_id}/sign").json()
    assert signed["ok"] is True, signed["message"]
    assert client.get(f"/api/authorization-credentials/{cid}").json()["状态"] == "已消费"


# ---------------------------------------------------------------------------
# 9. 持久回查：重新打开同一数据库，凭据与同意记录仍在
# ---------------------------------------------------------------------------

def test_credentials_survive_reopen_of_sqlite_database(client, monkeypatch):
    from app.store import Store, store

    rid = create_rights(client)
    cred = client.post("/api/authorization-credentials", json={
        "产权id": rid, **SCOPE,
    }).json()["entry"]
    cid = cred["id"]
    client.post(f"/api/authorization-credentials/{cid}/confirm",
                json={"权利人": "沈墨"})

    db_path = Path(store.path)
    # 模拟进程重启：用同一数据库文件构造全新 Store（不经过单例）
    monkeypatch.setenv("WORKBENCH_DB", str(db_path))
    reopened = Store()
    rows = reopened.rows("authorization")
    assert len(rows) == 1
    persisted = rows[0]
    assert persisted["凭据编号"] == cred["凭据编号"]
    assert persisted["确认位"][0]["状态"] == "已同意"
    assert persisted["同意记录"][0]["权利人"] == "沈墨"

    # 通过单例重新初始化后，API 仍可回查
    store.path = db_path
    store.__init__()
    mine = client.get("/api/my-authorizations?权利人=沈墨").json()
    assert mine["total"] == 1
    assert mine["decisions"][0]["本人决定"]["状态"] == "已同意"


# ---------------------------------------------------------------------------
# 10. 服务层直接调用（便于领域测试与未来其他入口复用）
# ---------------------------------------------------------------------------

def test_generic_style_credential_action_alias_and_consent_ledger(client):
    rid = create_rights(client)
    cred = client.post("/api/authorization-credentials", json={
        "产权id": rid, **SCOPE,
    }).json()["entry"]
    cid = cred["id"]

    # 通用动作风格别名：POST /api/authorization/{id}/actions
    resp = client.post(f"/api/authorization/{cid}/actions", json={
        "action": "权利人确认", "权利人": "沈墨",
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True, data["message"]

    # 同意台账子资源可持久回查
    ledger = client.get(f"/api/authorization-credentials/{cid}/consents").json()
    assert ledger["total"] == 1
    assert ledger["items"][0]["权利人"] == "沈墨"
    assert ledger["有效版本"] == 1

    # 未知动作返回 ok=False 而非 500
    bad = client.post(f"/api/authorization/{cid}/actions", json={"action": "不存在的动作"})
    assert bad.json()["ok"] is False


def test_service_layer_scenario_and_aliases():
    from app.services.rights import RightsService
    from app.services.authorization import AuthorizationService

    # 独立临时库，避免依赖 client fixture 的库状态
    tmp = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False)
    tmp.close()
    try:
        os.environ["WORKBENCH_DB"] = tmp.name
        from app.store import store
        store.path = Path(tmp.name)
        store.__init__()

        rsvc = RightsService()
        rights, missing = rsvc.create_entry({
            "权利类型": "商标权", "登记号": "TM-1", "权利人": "甲公司、乙公司"
        })
        assert missing == []
        assert rights["共有权利人"] == ["甲公司", "乙公司"]

        asvc = AuthorizationService()
        cred, msg = asvc.create_credential({
            "产权id": rights["id"], **SCOPE,
        })
        assert cred is not None and cred["状态"] == "待确认"
        cid = cred["id"]
        _, m1 = asvc.confirm(cid, "甲公司")
        assert "1/2" in m1 or "进度 1/2" in m1
        cred, _ = asvc.confirm(cid, "乙公司")
        assert cred["完整授权"] is True
        summary = asvc.scope_summary(**SCOPE)
        assert summary["申请数"] == 0  # 尚未创建合作申请，仅凭据不构成申请
        mine = asvc.my_decisions("甲公司")
        assert mine["total"] == 1
        assert "乙公司" not in str(mine)
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)
