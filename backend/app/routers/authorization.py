"""共同授权凭据与独家经营资格接口。

路由层只做参数摘取与响应包装，全部业务规则在
``app.services.authorization.AuthorizationService`` 与
``app.services.cooperation.CooperationService`` 中。

除主路径 ``/api/authorization-credentials/...`` 外，同时提供
``/api/authorization/...``、``/api/my-authorizations``、
``/api/exclusive-...``、``/api/cooperation/{id}/...`` 等语义别名，
方便工作台与外部经办人系统按各自习惯接入。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request

from app.schemas import ActionResult
from app.services import service_for
from app.services.authorization import authorization_service

router = APIRouter(prefix="/api", tags=["共同授权与独家资格"])


# ---------------------------------------------------------------------------
# 参数工具：同时接受中文字段名与英文别名
# ---------------------------------------------------------------------------

def qp(request: Request, *names: str) -> str | None:
    for name in names:
        value = request.query_params.get(name)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def bp(body: dict[str, Any], *names: str, default: Any = None) -> Any:
    for name in names:
        if name in body and body[name] not in (None, ""):
            return body[name]
    return default


def as_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# 共同授权凭据：列表 / 登记
# ---------------------------------------------------------------------------

@router.get("/authorization-credentials")
def list_credentials(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    filters: dict[str, str] = {}
    for chinese, english in [
        ("凭据编号", "credential_no"), ("产权登记号", "rights_no"),
        ("权利人", "holder"), ("合作用途", "purpose"), ("授权地区", "region"),
        ("授权月份", "month"), ("状态", "status"), ("绑定合作方", "partner"),
    ]:
        value = qp(request, chinese, english)
        if value:
            filters[chinese] = value
    holder = qp(request, "holder", "权利人")
    rights_id = as_int(qp(request, "产权id", "rights_id"))
    application_id = as_int(qp(request, "申请id", "application_id"))
    if rights_id is not None:
        filters["产权id"] = str(rights_id)
    if application_id is not None:
        filters["申请id"] = str(application_id)

    items, total = authorization_service.list_credentials(
        filters=filters, holder=holder, page=page, size=size
    )
    return {"items": items, "total": total, "page": page, "size": size}


@router.post("/authorization-credentials", response_model=ActionResult)
def create_credential(body: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    values = body.get("values") if isinstance(body.get("values"), dict) else body
    cred, message = authorization_service.create_credential(values)
    return ActionResult(ok=cred is not None, message=message, entry=cred)


@router.get("/authorization-credentials/{credential_id}")
def get_credential(credential_id: int) -> dict[str, Any]:
    cred = authorization_service.get_credential(credential_id)
    if cred is None:
        raise HTTPException(status_code=404, detail=f"共同授权凭据 {credential_id} 不存在")
    return cred


@router.get("/authorization-credentials/{credential_id}/consents")
def list_credential_consents(credential_id: int) -> dict[str, Any]:
    """持久同意台账：按凭据回查全部权利人的确认/撤回记录。"""
    cred = authorization_service.get_credential(credential_id)
    if cred is None:
        raise HTTPException(status_code=404, detail=f"共同授权凭据 {credential_id} 不存在")
    records = cred.get("同意记录", [])
    return {
        "凭据id": credential_id,
        "凭据编号": cred.get("凭据编号"),
        "有效版本": cred.get("版本", 1),
        "status": cred.get("状态"),
        "items": records,
        "total": len(records),
    }


# ---------------------------------------------------------------------------
# 权利人本人确认 / 撤回（幂等、防代签）
# ---------------------------------------------------------------------------

@router.post("/authorization-credentials/{credential_id}/confirm", response_model=ActionResult)
def confirm_consent(
    credential_id: int, body: dict[str, Any] = Body(default_factory=dict)
) -> ActionResult:
    holder = bp(body, "权利人", "holder", "name")
    decision = bp(body, "决定", "decision", default="同意")
    receipt = bp(body, "回执号", "receipt_no", "receipt")
    cred, message = authorization_service.confirm(
        credential_id, str(holder or ""), str(decision or "同意"), receipt
    )
    return ActionResult(ok=cred is not None, message=message, entry=cred)


@router.post("/authorization-credentials/{credential_id}/withdraw", response_model=ActionResult)
def withdraw_consent(
    credential_id: int, body: dict[str, Any] = Body(default_factory=dict)
) -> ActionResult:
    holder = bp(body, "权利人", "holder", "name")
    reason = str(bp(body, "原因", "reason", "撤回原因", default="") or "")
    cred, message = authorization_service.withdraw(credential_id, str(holder or ""), reason)
    return ActionResult(ok=cred is not None, message=message, entry=cred)


@router.post("/authorization-credentials/{credential_id}/lock", response_model=ActionResult)
def lock_credential(
    credential_id: int, body: dict[str, Any] = Body(default_factory=dict)
) -> ActionResult:
    application_id = bp(body, "申请id", "application_id", "合作协议id")
    actor = str(bp(body, "经办人", "actor", "操作人", default="经办人") or "经办人")
    cred, message = authorization_service.lock_credential(
        credential_id, application_id, actor
    )
    return ActionResult(ok=cred is not None, message=message, entry=cred)


# ---------------------------------------------------------------------------
# 回执失联重进：本人视角（只看本人决定与有效版本）
# ---------------------------------------------------------------------------

@router.get("/my-authorizations")
def my_authorizations(request: Request) -> dict[str, Any]:
    holder = qp(request, "权利人", "holder", "name") or ""
    return authorization_service.my_decisions(holder)


@router.get("/holders/{holder}/consents")
def holder_consents(holder: str) -> dict[str, Any]:
    return authorization_service.my_decisions(holder)


# ---------------------------------------------------------------------------
# 经办人核实撤回
# ---------------------------------------------------------------------------

@router.post("/consents/{consent_id}/verify-withdrawal", response_model=ActionResult)
def verify_withdrawal(
    consent_id: str, body: dict[str, Any] = Body(default_factory=dict)
) -> ActionResult:
    conclusion = str(bp(body, "结论", "核实结论", "conclusion", "decision",
                        default="确认撤回") or "确认撤回")
    verifier = str(bp(body, "核实人", "经办人", "verifier", "actor",
                       default="经办人") or "经办人")
    note = str(bp(body, "备注", "note", default="") or "")
    cred, message = authorization_service.verify_withdrawal(
        consent_id, conclusion, verifier, note
    )
    return ActionResult(ok=cred is not None, message=message, entry=cred)


@router.post("/authorization-consents/{consent_id}/verify", response_model=ActionResult)
def verify_withdrawal_alias(
    consent_id: str, body: dict[str, Any] = Body(default_factory=dict)
) -> ActionResult:
    return verify_withdrawal(consent_id, body)


# ---------------------------------------------------------------------------
# 范围冲突查明：两份完整授权申请同时待办时，谁拿本月资格
# ---------------------------------------------------------------------------

@router.get("/exclusive-eligibility")
def exclusive_eligibility(request: Request) -> dict[str, Any]:
    return authorization_service.scope_summary(
        purpose=qp(request, "合作用途", "purpose") or "",
        region=qp(request, "授权地区", "region") or "",
        month=qp(request, "授权月份", "month") or "",
    )


@router.get("/exclusive-scopes")
def exclusive_scopes(request: Request) -> dict[str, Any]:
    purpose = qp(request, "合作用途", "purpose")
    if purpose or qp(request, "授权地区", "region") or qp(request, "授权月份", "month"):
        return authorization_service.scope_summary(
            purpose=purpose or "",
            region=qp(request, "授权地区", "region") or "",
            month=qp(request, "授权月份", "month") or "",
        )
    return {"items": authorization_service.list_conflicts(),
            "total": len(authorization_service.list_conflicts())}


@router.get("/exclusive-scopes/conflicts")
def exclusive_conflicts() -> dict[str, Any]:
    items = authorization_service.list_conflicts()
    return {"items": items, "total": len(items)}


# ---------------------------------------------------------------------------
# 合作申请工作流：受理 / 建凭据 / 签订（锁定消费）/ 核定处置 / 改期 / 回查
# ---------------------------------------------------------------------------

def _cooperation_service():
    service = service_for("cooperation")
    if service is None:  # pragma: no cover - 注册表恒定包含 cooperation
        raise HTTPException(status_code=500, detail="合作交流服务未注册")
    return service


@router.post("/cooperation/{coop_id}/accept", response_model=ActionResult)
def accept_cooperation(
    coop_id: int, body: dict[str, Any] = Body(default_factory=dict)
) -> ActionResult:
    actor = str(bp(body, "经办人", "actor", default="经办人") or "经办人")
    entry, message = _cooperation_service().accept_application(coop_id, actor)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/cooperation/{coop_id}/authorization-credentials", response_model=ActionResult)
def create_credential_for_application(
    coop_id: int, body: dict[str, Any] = Body(default_factory=dict)
) -> ActionResult:
    coop = _cooperation_service().get_entry(coop_id)
    if coop is None:
        raise HTTPException(status_code=404, detail=f"合作协议 {coop_id} 不存在")
    values = dict(body.get("values") if isinstance(body.get("values"), dict) else body)
    values.setdefault("申请id", coop_id)
    values.setdefault("合作用途", coop.get("合作用途", coop.get("合作内容", "")))
    values.setdefault("授权地区", coop.get("授权地区", ""))
    values.setdefault("授权月份", coop.get("授权月份", ""))
    values.setdefault("产权id", coop.get("产权id"))
    values.setdefault("产权登记号", coop.get("产权登记号"))
    cred, message = authorization_service.create_credential(values)
    return ActionResult(ok=cred is not None, message=message, entry=cred)


@router.post("/cooperation/{coop_id}/sign", response_model=ActionResult)
def sign_cooperation(
    coop_id: int, body: dict[str, Any] = Body(default_factory=dict)
) -> ActionResult:
    actor = str(bp(body, "经办人", "actor", default="经办人") or "经办人")
    entry, message = authorization_service.sign_application(coop_id, actor)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/cooperation/{coop_id}/adjudicate", response_model=ActionResult)
def adjudicate_cooperation(
    coop_id: int, body: dict[str, Any] = Body(default_factory=dict)
) -> ActionResult:
    decision = str(bp(body, "决定", "决策", "decision", default="") or "")
    target_month = bp(body, "目标月份", "授权月份", "target_month", "month")
    verifier = str(bp(body, "经办人", "核实人", "verifier", default="经办人") or "经办人")
    note = str(bp(body, "备注", "note", default="") or "")
    entry, message = authorization_service.adjudicate(
        coop_id, decision, target_month, verifier, note
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/cooperation/{coop_id}/reschedule", response_model=ActionResult)
def reschedule_cooperation(
    coop_id: int, body: dict[str, Any] = Body(default_factory=dict)
) -> ActionResult:
    month = bp(body, "目标月份", "授权月份", "month", "target_month")
    verifier = str(bp(body, "经办人", "verifier", default="经办人") or "经办人")
    entry, message = authorization_service.adjudicate(
        coop_id, "重新约期", month, verifier
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.get("/cooperation/{coop_id}/authorization")
def cooperation_authorization(coop_id: int) -> dict[str, Any]:
    view = authorization_service.application_view(coop_id)
    if view is None:
        raise HTTPException(status_code=404, detail=f"合作协议 {coop_id} 不存在")
    return view


# ---------------------------------------------------------------------------
# 销售准备台账
# ---------------------------------------------------------------------------

@router.get("/sales-preparations")
def list_sales_preparations() -> dict[str, Any]:
    items = authorization_service.list_sales_preparations()
    return {"items": items, "total": len(items)}


# ---------------------------------------------------------------------------
# 通用模块风格别名：/api/authorization（与统一资源路由同形，便于通用客户端）
# ---------------------------------------------------------------------------

@router.get("/authorization")
def list_authorization_module(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    return list_credentials(request, page=page, size=size)


@router.post("/authorization", response_model=ActionResult)
def create_authorization_module(body: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    return create_credential(body)


@router.get("/authorization/{credential_id}")
def get_authorization_module(credential_id: int) -> dict[str, Any]:
    return get_credential(credential_id)


@router.post("/authorization/{credential_id}/actions", response_model=ActionResult)
def credential_action(
    credential_id: int, body: dict[str, Any] = Body(default_factory=dict)
) -> ActionResult:
    """凭据级动作别名：把通用 ``{action, ...}`` 请求分派到对应工作流。"""
    action = str(bp(body, "action", "动作", default="") or "").strip()
    holder = str(bp(body, "权利人", "holder", "name", default="") or "")
    if action in {"权利人确认", "确认同意", "确认", "同意"}:
        return confirm_consent(credential_id, body)
    if action in {"撤回同意", "撤回", "撤回申请"}:
        return withdraw_consent(credential_id, body)
    if action in {"锁定凭据", "锁定", "lock"}:
        return lock_credential(credential_id, body)
    return ActionResult(
        ok=False,
        message=f"动作「{action}」不属于共同授权凭据可执行范围",
        entry=None,
    )


# ---------------------------------------------------------------------------
# 命名兼容别名：joint / common / co-authorization 等常见资源名指向同一组
# 处理函数，保证不同接入方按各自命名习惯调用时行为完全一致。
# ---------------------------------------------------------------------------

for _alias_prefix in (
    "/joint-authorizations",
    "/joint-authorization-credentials",
    "/common-authorizations",
    "/co-authorizations",
):
    router.add_api_route(_alias_prefix, list_credentials, methods=["GET"])
    router.add_api_route(_alias_prefix, create_credential, methods=["POST"])
    router.add_api_route(
        f"{_alias_prefix}/{{credential_id}}", get_credential, methods=["GET"]
    )
    router.add_api_route(
        f"{_alias_prefix}/{{credential_id}}/confirm",
        confirm_consent, methods=["POST"],
    )
    router.add_api_route(
        f"{_alias_prefix}/{{credential_id}}/withdraw",
        withdraw_consent, methods=["POST"],
    )
    router.add_api_route(
        f"{_alias_prefix}/{{credential_id}}/lock",
        lock_credential, methods=["POST"],
    )

