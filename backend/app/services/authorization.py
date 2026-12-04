"""共同授权凭据领域服务。

补齐「产权登记只有单个权利人文本」的缺口，为合作交流的独家经营签约提供
可持久回查的共同授权凭据。全部规则集中在本文件，路由层不做业务判断。

核心不变量
----------
1. 一张共同授权凭据只对应一个范围（合作用途 + 授权地区 + 授权月份），
   必须由产权登记上「所有仍有资格的共有权利人」针对同一用途逐一确认；
   不同合作用途的同意不能合并，也不能跨凭据搬运。
2. 每位权利人的确认是持久化、只追加的同意记录。确认回执失联后按本人
   身份重新进入，只能看到本人作出的决定与凭据当前有效版本；重复确认
   幂等返回原回执，任何重试都不会替另一位权利人代签。
3. 经经办人核实撤回的同意永久标记为「撤回已核实」，不能被任何新申请
   或新凭据重用；凭据随之失效，必须重新发起共同授权。
4. 合作协议签订前必须锁定并消费一张完整有效的凭据；同一用途、地区、
   月份的本月独家经营资格只授予签成的一家，签成方自动进入销售准备，
   竞争方仍可回查本人原同意与待签去向。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

CREDENTIAL_MODULE = "authorization"
SALES_MODULE = "sales_preparation"
COOP_MODULE = "cooperation"
RIGHTS_MODULE = "rights"

# 凭据状态机：待确认 -> 有效 -> 已锁定 -> 已消费；异常分支为已失效。
CREDENTIAL_STATUSES = ["待确认", "有效", "已锁定", "已消费", "已失效"]
# 确认位状态。
SLOT_PENDING = "待确认"
SLOT_AGREED = "已同意"
SLOT_WITHDRAW_PENDING = "撤回待核实"
SLOT_WITHDRAWN = "已撤回"

# 同意记录（append-only 台账）状态。
CONSENT_VALID = "有效"
CONSENT_WITHDRAW_PENDING = "撤回待核实"
CONSENT_WITHDRAW_VERIFIED = "撤回已核实"
CONSENT_WITHDRAW_REJECTED = "撤回已驳回"

EXCLUSIVE_TRUE = {"是", "true", "True", "TRUE", "1", "yes", "Y"}

MONTH_RE = re.compile(r"(\d{4})\s*[-年/./]\s*(\d{1,2})")
HOLDER_SPLIT_RE = re.compile(r"[、,，;；/|]+")


def now_iso() -> str:
    """业务时间戳（秒级）。测试可 monkeypatch 本函数制造先后顺序。"""
    return datetime.now().replace(microsecond=0).isoformat()


def today() -> str:
    return datetime.now().date().isoformat()


def normalize_month(value: Any) -> str:
    """把 2026-9 / 2026年9月 / 2026-09-01 等写法归一为 ``YYYY-MM``。"""
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    match = MONTH_RE.search(text)
    if match:
        return f"{int(match.group(1)):04d}-{int(match.group(2)):02d}"
    if re.fullmatch(r"\d{4}", text):
        return f"{text}-01"
    return text


def normalize_scope(
    purpose: Any = "", region: Any = "", month: Any = ""
) -> dict[str, str]:
    """归一化独家授权范围三元组与范围键。"""
    purpose_text = str(purpose or "").strip()
    region_text = str(region or "").strip()
    month_text = normalize_month(month)
    return {
        "合作用途": purpose_text,
        "授权地区": region_text,
        "授权月份": month_text,
        "范围键": "|".join([purpose_text, region_text, month_text]),
    }


def parse_holder_names(value: Any, fallback: Any = None) -> list[str]:
    """把多种权利人写法解析为去重后的有序姓名清单。

    支持：列表（字符串或 ``{"权利人": "甲"}`` 字典）、顿号/逗号/分号
    分隔的文本、单个姓名。
    """
    raw: list[Any] = []
    if isinstance(value, (list, tuple)):
        raw.extend(value)
    elif value is not None and str(value).strip():
        raw.extend(HOLDER_SPLIT_RE.split(str(value)))
    if not raw and fallback is not None:
        if isinstance(fallback, (list, tuple)):
            raw.extend(fallback)
        elif str(fallback or "").strip():
            raw.extend(HOLDER_SPLIT_RE.split(str(fallback)))

    names: list[str] = []
    for item in raw:
        if isinstance(item, dict):
            name = item.get("权利人") or item.get("name") or item.get("姓名") or ""
            eligible = item.get("资格", item.get("eligible", True))
            if eligible is False or str(eligible).casefold() in {"false", "否", "失效"}:
                continue
        else:
            name = item
        name = str(name).strip()
        if name and name not in names:
            names.append(name)
    return names


def rights_holders(rights_row: dict[str, Any]) -> list[str]:
    """取一项产权登记上所有共有权利人（结构化清单优先，退回文本解析）。"""
    holders = parse_holder_names(rights_row.get("共有权利人"))
    if holders:
        return holders
    return parse_holder_names(rights_row.get("权利人"))


def is_exclusive_application(app: dict[str, Any]) -> bool:
    return str(app.get("是否独家") or "").strip() in EXCLUSIVE_TRUE or bool(
        app.get("合作用途") and app.get("授权地区") and app.get("授权月份")
    )


def application_scope(app: dict[str, Any]) -> dict[str, str]:
    return normalize_scope(
        app.get("合作用途"), app.get("授权地区"), app.get("授权月份")
    )


class AuthorizationService(BaseModuleService):
    """共同授权凭据与独家资格核定/签约工作流。"""

    MODULE = CREDENTIAL_MODULE
    ENTITY = "共同授权凭据"
    LIST_FIELDS = ["凭据编号", "产权登记号", "权利人", "合作用途", "授权地区",
                   "授权月份", "版本", "状态", "绑定合作方", "备注说明"]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = CREDENTIAL_STATUSES
    ACTION_RULES: dict[str, str] = {}

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    def list_credentials(
        self,
        *,
        filters: dict[str, str] | None = None,
        holder: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(CREDENTIAL_MODULE))
        filters = filters or {}

        def match(row: dict[str, Any], key: str, expected: str) -> bool:
            if key in {"产权id", "申请id", "绑定申请id"}:
                return str(row.get(key) or row.get({"申请id": "绑定申请id"}.get(key, key)) or "") == str(expected)
            return expected.casefold() in str(row.get(key, "")).casefold()

        for key, expected in filters.items():
            expected = str(expected).strip()
            if not expected:
                continue
            if key == "holder" or key == "权利人":
                rows = [r for r in rows if expected in (r.get("共有权利人") or [])
                        or expected in str(r.get("权利人", ""))]
            elif key in {"产权id", "产权标识"}:
                rows = [r for r in rows if str(r.get("产权id") or "") == str(expected)]
            elif key in {"申请id", "绑定申请id"}:
                rows = [r for r in rows if str(r.get("绑定申请id") or "") == str(expected)]
            elif key in self.LIST_FIELDS or key in {"合作用途", "授权地区", "授权月份", "状态"}:
                rows = [r for r in rows if match(r, key, expected)]
        if holder:
            holder = holder.strip()
            rows = [r for r in rows if holder in (r.get("共有权利人") or [])
                    or holder in str(r.get("权利人", ""))]
        rows.sort(key=lambda r: int(r.get("id", 0)), reverse=True)
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_credential(self, credential_id: int) -> dict[str, Any] | None:
        return store.find(CREDENTIAL_MODULE, credential_id)

    def find_consent(self, consent_id: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """按同意记录 id 跨凭据定位 ``(凭据, 台账事件)``。"""
        for cred in store.rows(CREDENTIAL_MODULE):
            for event in cred.get("同意记录", []):
                if event.get("同意记录id") == consent_id:
                    return cred, event
        return None

    def my_decisions(self, holder: str) -> dict[str, Any]:
        """回执失联重进后的本人视图：只含本人决定与凭据有效版本。

        刻意不返回其他权利人的确认位或决定，保证「只能看到本人作出的
        决定和有效版本」。
        """
        holder = str(holder or "").strip()
        if not holder:
            return {"权利人": "", "decisions": [], "total": 0,
                    "message": "缺少权利人身份，无法回查本人授权决定"}
        decisions: list[dict[str, Any]] = []
        for cred in store.rows(CREDENTIAL_MODULE):
            slots = cred.get("确认位", [])
            my_slot = next((s for s in slots if s.get("权利人") == holder), None)
            my_events = [e for e in cred.get("同意记录", []) if e.get("权利人") == holder]
            if my_slot is None and not my_events:
                continue
            decisions.append({
                "凭据id": cred.get("id"),
                "凭据编号": cred.get("凭据编号"),
                "产权id": cred.get("产权id"),
                "产权登记号": cred.get("产权登记号"),
                "产权名称": cred.get("产权名称"),
                "合作用途": cred.get("合作用途"),
                "授权地区": cred.get("授权地区"),
                "授权月份": cred.get("授权月份"),
                "范围键": cred.get("范围键"),
                "有效版本": cred.get("版本", 1),
                "凭据版本": cred.get("版本", 1),
                "凭据状态": cred.get("状态"),
                "完整授权": bool(cred.get("完整授权")),
                "本人决定": {
                    "权利人": holder,
                    "状态": (my_slot or {}).get("状态", "待确认"),
                    "决定": (my_slot or {}).get("决定"),
                    "确认时间": (my_slot or {}).get("确认时间"),
                    "回执号": (my_slot or {}).get("回执号"),
                    "同意记录id": (my_slot or {}).get("同意记录id"),
                    "撤回已核实": any(
                        e.get("记录状态") == CONSENT_WITHDRAW_VERIFIED for e in my_events
                    ),
                },
                "本人同意记录": [
                    {
                        "同意记录id": e.get("同意记录id"),
                        "决定": e.get("决定"),
                        "记录状态": e.get("记录状态"),
                        "时间": e.get("时间"),
                        "回执号": e.get("回执号"),
                        "核实人": e.get("核实人"),
                        "核实时间": e.get("核实时间"),
                        "撤回原因": e.get("撤回原因"),
                    }
                    for e in my_events
                ],
                "绑定申请id": cred.get("绑定申请id"),
                "绑定合作方": cred.get("绑定合作方"),
            })
        decisions.sort(key=lambda d: int(d["凭据id"] or 0), reverse=True)
        return {"权利人": holder, "decisions": decisions, "total": len(decisions)}

    # ------------------------------------------------------------------
    # 创建凭据
    # ------------------------------------------------------------------
    def _resolve_rights(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        rights_id = values.get("产权id", values.get("rights_id", values.get("权利id")))
        rights_no = values.get("产权登记号", values.get("rights_no", values.get("登记号")))
        if rights_id not in (None, ""):
            try:
                row = store.find(RIGHTS_MODULE, int(rights_id))
            except (TypeError, ValueError):
                row = None
            if row:
                return row, ""
        if rights_no:
            for row in store.rows(RIGHTS_MODULE):
                if str(row.get("登记编号") or "") == str(rights_no) or \
                   str(row.get("登记号") or "") == str(rights_no):
                    return row, ""
        return None, "未找到对应产权登记，请先在「知识产权」模块登记共有产权"

    def create_credential(
        self, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        rights_row, error = self._resolve_rights(values)
        if rights_row is None:
            return None, error
        if rights_row.get("status") == "已撤回":
            return None, f"产权登记 {rights_row.get('登记编号') or rights_row.get('id')} 已撤回，不能新设共同授权凭据"

        scope = normalize_scope(
            values.get("合作用途", values.get("purpose", "")),
            values.get("授权地区", values.get("region", "")),
            values.get("授权月份", values.get("month", "")),
        )
        if not scope["合作用途"]:
            return None, "缺少合作用途：一张共同授权凭据必须明确本次使用的同一用途"
        if not scope["授权地区"] or not scope["授权月份"]:
            return None, "缺少授权地区或授权月份：独家经营范围必须精确到地区与月份"

        app = None
        app_id = values.get("申请id", values.get("application_id", values.get("合作协议id")))
        if app_id not in (None, ""):
            try:
                app = store.find(COOP_MODULE, int(app_id))
            except (TypeError, ValueError):
                app = None
            if app is None:
                return None, f"合作申请 {app_id} 不存在"
            app_scope = application_scope(app)
            if is_exclusive_application(app):
                for key in ("合作用途", "授权地区", "授权月份"):
                    if app_scope[key] and scope[key] and app_scope[key] != scope[key]:
                        return None, (
                            f"凭据范围{key}「{scope[key]}」与合作申请「{app.get(key)}」不一致；"
                            "不同合作用途/地区/月份的同意不能合并到一张凭据"
                        )
                # 以申请上登记的范围为准，避免调用方传入漂移值。
                scope = app_scope if app_scope["合作用途"] else scope
            existing_cid = app.get("授权凭据id")
            if existing_cid:
                existing = store.find(CREDENTIAL_MODULE, int(existing_cid))
                if existing and existing.get("状态") != "已消费":
                    return existing, (
                        f"申请「{app.get('合作方') or app.get('id')}」已存在共同授权凭据 "
                        f"{existing.get('凭据编号')}，请勿重复发起；可直接通知权利人确认"
                    )

        holder_names = rights_holders(rights_row)
        override = parse_holder_names(values.get("权利人清单", values.get("holders")))
        if override and override != holder_names:
            # 显式清单只能是登记共有人的子集（剔除已无资格者），不能塞进外人。
            unknown = [name for name in override if name not in holder_names]
            if unknown:
                return None, f"「{'、'.join(unknown)}」不是该产权登记的共有权利人，不能纳入共同授权凭据"
            holder_names = override
        if not holder_names:
            return None, "该产权登记没有可用的共有权利人，无法生成共同授权凭据"

        actor = str(values.get("经办人", values.get("创建人", "经办人")) or "经办人")
        with store.edit_modules(CREDENTIAL_MODULE, COOP_MODULE) as snap:
            creds = snap[CREDENTIAL_MODULE]
            coops = snap[COOP_MODULE]
            cid = max((int(c.get("id", 0)) for c in creds), default=0) + 1
            ts = now_iso()
            cred = {
                "id": cid,
                "凭据编号": f"JAC-{datetime.now():%Y%m%d}-{cid:04d}",
                "产权id": rights_row.get("id"),
                "产权登记号": rights_row.get("登记编号") or rights_row.get("登记号") or "",
                "产权名称": rights_row.get("权利类型", ""),
                "权利人": "、".join(holder_names),
                "共有权利人": holder_names,
                **scope,
                "版本": 1,
                "状态": "待确认",
                "完整授权": False,
                "确认位": [
                    {
                        "权利人": name,
                        "状态": SLOT_PENDING,
                        "决定": None,
                        "确认时间": None,
                        "回执号": None,
                        "同意记录id": None,
                        "版本": 1,
                    }
                    for name in holder_names
                ],
                "同意记录": [],
                "绑定申请id": app.get("id") if app else None,
                "绑定合作方": app.get("合作方") if app else None,
                "锁定时间": None,
                "消费时间": None,
                "经办人": actor,
                "created_at": ts,
                "updated_at": ts,
                "status": "待确认",
                "pending": True,
                "abnormal": False,
                "备注说明": f"共同授权凭据：{scope['合作用途']}／{scope['授权地区']}／{scope['授权月份']}",
            }
            creds.append(cred)
            if app is not None:
                live_app = next((a for a in coops if a.get("id") == app["id"]), app)
                live_app["授权凭据id"] = cid
                live_app.setdefault("是否独家", "是")
                live_app["合作用途"] = scope["合作用途"]
                live_app["授权地区"] = scope["授权地区"]
                live_app["授权月份"] = scope["授权月份"]
                live_app["独家流程状态"] = "授权确认中"
                live_app["独家资格状态"] = live_app.get("独家资格状态") or "待授权确认"
        return cred, (
            f"共同授权凭据 {cred['凭据编号']} 已建立，等待 {len(holder_names)} 位共有权利人"
            f"（{ '、'.join(holder_names) }）针对同一用途逐一确认"
        )

    # ------------------------------------------------------------------
    # 权利人确认 / 撤回（本人身份，幂等，不代签）
    # ------------------------------------------------------------------
    def _credential_in_tx(self, creds: list[dict[str, Any]], cid: int):
        return next((c for c in creds if c.get("id") == cid), None)

    @staticmethod
    def _recompute_completeness(cred: dict[str, Any]) -> None:
        slots = cred.get("确认位", [])
        complete = bool(slots) and all(s.get("状态") == SLOT_AGREED for s in slots)
        cred["完整授权"] = complete
        if complete and cred.get("状态") not in {"已锁定", "已消费"}:
            cred["状态"] = "有效"
        elif not complete and cred.get("状态") == "有效":
            cred["状态"] = "待确认"

    def confirm(
        self, credential_id: int, holder: str, decision: str = "同意",
        receipt_no: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        holder = str(holder or "").strip()
        if not holder:
            return None, "缺少权利人身份：确认必须由共有权利人本人作出"
        decision = str(decision or "同意").strip()
        if decision not in {"同意", "确认同意"}:
            return self.withdraw(credential_id, holder)

        with store.edit_modules(CREDENTIAL_MODULE, COOP_MODULE) as snap:
            creds = snap[CREDENTIAL_MODULE]
            coops = snap[COOP_MODULE]
            cred = self._credential_in_tx(creds, credential_id)
            if cred is None:
                return None, f"共同授权凭据 {credential_id} 不存在"
            if cred.get("状态") == "已消费":
                return None, f"凭据 {cred.get('凭据编号')} 已被签约消费，不能再确认"
            slot = next((s for s in cred.get("确认位", []) if s.get("权利人") == holder), None)
            if slot is None:
                # 关键防代签：只有本凭据列明的共有权利人能确认自己的位置。
                return None, (
                    f"「{holder}」不在凭据 {cred.get('凭据编号')} 的共有权利人清单 "
                    f"（{'、'.join(cred.get('共有权利人', []))}）中，不能代为确认"
                )

            ts = now_iso()
            if slot.get("状态") == SLOT_AGREED and slot.get("同意记录id"):
                # 回执失联后的重试：幂等返回本人原决定与原回执，不新增记录、
                # 不触碰其他权利人。
                return cred, (
                    f"权利人「{holder}」已作出同意决定，回执 {slot.get('回执号')}；"
                    "本次为重试，按原决定幂等返回，未替其他权利人签署"
                )
            if slot.get("状态") == SLOT_WITHDRAW_PENDING:
                return None, f"权利人「{holder}」的撤回正在核实中，核实结论出具前不能重新确认"
            if slot.get("状态") == SLOT_WITHDRAWN or cred.get("状态") == "已失效":
                return None, (
                    f"权利人「{holder}」的同意已经核实撤回，该同意不能恢复或重用；"
                    "请针对同一用途重新发起一张共同授权凭据"
                )

            ledger = cred.setdefault("同意记录", [])
            consent_id = f"{cred['凭据编号']}-C{len(ledger) + 1:03d}"
            receipt = receipt_no or f"RCPT-{cred['id']:04d}-{len(ledger) + 1:03d}"
            event = {
                "同意记录id": consent_id,
                "回执号": receipt,
                "权利人": holder,
                "决定": "同意",
                "记录状态": CONSENT_VALID,
                "凭据版本": cred.get("版本", 1),
                "合作用途": cred.get("合作用途"),
                "授权地区": cred.get("授权地区"),
                "授权月份": cred.get("授权月份"),
                "时间": ts,
                "备注": "权利人本人确认同一用途授权",
            }
            ledger.append(event)
            slot.update({
                "状态": SLOT_AGREED,
                "决定": "同意",
                "确认时间": ts,
                "回执号": receipt,
                "同意记录id": consent_id,
                "版本": cred.get("版本", 1),
            })
            cred["updated_at"] = ts
            self._recompute_completeness(cred)
            self._sync_application_status(coops, cred)

            agreed = sum(1 for s in cred["确认位"] if s.get("状态") == SLOT_AGREED)
            total = len(cred["确认位"])
            if cred["完整授权"]:
                msg = (
                    f"权利人「{holder}」确认成功（回执 {receipt}）；全部 {total} 位共有权利人"
                    f"均已针对「{cred.get('合作用途')}」确认，凭据 {cred['凭据编号']} 已成为有效"
                    "共同授权凭据，可用于签订协议"
                )
            else:
                pending = [s["权利人"] for s in cred["确认位"] if s.get("状态") != SLOT_AGREED]
                msg = (
                    f"权利人「{holder}」确认成功（回执 {receipt}），进度 {agreed}/{total}；"
                    f"仍待确认：{'、'.join(pending)}。重试不会替这些权利人代签"
                )
            return cred, msg

    def withdraw(
        self, credential_id: int, holder: str, reason: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        holder = str(holder or "").strip()
        if not holder:
            return None, "缺少权利人身份：撤回必须由同意人本人提出"
        with store.edit_modules(CREDENTIAL_MODULE, COOP_MODULE) as snap:
            creds = snap[CREDENTIAL_MODULE]
            coops = snap[COOP_MODULE]
            cred = self._credential_in_tx(creds, credential_id)
            if cred is None:
                return None, f"共同授权凭据 {credential_id} 不存在"
            slot = next((s for s in cred.get("确认位", []) if s.get("权利人") == holder), None)
            if slot is None:
                return None, f"「{holder}」不是凭据 {cred.get('凭据编号')} 的共有权利人，无权撤回"
            if slot.get("状态") != SLOT_AGREED:
                return None, f"权利人「{holder}」当前没有有效同意可撤回（状态：{slot.get('状态')}）"

            ts = now_iso()
            ledger = cred.setdefault("同意记录", [])
            withdraw_id = f"{cred['凭据编号']}-W{len(ledger) + 1:03d}"
            event = {
                "同意记录id": withdraw_id,
                "关联同意记录id": slot.get("同意记录id"),
                "权利人": holder,
                "决定": "撤回",
                "记录状态": CONSENT_WITHDRAW_PENDING,
                "凭据版本": cred.get("版本", 1),
                "合作用途": cred.get("合作用途"),
                "授权地区": cred.get("授权地区"),
                "授权月份": cred.get("授权月份"),
                "时间": ts,
                "撤回原因": reason,
                "核实人": None,
                "核实时间": None,
            }
            ledger.append(event)
            slot["状态"] = SLOT_WITHDRAW_PENDING
            cred["完整授权"] = False
            if cred.get("状态") in {"有效"}:
                cred["状态"] = "待确认"
            cred["abnormal"] = True
            cred["updated_at"] = ts
            self._sync_application_status(coops, cred)
            return cred, (
                f"权利人「{holder}」的撤回申请已登记（记录 {withdraw_id}），须经经办人核实；"
                "核实通过前该凭据不再构成完整授权，已确认的同意不会被任何新申请重用"
            )

    def verify_withdrawal(
        self,
        consent_id: str,
        conclusion: str = "确认撤回",
        verifier: str = "经办人",
        note: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """经办人核实撤回：确认则永久封死该同意的重用；驳回则恢复同意。"""
        conclusion = str(conclusion or "确认撤回").strip()
        confirm = conclusion in {"确认撤回", "核实确认", "同意撤回", "确认", "verified", "approve"}
        with store.edit_modules(CREDENTIAL_MODULE, COOP_MODULE) as snap:
            creds = snap[CREDENTIAL_MODULE]
            coops = snap[COOP_MODULE]
            target_cred = None
            target_event = None
            for cred in creds:
                for event in cred.get("同意记录", []):
                    if event.get("同意记录id") == consent_id:
                        target_cred, target_event = cred, event
                        break
                if target_event:
                    break
            if target_event is None:
                # 兼容传入原始同意记录 id：定位其名下最新一条待核实撤回。
                for cred in creds:
                    original = next((e for e in cred.get("同意记录", [])
                                     if e.get("同意记录id") == consent_id and e.get("决定") == "同意"), None)
                    if original:
                        pending = [e for e in cred.get("同意记录", [])
                                   if e.get("权利人") == original.get("权利人")
                                   and e.get("决定") == "撤回"
                                   and e.get("记录状态") == CONSENT_WITHDRAW_PENDING]
                        if pending:
                            target_cred, target_event = cred, pending[-1]
                            break
            if target_event is None:
                return None, f"未找到同意/撤回记录 {consent_id}"
            if target_event.get("决定") != "撤回":
                return None, f"记录 {consent_id} 不是撤回记录，无法核实"
            if target_event.get("记录状态") != CONSENT_WITHDRAW_PENDING:
                return None, f"撤回记录 {consent_id} 已核实（{target_event.get('记录状态')}），不能重复核实"

            ts = now_iso()
            holder = target_event.get("权利人")
            slot = next((s for s in target_cred.get("确认位", []) if s.get("权利人") == holder), None)
            target_event["核实人"] = verifier
            target_event["核实时间"] = ts
            target_event["核实备注"] = note

            if confirm:
                target_event["记录状态"] = CONSENT_WITHDRAW_VERIFIED
                original_id = target_event.get("关联同意记录id")
                for event in target_cred.get("同意记录", []):
                    if event.get("同意记录id") == original_id or (
                        event.get("权利人") == holder and event.get("决定") == "同意"
                    ):
                        event["记录状态"] = CONSENT_WITHDRAW_VERIFIED
                        event["核实撤回时间"] = ts
                if slot:
                    slot["状态"] = SLOT_WITHDRAWN
                target_cred["状态"] = "已失效"
                target_cred["完整授权"] = False
                target_cred["abnormal"] = True
                target_cred["updated_at"] = ts
                self._sync_application_status(coops, target_cred)
                return target_cred, (
                    f"撤回已经经办人「{verifier}」核实：权利人「{holder}」的同意永久标记为"
                    "「撤回已核实」，不能给任何新申请重用；凭据 "
                    f"{target_cred.get('凭据编号')} 已失效，相关申请须重新发起共同授权"
                )

            target_event["记录状态"] = CONSENT_WITHDRAW_REJECTED
            if slot:
                slot["状态"] = SLOT_AGREED
            target_cred["abnormal"] = any(
                e.get("记录状态") == CONSENT_WITHDRAW_VERIFIED
                for e in target_cred.get("同意记录", [])
            )
            target_cred["updated_at"] = ts
            self._recompute_completeness(target_cred)
            self._sync_application_status(coops, target_cred)
            return target_cred, (
                f"经办人「{verifier}」驳回了「{holder}」的撤回申请，原同意恢复有效；"
                f"凭据 {target_cred.get('凭据编号')} 完整授权状态已重新核算"
            )

    @staticmethod
    def _sync_application_status(coops: list[dict[str, Any]], cred: dict[str, Any]) -> None:
        app_id = cred.get("绑定申请id")
        if app_id is None:
            return
        app = next((a for a in coops if a.get("id") == app_id), None)
        if app is None or app.get("status") == "已确认":
            return
        if cred.get("状态") == "已失效":
            app["独家流程状态"] = "授权失效需重新授权"
            app["独家资格状态"] = "授权失效"
        elif cred.get("完整授权"):
            app["独家流程状态"] = "授权完整待签约"
            app["独家资格状态"] = "授权完整"
        else:
            app["独家流程状态"] = "授权确认中"

    # ------------------------------------------------------------------
    # 锁定
    # ------------------------------------------------------------------
    def lock_credential(
        self, credential_id: int, application_id: int | str | None = None,
        actor: str = "经办人",
    ) -> tuple[dict[str, Any] | None, str]:
        with store.edit_modules(CREDENTIAL_MODULE, COOP_MODULE) as snap:
            creds = snap[CREDENTIAL_MODULE]
            coops = snap[COOP_MODULE]
            cred = self._credential_in_tx(creds, credential_id)
            if cred is None:
                return None, f"共同授权凭据 {credential_id} 不存在"
            if cred.get("状态") == "已消费":
                return None, f"凭据 {cred.get('凭据编号')} 已被消费，不能再次锁定"
            if not cred.get("完整授权") or cred.get("状态") not in {"有效", "已锁定"}:
                pending = [s["权利人"] for s in cred.get("确认位", []) if s.get("状态") != SLOT_AGREED]
                return None, f"凭据尚不完整（待确认：{'、'.join(pending) or cred.get('状态')}），不能锁定"

            app = None
            if application_id not in (None, ""):
                app = next((a for a in coops if a.get("id") == int(application_id)), None)
                if app is None:
                    return None, f"合作申请 {application_id} 不存在"
            if cred.get("绑定申请id") and app and cred["绑定申请id"] != app["id"]:
                return None, (
                    f"凭据已绑定申请 {cred['绑定申请id']}，不能锁定给申请 {app['id']}；"
                    "一张凭据只能服务同一用途的一份申请"
                )
            ts = now_iso()
            cred["状态"] = "已锁定"
            cred["锁定时间"] = cred.get("锁定时间") or ts
            cred["锁定人"] = actor
            cred["绑定申请id"] = app["id"] if app else cred.get("绑定申请id")
            if app:
                app["授权凭据id"] = cred["id"]
                app["独家流程状态"] = "凭据已锁定待签约"
                app["独家资格状态"] = "凭据已锁定"
            cred["updated_at"] = ts
            return cred, f"有效共同授权凭据 {cred['凭据编号']} 已锁定，签约时将原子消费"

    # ------------------------------------------------------------------
    # 范围冲突查明 / 经办核定 / 等候与重新约期
    # ------------------------------------------------------------------
    def scope_summary(
        self, purpose: str = "", region: str = "", month: str = "", **extra: Any
    ) -> dict[str, Any]:
        # 同时接受中文关键字调用（如 scope_summary(**SCOPE)）。
        purpose = purpose or str(extra.get("合作用途", "") or "")
        region = region or str(extra.get("授权地区", "") or "")
        month = month or str(extra.get("授权月份", "") or "")
        scope = normalize_scope(purpose, region, month)
        coops = [a for a in store.rows(COOP_MODULE) if is_exclusive_application(a)]
        if scope["合作用途"]:
            coops = [a for a in coops if application_scope(a)["范围键"] == scope["范围键"]]
        else:
            # 未给范围时按范围键分组返回全部冲突视图。
            pass

        credentials = {c["id"]: c for c in store.rows(CREDENTIAL_MODULE)}

        def candidate(app: dict[str, Any], rank: int | None = None) -> dict[str, Any]:
            cid = app.get("授权凭据id")
            cred = credentials.get(int(cid)) if cid not in (None, "") else None
            if cred is None:
                cred = next((c for c in credentials.values() if c.get("绑定申请id") == app.get("id")), None)
            agreed = [s["权利人"] for s in (cred or {}).get("确认位", []) if s.get("状态") == SLOT_AGREED]
            pending = [s["权利人"] for s in (cred or {}).get("确认位", []) if s.get("状态") != SLOT_AGREED]
            signed_winner = app.get("status") == "已确认" and app.get("独家资格状态") == "已获本月独家资格"
            return {
                "申请id": app.get("id"),
                "合作方": app.get("合作方"),
                "协议编号": app.get("登记编号"),
                "申请状态": app.get("status"),
                "受理时间": app.get("受理时间") or app.get("created_at"),
                "受理序号": app.get("id"),
                "独家流程状态": app.get("独家流程状态"),
                "独家资格状态": app.get("独家资格状态"),
                "经办核定结果": app.get("经办核定结果"),
                "待签去向": app.get("待签去向"),
                "凭据id": (cred or {}).get("id"),
                "凭据编号": (cred or {}).get("凭据编号"),
                "凭据状态": (cred or {}).get("状态"),
                "凭据版本": (cred or {}).get("版本"),
                "完整授权": bool((cred or {}).get("完整授权")),
                "已同意权利人": agreed,
                "未完成权利人": pending,
                "已签成获资格": bool(signed_winner),
                "排序": rank,
                "查明结论": self._candidate_verdict(app, cred),
            }

        candidates = [candidate(a) for a in coops]
        complete_pending = [
            c for c in candidates
            if c["完整授权"] and c["申请状态"] != "已确认"
            and c["凭据状态"] in {"有效", "已锁定"}
        ]
        complete_pending.sort(key=lambda c: (str(c["受理时间"] or ""), int(c["申请id"] or 0)))
        for index, item in enumerate(complete_pending, start=1):
            item["排序"] = index
        winner = next((c for c in candidates if c["已签成获资格"]), None)
        suggested = complete_pending[0] if complete_pending else None
        if winner:
            winner_id = winner["申请id"]
            winner_source = "已签成"
        elif suggested:
            winner_id = suggested["申请id"]
            winner_source = "受理在先"
        else:
            winner_id = None
            winner_source = None

        return {
            **scope,
            "申请数": len(candidates),
            "完整授权待办数": len(complete_pending),
            "存在竞争": len(complete_pending) >= 2 or sum(1 for c in candidates if c["已签成获资格"]) >= 1 and len(candidates) > 1,
            "本月资格方申请id": winner_id,
            "资格查明依据": winner_source,
            "本月资格方": next((c for c in candidates if c["申请id"] == winner_id), None),
            "候选申请": candidates,
            "说明": self._scope_message(scope, candidates, winner, suggested),
        }

    @staticmethod
    def _candidate_verdict(app: dict[str, Any], cred: dict[str, Any] | None) -> str:
        if app.get("status") == "已确认" and app.get("独家资格状态") == "已获本月独家资格":
            return "已签成，取得本月独家经营资格并进入销售准备"
        if app.get("独家资格状态") == "需重新约期":
            return "需重新约期"
        if app.get("独家资格状态") == "继续等候" or app.get("独家流程状态") == "继续等候":
            return "另一方：继续等候"
        if cred and cred.get("完整授权") and cred.get("状态") in {"有效", "已锁定"}:
            return "授权完整，待签约竞争本月资格"
        if cred:
            return "授权尚未完整"
        return "尚未建立共同授权凭据"

    @staticmethod
    def _scope_message(scope, candidates, winner, suggested) -> str:
        if winner:
            return (
                f"范围「{scope['合作用途']}／{scope['授权地区']}／{scope['授权月份']}」"
                f"本月独家资格已由「{winner.get('合作方')}」签成取得；其他申请可回查本人原同意并按"
                "经办人处置继续等候或重新约期。"
            )
        if suggested and len([c for c in candidates if c["完整授权"]]) >= 2:
            return (
                f"两份及以上申请均持完整授权同时待办：按受理先后查明 "
                f"「{suggested.get('合作方')}」（申请 {suggested['申请id']}）为本月资格方，"
                "应优先完成签约锁定消费凭据；其余一方由经办人核定继续等候或重新约期。"
            )
        if suggested:
            return f"「{suggested.get('合作方')}」授权完整且受理在先，可签约取得本月资格。"
        return "当前范围暂无完整授权的待办独家申请。"

    def list_conflicts(self) -> list[dict[str, Any]]:
        """列出所有存在「两份完整授权独家申请同时待办」的范围。"""
        groups: dict[str, list[dict[str, Any]]] = {}
        for app in store.rows(COOP_MODULE):
            if not is_exclusive_application(app):
                continue
            groups.setdefault(application_scope(app)["范围键"], []).append(app)
        result = []
        for key, apps in groups.items():
            if len(apps) < 2:
                continue
            scope = application_scope(apps[0])
            summary = self.scope_summary(
                scope["合作用途"], scope["授权地区"], scope["授权月份"]
            )
            if summary["完整授权待办数"] >= 2 or summary["本月资格方"]:
                result.append(summary)
        result.sort(key=lambda s: s["范围键"])
        return result

    def adjudicate(
        self, application_id: int, decision: str,
        target_month: str | None = None, verifier: str = "经办人", note: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """经办人对竞争申请作出处置：核定本月资格方 / 继续等候 / 重新约期。"""
        decision = str(decision or "").strip()
        award = decision in {"核定获胜", "核定为本月资格方", "授予本月资格", "核定资格", "award"}
        wait = decision in {"继续等候", "等候", "wait"}
        reschedule = decision in {"重新约期", "改期", "reschedule"}
        if not (award or wait or reschedule):
            return None, f"不支持的经办处置「{decision}」，可选：核定获胜 / 继续等候 / 重新约期"

        with store.edit(COOP_MODULE):
            coops = store.rows(COOP_MODULE)
            app = next((a for a in coops if a.get("id") == application_id), None)
            if app is None:
                return None, f"合作申请 {application_id} 不存在"
            if not is_exclusive_application(app):
                return None, "该合作协议不是独家经营申请，无需范围核定"
            if app.get("status") == "已确认":
                return app, f"申请「{app.get('合作方')}」已签订，无需再处置"
            ts = now_iso()
            app["经办核定人"] = verifier
            app["经办核定时间"] = ts
            app["经办核定备注"] = note

            if award:
                app["经办核定结果"] = "核定为本月资格方"
                app["独家流程状态"] = "资格已核定待签约"
                app["独家资格状态"] = "资格核定待签约"
                app["待签去向"] = (
                    f"经办人「{verifier}」核定其为 {app.get('授权地区')} {app.get('授权月份')} "
                    f"「{app.get('合作用途')}」本月独家经营资格方，待签订协议锁定消费凭据"
                )
                return app, (
                    f"已核定「{app.get('合作方')}」（申请 {application_id}）为本月资格方；"
                    "资格在协议签订并消费凭据后正式生效，获准方进入销售准备"
                )
            if wait:
                app["经办核定结果"] = "继续等候"
                app["独家流程状态"] = "继续等候"
                app["独家资格状态"] = "继续等候"
                app["待签去向"] = (
                    f"本月范围资格竞争中由受理在先/签成一方取得；「{app.get('合作方')}」"
                    "继续等候后续名额，本人原同意记录仍可在共同授权凭据中回查"
                )
                return app, f"已将「{app.get('合作方')}」的申请 {application_id} 标记为继续等候"

            month = normalize_month(target_month or app.get("授权月份"))
            if not month:
                return None, "重新约期需要提供目标月份（如 2026-10）"
            old_month = app.get("授权月份")
            app["经办核定结果"] = "需重新约期"
            app["独家流程状态"] = "需重新约期待新授权"
            app["独家资格状态"] = "需重新约期"
            app["授权月份"] = month
            # 月份范围变化后，旧凭据不能覆盖新月份；解除绑定并要求重新确认。
            old_cid = app.get("授权凭据id")
            app["授权凭据id"] = None
            app["待签去向"] = (
                f"已由 {old_month} 重新约期至 {month}；原共同授权凭据"
                f"（{old_cid or '无'}）仅覆盖原月份，需就 {month} 新范围由全体"
                "仍有资格的共有权利人重新确认"
            )
            return app, (
                f"已安排「{app.get('合作方')}」重新约期至 {month}；请针对新月份重新发起"
                "共同授权凭据，旧同意不跨月份/用途合并重用"
            )

    # ------------------------------------------------------------------
    # 签订：锁定并消费有效凭据 + 独家唯一性 + 销售准备
    # ------------------------------------------------------------------
    def sign_application(
        self, application_id: int, actor: str = "经办人",
    ) -> tuple[dict[str, Any] | None, str]:
        with store.edit_modules(COOP_MODULE, CREDENTIAL_MODULE, SALES_MODULE) as snap:
            coops = snap[COOP_MODULE]
            creds = snap[CREDENTIAL_MODULE]
            sales = snap[SALES_MODULE]

            app = next((a for a in coops if a.get("id") == application_id), None)
            if app is None:
                return None, f"合作协议 {application_id} 不存在或已归档"
            if app.get("status") == "已确认" and app.get("独家资格状态") == "已获本月独家资格":
                return app, (
                    f"协议 {app.get('登记编号') or application_id} 已签订并取得本月独家资格，"
                    "凭据已消费、销售准备已建档，请勿重复签约"
                )

            scope = application_scope(app)
            if not scope["合作用途"]:
                return None, "独家申请缺少合作用途，签订前无法核验共同授权"
            if not scope["授权地区"] or not scope["授权月份"]:
                return None, "独家申请缺少授权地区或月份，无法确定独家范围"

            cid = app.get("授权凭据id")
            cred = next((c for c in creds if c.get("id") == int(cid)), None) if cid not in (None, "") else None
            if cred is None:
                cred = next((c for c in creds if c.get("绑定申请id") == application_id), None)
            if cred is None:
                return None, (
                    "签订协议前必须先建立共同授权凭据，并由所有仍有资格的共有权利人"
                    "针对同一用途确认完毕"
                )

            # 同一用途/地区/月份必须完全一致：不同用途的同意不能合并。
            for key, label in (("合作用途", "合作用途"), ("授权地区", "授权地区"), ("授权月份", "授权月份")):
                if str(cred.get(key) or "") != scope[key]:
                    return None, (
                        f"凭据的{label}「{cred.get(key)}」与申请「{app.get(key)}」不一致："
                        "不同合作用途/范围的同意不能合并，本凭据不能用于本次签订"
                    )

            if cred.get("状态") == "已消费" and cred.get("消费申请id") not in (None, application_id):
                return None, f"共同授权凭据 {cred.get('凭据编号')} 已被其他申请锁定消费"

            verified_withdrawn = [
                e for e in cred.get("同意记录", [])
                if e.get("记录状态") == CONSENT_WITHDRAW_VERIFIED
            ]
            if verified_withdrawn:
                holders = "、".join(sorted({e.get("权利人", "") for e in verified_withdrawn}))
                return None, (
                    f"凭据中权利人「{holders}」存在「撤回已核实」的同意记录：经核实撤回的同意"
                    "不能给新申请重用；请重新发起共同授权后再签订"
                )

            incomplete = [
                s["权利人"] for s in cred.get("确认位", []) if s.get("状态") != SLOT_AGREED
            ]
            if not cred.get("完整授权") or cred.get("状态") not in {"有效", "已锁定"} or incomplete:
                state = "、".join(incomplete) or cred.get("状态", "未知")
                return None, f"共同授权凭据尚未完整有效（未完成确认：{state}），不能签订协议"

            # 本月同一范围独家资格唯一性：只给签成的一家。
            winner = next(
                (
                    a for a in coops
                    if a.get("id") != application_id
                    and is_exclusive_application(a)
                    and application_scope(a)["范围键"] == scope["范围键"]
                    and a.get("status") == "已确认"
                    and a.get("独家资格状态") == "已获本月独家资格"
                ),
                None,
            )
            if winner is not None:
                return None, (
                    f"同一用途「{scope['合作用途']}」及地区 {scope['授权地区']} 的 "
                    f"{scope['授权月份']} 独家经营资格已由「{winner.get('合作方')}」签成取得"
                    f"（协议 {winner.get('登记编号') or winner.get('id')}）；本申请不能重复签约，"
                    "请由经办人核定继续等候或重新约期"
                )

            ts = now_iso()
            # —— 锁定并消费凭据（同一事务）——
            cred["状态"] = "已消费"
            cred["锁定时间"] = cred.get("锁定时间") or ts
            cred["消费时间"] = ts
            cred["消费申请id"] = application_id
            cred["锁定人"] = actor
            cred["绑定申请id"] = application_id
            cred["updated_at"] = ts

            # —— 签订合作协议，授予本月独家资格 ——
            app["status"] = "已确认"
            app["pending"] = False
            app["abnormal"] = False
            app["签订日期"] = app.get("签订日期") or ts[:10]
            app["签约时间"] = ts
            app["授权凭据id"] = cred["id"]
            app["独家资格状态"] = "已获本月独家资格"
            app["独家流程状态"] = "已签约进入销售准备"
            app["经办核定结果"] = app.get("经办核定结果") or "签约取得"
            app["待签去向"] = (
                f"已签订：凭据 {cred.get('凭据编号')} 已锁定并消费；「{app.get('合作方')}」"
                f"取得 {scope['授权月份']} {scope['授权地区']} 「{scope['合作用途']}」"
                "本月独家经营资格，进入销售准备"
            )

            # —— 获准方进入销售准备 ——
            prep_id = max((int(r.get("id", 0)) for r in sales), default=0) + 1
            prep = {
                "id": prep_id,
                "销售准备编号": f"SALES-{prep_id:04d}",
                "协议id": application_id,
                "合作协议编号": app.get("登记编号", ""),
                "合作方": app.get("合作方", ""),
                "产权id": cred.get("产权id"),
                "产权登记号": cred.get("产权登记号"),
                "合作用途": scope["合作用途"],
                "授权地区": scope["授权地区"],
                "授权月份": scope["授权月份"],
                "范围键": scope["范围键"],
                "凭据id": cred["id"],
                "凭据编号": cred.get("凭据编号"),
                "状态": "销售准备中",
                "负责人": app.get("负责人", actor),
                "进入时间": ts,
                "status": "销售准备中",
                "pending": True,
                "abnormal": False,
                "备注说明": "同一用途及地区的本月独家资格签成后自动建档",
            }
            sales.append(prep)
            app["销售准备id"] = prep_id

            # —— 竞争方去向：默认继续等候，保留其原同意与待签去向回查 ——
            for other in coops:
                if other.get("id") == application_id:
                    continue
                if not is_exclusive_application(other):
                    continue
                if application_scope(other)["范围键"] != scope["范围键"]:
                    continue
                if other.get("status") == "已确认":
                    continue
                if other.get("独家资格状态") != "需重新约期":
                    other["独家资格状态"] = "继续等候"
                    other["独家流程状态"] = "继续等候"
                other["待签去向"] = (
                    f"本月独家资格已由「{app.get('合作方')}」于 {ts[:10]} 签成取得；"
                    "贵方此前取得的共同授权同意记录仍可按权利人本人回查，"
                    "当前申请转入等候队列，可继续等候后续名额或由经办人安排重新约期"
                )

        return app, (
            f"协议已签订：有效共同授权凭据 {cred.get('凭据编号')} 已锁定并消费；"
            f"「{app.get('合作方')}」取得 {scope['授权月份']} {scope['授权地区']} "
            f"「{scope['合作用途']}」本月独家经营资格，已进入销售准备"
        )

    # ------------------------------------------------------------------
    # 组合视图
    # ------------------------------------------------------------------
    def application_view(self, application_id: int) -> dict[str, Any] | None:
        app = store.find(COOP_MODULE, application_id)
        if app is None:
            return None
        cred = None
        cid = app.get("授权凭据id")
        if cid not in (None, ""):
            cred = store.find(CREDENTIAL_MODULE, int(cid))
        if cred is None:
            cred = next((c for c in store.rows(CREDENTIAL_MODULE)
                         if c.get("绑定申请id") == application_id), None)
        return {"application": app, "credential": cred}

    def list_sales_preparations(self) -> list[dict[str, Any]]:
        return list(store.rows(SALES_MODULE))


# 模块级单例，供路由与合作协议服务复用。
authorization_service = AuthorizationService()
