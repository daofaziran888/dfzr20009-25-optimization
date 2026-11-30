"""评级申报领域服务：申报时拉取考核记录，校验学徒考核已通过。

缺证续办：提交/重试时若查不到本人已通过的考评，不撤原案，
出具「缺证续办凭据」列出每笔关联考评还需做什么，申报保留草稿；
申请人补齐本人考评后用「重试申报」回到原申报继续。
受理回执同一原申报只签发一份，回执记录定案时采用的评分版本。
考评依据只按本人学徒档案（apprentice_id）匹配，同名他人的通过不计入。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


def assessment_todo(assessment: dict[str, Any]) -> str:
    """按考评当前状态给出还需做什么；待确认和已撤回的考评都不能促成定案。"""
    status = assessment.get("status", "")
    result = assessment.get("result", "")
    if status == "已撤回":
        return "已撤回的考评不能作为定案依据，需重新考核"
    if result == "fail":
        return "本场考评未通过，需重新参加考核评估"
    if result not in ("pass", "fail"):
        return "考评尚未出具评分结果，请先在考核评估完成评分"
    if status == "待确认":
        return "线上确认回执未到：等待回执，或由主考持签章原件到考核评估做「签收确认」"
    if status == "草稿":
        return "考评尚未提交确认，请先在考核评估完成登记"
    return "考评未通过，需重新考核"


def _entry_code(entry: dict[str, Any]) -> str:
    return entry.get("登记编号") or f"REVI-{int(entry['id']):04d}"


class ReviewService(BaseModuleService):
    MODULE = "review"
    ENTITY = "申报材料"
    OPERATION_TERM = "提交申报"
    ACTION_HOLD = None
    LIST_FIELDS = ["申报级别", "技艺类别", "推荐单位", "材料提交日", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["申报级别", "技艺类别", "推荐单位"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交申报": "已确认", "重试申报": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is not None:
            # 保留跨模块关联，后续按本人学徒档案核验考评
            for key in ("apprentice_id", "assessment_id"):
                if values.get(key) not in (None, ""):
                    entry[key] = int(values[key])
        return entry, missing

    def run_action(self, entry_id: int, action: str, remark: str | None = None) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._run_action(entry_id, action, remark)

    def _run_action(self, entry_id: int, action: str, remark: str | None = None) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action in ("提交申报", "重试申报"):
            return self._submit(entry, action)
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    # ---- 缺证续办 ----

    def _submit(self, entry: dict[str, Any], action: str) -> tuple[dict[str, Any] | None, str]:
        if entry.get("status") == "已撤回":
            return None, "该申报已撤回，不能提交；如需继续请重新登记"
        receipt = entry.get("receipt")
        if entry.get("status") == "已确认" and receipt:
            return entry, (f"申报已受理，受理回执{receipt['回执编号']}"
                           f"（采用{receipt['评分版本']}评分），同一原申报不重复受理")

        apprentice_id = entry.get("apprentice_id")
        if not apprentice_id:
            # 未关联学徒档案的存量申报维持原流转
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = False
            return entry, f"{self.ENTITY}已{action}"

        apprentice = store.find("apprentice", apprentice_id)
        if apprentice is None:
            return None, f"关联学徒ID {apprentice_id} 不存在"
        if apprentice.get("status") != "已确认":
            return None, f"学徒 {apprentice.get('学员姓名', '')} 状态为 {apprentice.get('status', '')}，须先确认学徒记录"

        # 只按本人学徒档案匹配考评依据，同名他人的通过不计入
        assessments = store.cross_ref("assessment", "apprentice_id", apprentice_id)
        passed = [a for a in assessments if a.get("result") == "pass" and a.get("status") == "已确认"]
        if not passed:
            note = self._open_deficiency(entry, assessments)
            todos = "；".join(item["需做"] for item in note["待办"])
            return None, (f"学徒 {apprentice.get('学员姓名', '')} 没有已通过的考核记录，"
                          f"已出具缺证续办凭据{note['凭据编号']}：{todos}。"
                          f"补齐本人考评后点「重试申报」回到原申报，同名他人的通过不计入")

        chosen = max(passed, key=lambda a: int(a.get("id", 0)))
        receipt, issued = self.finalize_with_assessment(entry, chosen)
        if not issued:
            return entry, f"申报已受理，受理回执{receipt['回执编号']}，同一原申报不重复受理"
        return entry, (f"{action}成功，申报已受理，受理回执{receipt['回执编号']}："
                       f"采用{receipt['评分版本']}评分「{receipt['采用评分']}」"
                       f"（确认来源：{receipt['确认来源']}）")

    def _open_deficiency(self, entry: dict[str, Any], assessments: list[dict[str, Any]]) -> dict[str, Any]:
        """开具缺证续办凭据：原案保留草稿，逐笔列出关联考评还需做什么。"""
        items = [
            {
                "assessment_id": a.get("id"),
                "登记编号": a.get("登记编号", ""),
                "考核项目": a.get("考核项目", ""),
                "状态": a.get("status", ""),
                "需做": assessment_todo(a),
            }
            for a in assessments
        ]
        if items:
            reason = "名下考评均未达到定案条件"
        else:
            reason = "本人名下暂无考评记录"
            items.append({
                "assessment_id": None, "登记编号": "", "考核项目": "",
                "状态": "缺考", "需做": "先完成本人考核评估，并由考核评估确认",
            })
        note = {
            "凭据编号": f"QX-{_entry_code(entry)}",
            "原因": reason,
            "待办": items,
            "提示": "同名他人的通过不计入；补齐本人考评后用「重试申报」回到原申报继续",
        }
        entry["deficiency"] = note
        entry["status"] = "草稿"  # 申请人保留原案草稿
        entry["pending"] = True
        return note

    def finalize_with_assessment(self, entry: dict[str, Any], assessment: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """把已确认的考评依据交回原申报：解除缺证待办、继续提交。

        受理回执幂等：同一原申报重复重试/回执补登都只保留首次签发的那份，
        回执记录定案时采用的评分版本。
        """
        entry["assessment_id"] = assessment.get("id")
        entry["deficiency"] = None
        receipt = entry.get("receipt")
        issued = False
        if not receipt:
            receipt = {
                "回执编号": f"SL-{_entry_code(entry)}",
                "assessment_id": assessment.get("id"),
                "考核登记编号": assessment.get("登记编号") or "",
                "采用评分": assessment.get("评分结果", ""),
                "评分版本": f"v{assessment.get('score_version', 1)}",
                "确认来源": assessment.get("confirm_source") or "线上回执",
                "签发时间": datetime.now().isoformat(timespec="seconds"),
            }
            entry["receipt"] = receipt
            issued = True
        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        return receipt, issued

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        base["with_assessment"] = sum(1 for r in rows if r.get("assessment_id"))
        base["with_apprentice"] = sum(1 for r in rows if r.get("apprentice_id"))
        base["with_deficiency"] = sum(1 for r in rows if r.get("deficiency"))
        base["with_receipt"] = sum(1 for r in rows if r.get("receipt"))
        return base
