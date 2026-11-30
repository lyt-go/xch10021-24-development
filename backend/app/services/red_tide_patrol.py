"""赤潮巡查指派：领取时把实际核验地点挂到领取编号，现场同步后保留当时样点。"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.services.linking import (
    VERIFIED,
    case_ref,
    find_case,
    find_receipt,
    join_codes,
    pending_receipt_no,
    resolve_case_id,
    verified_receipt,
)
from app.store import store


class RedTidePatrolService(BaseModuleService):
    MODULE = "red_tide_patrol"
    ENTITY = "赤潮巡查指派"
    OPERATION_TERM = "领取指派"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "领取编号", "关联任务", "关联排查案件", "影响海域", "领取时来源编号",
        "关联回执编号", "实际核验地点", "领取人", "领取时间", "现场核实结果",
        "当时样点", "指派状态", "备注说明",
    ]
    FILTER_FIELDS = ["领取编号", "关联排查案件", "领取时来源编号", "指派状态", "关联回执编号"]
    REQUIRED_FIELDS = ["领取编号", "关联任务"]
    STATUS_ORDER = ["待领取", "已领取", "已完成", "退回重查"]
    # 同步结果只回填现场核实内容，指派仍是已领取；确认完成才进入已完成。
    ACTION_RULES = {"领取指派": "已领取", "同步结果": "已领取", "确认完成": "已完成"}
    NEGATIVE_ACTIONS = []

    ACTION_ALIASES = {
        "领取": "领取指派",
        "领取任务": "领取指派",
        "领取回执": "领取指派",
        "现场同步": "同步结果",
        "同步现场结果": "同步结果",
        "完成": "确认完成",
        "确认巡查完成": "确认完成",
        "退回": "退回重查",
        "退回复查": "退回重查",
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
        if action in ("领取指派", "同步结果", "确认完成", "退回重查"):
            with store.edit_many(
                ["red_tide_patrol", "source_correction", "pollution_source", "red_tide_task"]
            ):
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
        values = values or {}
        if action == "领取指派":
            return self._claim(entry, values)
        if action == "同步结果":
            return self._sync(entry, values)
        if action == "确认完成":
            return self._complete(entry, values)
        if action == "退回重查":
            return self._return_for_recheck(entry, values)
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

    def _claim(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        if entry.get("指派状态") not in ("待领取", "退回重查"):
            return None, (
                f"指派 {entry.get('领取编号')} 当前为「{entry.get('指派状态')}」，不能领取"
            )
        location = str(
            values.get("实际核验地点") or values.get("核验地点") or ""
        ).strip()
        if not location:
            return None, "领取指派需要填写实际核验地点"

        claim_source = str(
            values.get("领取时来源编号") or entry.get("领取时来源编号") or ""
        ).strip()
        receipt = None
        receipt_no = str(
            values.get("关联回执编号") or entry.get("关联回执编号")
            or (pending_receipt_no(entry) or "")
        ).strip()
        if receipt_no:
            receipt = find_receipt(receipt_no)
            if receipt is None:
                return None, f"来源纠正回执 {receipt_no} 不存在"
            if resolve_case_id(receipt.get("排查案件")) != resolve_case_id(entry.get("关联排查案件")):
                return None, "回执与巡查指派不属于同一排查案件，不能关联"
            corrected = str(receipt.get("更正后来源编号") or "").strip()
            if receipt.get("回执状态") != VERIFIED and claim_source == corrected:
                return None, (
                    f"来源更正 {receipt.get('回执编号')} 尚未核实，"
                    "不能作为赤潮现场的新排查依据"
                )

        entry["实际核验地点"] = location
        entry["领取人"] = values.get("领取人") or entry.get("领取人") or "巡查队"
        entry["领取时间"] = values.get("领取时间") or date.today().isoformat()
        if claim_source:
            entry["领取时来源编号"] = claim_source
        entry["指派状态"] = "已领取"
        entry["status"] = "已领取"
        entry["pending"] = False
        entry["abnormal"] = False

        if receipt is not None:
            # 回执的领取编号与实地核查地点随领取同步写入。
            receipt["关联领取编号"] = entry.get("领取编号")
            receipt["实际核验地点"] = location
            entry["关联回执编号"] = receipt.get("回执编号")
            if receipt.get("回执状态") == VERIFIED and str(
                receipt.get("更正后来源编号") or ""
            ).strip() != claim_source:
                note = (
                    f"按更正后来源 {receipt.get('更正后来源编号')} 重新领取"
                    f"（原领取时来源 {claim_source or '—'}，回执 {receipt.get('回执编号')} 已核实）"
                )
                entry["备注说明"] = (
                    f"{entry.get('备注说明')}；{note}"
                    if entry.get("备注说明") else note
                )
        return entry, (
            f"巡查指派 {entry.get('领取编号')} 已领取，实际核验地点：{location}"
        )

    def _sync(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        if entry.get("指派状态") != "已领取":
            return None, (
                f"指派 {entry.get('领取编号')} 当前为「{entry.get('指派状态')}」，"
                "没有可同步的领取结果"
            )
        result = str(
            values.get("现场核实结果") or values.get("核实结果")
            or values.get("remark") or ""
        ).strip()
        if not result:
            return None, "同步结果需要填写现场核实结果"
        entry["现场核实结果"] = result
        entry["status"] = "已领取"
        entry["pending"] = False
        entry["abnormal"] = False
        return entry, (
            f"巡查指派 {entry.get('领取编号')} 现场结果已同步，"
            f"实际核验地点 {entry.get('实际核验地点') or '—'}；确认完成后留存当时样点"
        )

    def _complete(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        if entry.get("指派状态") != "已领取":
            return None, (
                f"指派 {entry.get('领取编号')} 当前为「{entry.get('指派状态')}」，"
                "不能确认完成"
            )
        entry["指派状态"] = "已完成"
        entry["status"] = "已完成"
        entry["pending"] = False
        entry["abnormal"] = False
        # 完成时冻结当时样点，之后的来源更正或补填备注都不会改写这份快照。
        if not entry.get("当时样点"):
            case = find_case(entry.get("关联排查案件"))
            if case is not None:
                entry["当时样点"] = str(case.get("引用样点") or "")
        return entry, (
            f"巡查指派 {entry.get('领取编号')} 已完成；"
            f"当时样点 {entry.get('当时样点') or '—'} 已留存，后续仍可查询"
        )

    def _return_for_recheck(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        if entry.get("指派状态") == "已完成":
            return None, (
                f"指派 {entry.get('领取编号')} 已完成，完成时样点 "
                f"{entry.get('当时样点') or '—'} 仍可查询，不退回待办"
            )
        if entry.get("指派状态") == "退回重查":
            return None, f"指派 {entry.get('领取编号')} 已经在退回重查中"
        if entry.get("指派状态") != "已领取":
            return None, (
                f"指派 {entry.get('领取编号')} 当前为「{entry.get('指派状态')}」，"
                "没有可退回的已领取指派"
            )
        case_id = resolve_case_id(entry.get("关联排查案件"))
        if case_id is None:
            return None, "巡查指派没有关联有效的排查案件"
        old_source = str(entry.get("领取时来源编号") or "").strip()
        receipt = verified_receipt(case_id, old_source)
        if receipt is None:
            return None, (
                f"排查案件 {case_ref(case_id)} 没有已核实的来源更正，"
                "指派不需要退回重查"
            )
        entry["指派状态"] = "退回重查"
        entry["status"] = "退回重查"
        entry["pending"] = True
        entry["关联回执编号"] = receipt.get("回执编号")
        note = f"因来源 {old_source} 更正为 {receipt.get('更正后来源编号')}，退回重查"
        entry["备注说明"] = (
            f"{entry.get('备注说明')}；{note}" if entry.get("备注说明") else note
        )
        receipt["待重查指派"] = join_codes(
            receipt.get("待重查指派"), [entry.get("领取编号")]
        )
        return entry, (
            f"巡查指派 {entry.get('领取编号')} 已退回重查，"
            f"新来源 {receipt.get('更正后来源编号')} 已通过回执核实"
        )
