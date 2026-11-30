"""展览排期领域服务：确认展览前校验参展作品状态为已确认且作品已验证。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ExhibitionService(BaseModuleService):
    MODULE = "exhibition"
    ENTITY = "展项"
    OPERATION_TERM = "确认展览"
    ACTION_HOLD = None
    LIST_FIELDS = ["展览名称", "展期起止", "参展作品", "展出场馆", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["展览名称", "展期起止", "参展作品"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认展览": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 校验参展作品是否存在
        artifact_id = values.get("artifact_id")
        if artifact_id is not None:
            aid = int(artifact_id) if not isinstance(artifact_id, int) else artifact_id
            artifact = store.find("artifact", aid)
            if artifact is None:
                return None, [f"参展作品ID {artifact_id} 不存在"]
            # 自动填充参展作品字段
            values["参展作品"] = artifact.get("作品名称", values.get("参展作品", ""))

        return super()._create_entry(values)

    def _run_action(self, entry_id: int, action: str, remark: str | None = None) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        # 确认展览之前校验参展作品状态
        if action == "确认展览":
            artifact_id = entry.get("artifact_id")
            if artifact_id:
                artifact = store.find("artifact", artifact_id)
                if artifact is None:
                    return None, f"参展作品ID {artifact_id} 已不存在"
                if artifact.get("status") != "已确认":
                    return None, f"参展作品 {artifact.get('作品名称', '')} 状态为 {artifact.get('status', '')}，须先确认作品"
                if not artifact.get("artifact_status_verified"):
                    return None, f"参展作品 {artifact.get('作品名称', '')} 作品状态未验证，须先收录作品"
            entry["exhibition_status_verified"] = True

        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        base["with_artifact"] = sum(1 for r in rows if r.get("artifact_id"))
        return base