"""考核评估领域服务：确认考评后联动更新学徒状态，校验学徒已确认。

签章原件独立确认：线上确认回执未到时，主考可持带可验真章号和当场评分的
签收原件做「签收确认」；缺章或缺当场评分的考评不能借此补证。
已确认考评在关联申报定案前（评级窗口未结案）可「登记更正」，评分版本升版；
定案后更正不予采纳，定案回执沿用签发时的评分版本。
考评确认后把依据交回开了缺证凭据的原申报，解除待办并继续受理。
"""
from __future__ import annotations

from datetime import datetime
import re
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class AssessmentService(BaseModuleService):
    MODULE = "assessment"
    ENTITY = "考核记录"
    OPERATION_TERM = "确认考评"
    ACTION_HOLD = None
    LIST_FIELDS = ["考核项目", "参评学员", "评分结果", "章号", "考评日期", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["考核项目", "参评学员", "评分结果"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认考评": "已确认", "签收确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 校验参评学员是否存在且已确认
        apprentice_id = values.get("apprentice_id")
        aid: int | None = None
        if apprentice_id not in (None, ""):
            aid = int(apprentice_id)
            apprentice = store.find("apprentice", aid)
            if apprentice is None:
                return None, [f"参评学员ID {apprentice_id} 不存在"]
            if apprentice.get("status") != "已确认":
                return None, [f"参评学员 {apprentice.get('学员姓名', '')} 状态为 {apprentice.get('status', '')}，须先确认学徒"]
            # 自动填充学员姓名
            values["参评学员"] = apprentice.get("学员姓名", values.get("参评学员", ""))

        entry, missing = super()._create_entry(values)
        if entry is not None:
            if aid is not None:
                entry["apprentice_id"] = aid
            entry["confirm_source"] = None
            entry["score_version"] = 1
            entry["corrections"] = []
            entry["confirm_log"] = []
            # 依据评分结果推断通过结论，确认后方可作为申报依据
            entry["result"] = values.get("result") or self._infer_result(
                str(entry.get("评分结果") or ""), "pending")
        return entry, missing

    def run_action(self, entry_id: int, action: str, remark: str | None = None) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            entry, message = self._run_action(entry_id, action, remark)
            if entry is None:
                return None, message
            confirmed = entry.get("status") == "已确认" and action in ("确认考评", "签收确认")
        # 考评确认后，把依据交回开了缺证凭据的原申报并继续受理
        if confirmed:
            linked = self._push_basis_to_reviews(entry)
            if linked:
                message += f"；依据已交回{linked}笔原申报，缺证待办解除并继续受理"
        return entry, message

    def _run_action(self, entry_id: int, action: str, remark: str | None = None) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "登记更正":
            return self._register_correction(entry, remark)
        if action == "签收确认":
            return self._confirm_by_sealed_original(entry)
        if action == "确认考评":
            return self._confirm_by_online_receipt(entry)
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    # ---- 确认路径 ----

    def _confirm_by_online_receipt(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """线上确认回执到达：未确认则确认；已确认则补登在案，不重复确认。"""
        log = entry.setdefault("confirm_log", [])
        if entry.get("status") == "已确认":
            source = entry.get("confirm_source") or "线上回执"
            if "线上回执" not in log:
                log.append("线上回执")
            return entry, f"考评已确认（确认来源：{source}），线上回执补登在案，不重复确认"
        if entry.get("status") == "已撤回":
            return None, "已撤回的考评不能确认，不能作为定案依据"
        entry["confirm_source"] = "线上回执"
        if "线上回执" not in log:
            log.append("线上回执")
        return self._mark_confirmed(entry, "确认考评")

    def _confirm_by_sealed_original(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """主考持签章原件独立确认：须有可验真的章号和当场评分。"""
        if entry.get("status") == "已确认":
            source = entry.get("confirm_source") or "线上回执"
            return entry, f"考评已确认（确认来源：{source}），不重复确认"
        if entry.get("status") == "已撤回":
            return None, "已撤回的考评不能确认，不能作为定案依据"
        if not str(entry.get("章号") or "").strip():
            return None, "该考评缺少可验真的章号，签收原件不具备独立确认资格，请等待线上确认回执"
        score = str(entry.get("评分结果") or "").strip()
        if not score or score == "待评定":
            return None, "签收原件缺少当场评分，不能独立确认，请先补登评分"
        entry["confirm_source"] = "签章原件"
        entry.setdefault("confirm_log", []).append(f"签章原件:{entry['章号']}")
        return self._mark_confirmed(entry, "签收确认")

    def _mark_confirmed(self, entry: dict[str, Any], action: str) -> tuple[dict[str, Any], str]:
        # 确认时若尚无通过结论（如补登了当场评分），按评分结果重新推断
        if entry.get("result") not in ("pass", "fail"):
            entry["result"] = self._infer_result(str(entry.get("评分结果") or ""), "pending")
        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        return entry, f"{self.ENTITY}已{action}"

    # ---- 更正 ----

    def _register_correction(self, entry: dict[str, Any], remark: str | None) -> tuple[dict[str, Any] | None, str]:
        """复核员送来同场有效更正：评级窗口未结案时采纳并升评分版本。"""
        if entry.get("status") != "已确认":
            return None, "只有已确认的考评才能登记更正"
        finalized = [
            row for row in store.rows("review")
            if row.get("assessment_id") == entry.get("id") and row.get("status") == "已确认"
        ]
        if finalized:
            receipt = finalized[0].get("receipt") or {}
            version = receipt.get("评分版本", f"v{entry.get('score_version', 1)}")
            return None, f"关联申报已定案，评级窗口已结案，更正不予采纳；定案回执采用{version}评分"
        new_score = str(remark or "").strip()
        if not new_score:
            return None, "登记更正须附带更正后的当场评分"
        version = int(entry.get("score_version", 1)) + 1
        entry["score_version"] = version
        entry["评分结果"] = new_score
        result = self._infer_result(new_score, entry.get("result"))
        if result:
            entry["result"] = result
        entry.setdefault("corrections", []).append({
            "版本": f"v{version}",
            "评分结果": new_score,
            "时间": datetime.now().isoformat(timespec="seconds"),
        })
        return entry, f"已登记更正，评分版本升至v{version}；尚未定案的申报将采用该版评分"

    @staticmethod
    def _infer_result(score_text: str, current: Any) -> Any:
        if "不合格" in score_text:
            return "fail"
        match = re.search(r"(\d+(?:\.\d+)?)\s*分?", score_text)
        if match:
            return "pass" if float(match.group(1)) >= 60 else "fail"
        return current

    # ---- 依据交回原申报 ----

    def _push_basis_to_reviews(self, assessment: dict[str, Any]) -> int:
        """考评确认后，把依据交回开了缺证凭据的原申报：解除待办并继续受理。"""
        if assessment.get("result") != "pass":
            return 0
        apprentice_id = assessment.get("apprentice_id")
        if apprentice_id is None:
            return 0
        from app.services.review import ReviewService
        helper = ReviewService()
        linked = 0
        with store.edit("review"):
            for rev in store.cross_ref("review", "apprentice_id", apprentice_id):
                # 已定案/已撤回的申报不重复受理；只处理开了缺证凭据的草稿原案
                if rev.get("status") != "草稿" or not rev.get("deficiency"):
                    continue
                helper.finalize_with_assessment(rev, assessment)
                linked += 1
        return linked

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        base["passed"] = sum(1 for r in rows if r.get("result") == "pass")
        base["failed"] = sum(1 for r in rows if r.get("result") == "fail")
        base["sealed_confirmed"] = sum(1 for r in rows if r.get("confirm_source") == "签章原件")
        base["corrected"] = sum(1 for r in rows if r.get("corrections"))
        return base
