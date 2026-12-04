"""知识产权领域服务：登记非遗知识产权，关联合作协议。

产权登记支持一项产权存在多位共有权利人：``共有权利人`` 可以是姓名列表，
也可以是顿号/逗号分隔的文本；规范后的清单持久保存在记录上，供共同授权
凭据按「所有仍有资格的共有权利人」逐人确认。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.authorization import parse_holder_names
from app.store import store


class RightsService(BaseModuleService):
    MODULE = "rights"
    ENTITY = "产权登记"
    OPERATION_TERM = "登记产权"
    ACTION_HOLD = None
    LIST_FIELDS = ["权利类型", "登记号", "权利人", "共有权利人", "保护期限",
                   "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["权利类型", "登记号", "权利人"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记产权": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 归一化共有权利人清单：显式清单优先，否则从单个「权利人」文本拆分。
        holders = parse_holder_names(values.get("共有权利人"), values.get("权利人"))
        if holders:
            values["共有权利人"] = holders
            # 「权利人」保留为可在通用表格/筛选中展示的规范文本。
            values["权利人"] = "、".join(holders)

        right_holder = values.get("权利人", "")
        if right_holder:
            # 检查权利人是否有确认的合作协议
            cooperation = [r for r in store.rows("cooperation")
                           if r.get("合作方") == right_holder and r.get("status") == "已确认"]
            if not cooperation:
                values["备注说明"] = (values.get("备注说明", "") +
                                       f"[提醒：权利人「{right_holder}」未在已确认合作协议中找到]").strip()
        entry, missing = super()._create_entry(values)
        if entry is not None and holders:
            # 结构化清单与资格视图随记录持久化，供共同授权凭据回查。
            entry["共有权利人"] = holders
            entry["权利人清单"] = [
                {"权利人": name, "资格": "有效"} for name in holders
            ]
        return entry, missing
