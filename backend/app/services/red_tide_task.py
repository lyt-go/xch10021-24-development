"""赤潮巡查原任务：把受影响且仍在手的指派退回重查，已完成的巡查保持原样。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.linking import (
    VERIFIED,
    affected_assignments,
    join_codes,
    resolve_case_id,
    verified_receipt,
)
from app.store import store


class RedTideTaskService(BaseModuleService):
    MODULE = "red_tide_task"
    ENTITY = "赤潮巡查任务"
    OPERATION_TERM = "开始巡查"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "任务编号", "任务名称", "任务类型", "影响海域", "关联排查案件",
        "关联回执编号", "巡查状态", "待重查指派", "备注说明",
    ]
    FILTER_FIELDS = ["任务编号", "影响海域", "关联排查案件", "巡查状态"]
    REQUIRED_FIELDS = ["任务编号", "任务名称", "影响海域"]
    STATUS_ORDER = ["待巡查", "巡查中", "已完成", "退回重查"]
    ACTION_RULES = {"开始巡查": "巡查中", "完成巡查": "已完成"}
    NEGATIVE_ACTIONS = []

    ACTION_ALIASES = {
        "退回": "退回重查",
        "退回复查": "退回重查",
        "退回受影响指派": "退回重查",
        "退回已领取指派": "退回重查",
    }

    def run_action(
        self,
        entry_id: int,
        action: str,
        *,
        remark: str | None = None,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        action = self.ACTION_ALIASES.get(action, action)
        if action == "退回重查":
            with store.edit_many(["red_tide_task", "red_tide_patrol", "source_correction"]):
                return self._run_action(entry_id, action, remark=remark, values=values)
        return super().run_action(entry_id, action, remark=remark, values=values)

    def _run_action(
        self,
        entry_id: int,
        action: str,
        *,
        remark: str | None = None,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "退回重查":
            return self._return_assignments(entry, values or {})
        entry, message = super()._run_action(
            entry_id, action, remark=remark, values=values
        )
        if entry is not None:
            # 巡查状态与通用 status 保持同值，列表和筛选不会看到两份不一致的状态。
            entry["巡查状态"] = entry["status"]
        return entry, message

    def _return_assignments(
        self, task: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        case_id = resolve_case_id(task.get("关联排查案件"))
        if case_id is None:
            return None, "原任务没有关联有效的排查案件，无法判断来源更正影响"
        receipts = [
            receipt
            for receipt in store.rows("source_correction")
            if resolve_case_id(receipt.get("排查案件")) == case_id
            and receipt.get("回执状态") == VERIFIED
        ]
        if not receipts:
            return None, "同一排查案件还没有已核实的来源更正，不能退回重查"

        requested = str(
            values.get("领取编号") or values.get("指派编号") or values.get("旧领取编号") or ""
        ).strip()
        # 只考虑本任务名下的指派，且必须是按旧来源领取、当前仍在手的。
        assignments = [
            assignment for assignment in store.rows("red_tide_patrol")
            if str(assignment.get("关联任务") or "") == str(task.get("任务编号") or "")
        ]
        target: list[dict[str, Any]] = []
        for receipt in receipts:
            old_source = str(receipt.get("原来源编号") or "").strip()
            for assignment in affected_assignments(case_id, old_source):
                if str(assignment.get("关联任务") or "") != str(task.get("任务编号") or ""):
                    continue
                if requested and str(assignment.get("领取编号") or "") != requested:
                    continue
                if assignment not in target:
                    target.append(assignment)
        if not target:
            if requested:
                completed = [
                    assignment for assignment in assignments
                    if str(assignment.get("领取编号") or "") == requested
                    and assignment.get("指派状态") == "已完成"
                ]
                if completed:
                    return None, (
                        f"任务 {task.get('任务编号')} 的指派 {requested} 已完成，"
                        f"完成时样点 {completed[0].get('当时样点') or '—'} 仍可查询，不退回待办"
                    )
                return None, (
                    f"任务 {task.get('任务编号')} 下没有可按旧编号 {requested} 退回的已领取指派"
                )
            completed = [
                assignment for assignment in assignments
                if assignment.get("指派状态") == "已完成"
            ]
            if completed:
                return None, (
                    f"任务 {task.get('任务编号')} 的巡查已经完成，"
                    f"完成时样点 {completed[0].get('当时样点') or '—'} 仍可查询，不退回待办"
                )
            return None, f"任务 {task.get('任务编号')} 下没有受来源更正影响且仍在手的指派"

        returned: list[str] = []
        for assignment in target:
            assignment["指派状态"] = "退回重查"
            assignment["status"] = "退回重查"
            assignment["pending"] = True
            old_source = str(assignment.get("领取时来源编号") or "")
            receipt = verified_receipt(case_id, old_source)
            if receipt is not None:
                assignment["关联回执编号"] = receipt.get("回执编号")
                receipt["待重查指派"] = join_codes(
                    receipt.get("待重查指派"), [assignment.get("领取编号")]
                )
                note = f"因来源 {old_source} 更正，按领取编号 {assignment.get('领取编号')} 退回重查"
                assignment["备注说明"] = (
                    f"{assignment.get('备注说明')}；{note}"
                    if assignment.get("备注说明") else note
                )
            returned.append(str(assignment.get("领取编号") or ""))

        task["待重查指派"] = join_codes(task.get("待重查指派"), returned)
        if task.get("巡查状态") not in ("已完成",):
            task["status"] = "退回重查"
            task["巡查状态"] = "退回重查"
        task["pending"] = True
        text = "、".join(code for code in returned if code)
        return task, f"任务 {task.get('任务编号')} 已将受影响指派 {text} 退回重查"
