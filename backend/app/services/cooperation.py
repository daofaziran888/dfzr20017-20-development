"""合作交流领域服务：签订合作协议，关联文创产品和知识产权。

独家经营申请在通用协议流转之外，叠加「共同授权凭据」工作流：
- 登记时保留合作用途 / 授权地区 / 授权月份 / 关联产权等范围字段；
- ``受理申请`` 记录受理时间，作为同月竞争的受理先后依据；
- 通用动作 ``签订协议`` 对独家申请改走授权工作流：在同一事务内锁定并
  消费完整有效的共同授权凭据、保证同一用途地区月份的独家资格唯一、
  签成方进入销售准备，竞争方转入等候/重新约期处置。
普通合作协议（非独家）仍走基类标准状态流转，保持向后兼容。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.authorization import (
    EXCLUSIVE_TRUE,
    authorization_service,
    normalize_month,
    now_iso,
)
from app.store import store

# 独家申请需要随登记持久化、但不属于通用表格列的工作流字段。
EXCLUSIVE_FIELDS = [
    "是否独家", "合作用途", "授权地区", "授权月份",
    "产权id", "产权登记号", "授权凭据id", "受理时间",
    "独家流程状态", "独家资格状态", "经办核定结果", "经办核定人",
    "经办核定时间", "待签去向", "销售准备id",
]


class CooperationService(BaseModuleService):
    MODULE = "cooperation"
    ENTITY = "合作协议"
    OPERATION_TERM = "签订协议"
    ACTION_HOLD = None
    LIST_FIELDS = ["合作方", "合作内容", "签署日期", "协议期限", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["合作方", "合作内容", "签署日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"签订协议": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        content = values.get("合作内容", "")
        # 检查是否关联了已确认的文创产品
        products = [r for r in store.rows("product_dev")
                    if r.get("status") == "已确认"]
        matched = [p.get("产品名称", "") for p in products
                   if p.get("产品名称", "") in content]
        if not matched and products:
            values["备注说明"] = (values.get("备注说明", "") +
                                   "[提醒：合作内容未关联已确认的文创产品]").strip()

        # 归一化独家范围：带齐用途/地区/月份即视为独家经营申请。
        if values.get("授权月份"):
            values["授权月份"] = normalize_month(values["授权月份"])
        if not str(values.get("是否独家") or "").strip() and (
            values.get("合作用途") and values.get("授权地区") and values.get("授权月份")
        ):
            values["是否独家"] = "是"

        entry, missing = super()._create_entry(values)
        if entry is not None:
            for field in EXCLUSIVE_FIELDS:
                if field in values and values[field] not in (None, ""):
                    entry[field] = values[field]
            if str(entry.get("是否独家") or "").strip() in EXCLUSIVE_TRUE:
                entry["独家流程状态"] = entry.get("独家流程状态") or "草稿待受理"
                entry["独家资格状态"] = entry.get("独家资格状态") or "待受理"
        return entry, missing

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        # 独家申请的「签订协议」必须经过共同授权凭据锁定消费与范围唯一性校验，
        # 且凭据、协议、销售准备在同一事务内提交。
        if action == "签订协议":
            app = store.find(self.MODULE, entry_id)
            if app is not None and str(app.get("是否独家") or "").strip() in EXCLUSIVE_TRUE:
                return authorization_service.sign_application(entry_id)
        if action in {"受理申请", "受理"}:
            return self.accept_application(entry_id)
        return super().run_action(entry_id, action)

    def accept_application(
        self, entry_id: int, actor: str = "经办人",
    ) -> tuple[dict[str, Any] | None, str]:
        """受理独家经营申请，记录受理时间（同月竞争的受理先后依据）。"""
        with store.edit(self.MODULE):
            app = store.find(self.MODULE, entry_id)
            if app is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if str(app.get("是否独家") or "").strip() not in EXCLUSIVE_TRUE:
                return None, "该合作协议不是独家经营申请，无需受理登记"
            ts = now_iso()
            if not app.get("受理时间"):
                app["受理时间"] = ts
            app["受理经办人"] = actor
            if app.get("status") == "草稿":
                app["status"] = "待确认"
            app["pending"] = True
            app["独家流程状态"] = app.get("独家流程状态") or "已受理"
            app["独家资格状态"] = app.get("独家资格状态") or "待授权确认"
            return app, (
                f"独家合作申请已受理（合作方：{app.get('合作方')}，"
                f"范围：{app.get('合作用途')}／{app.get('授权地区')}／{app.get('授权月份')}，"
                f"受理时间 {app['受理时间']}）；请建立共同授权凭据并取得全体共有权利人确认"
            )
