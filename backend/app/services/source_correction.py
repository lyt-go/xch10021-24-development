"""来源纠正回执：记录已确认来源的更正，并把现场核对和巡查任务串起来。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.linking import (
    PENDING,
    REJECTED,
    VERIFIED,
    affected_task_refs,
    apply_correction,
    build_receipt,
    case_ref,
    create_receipt,
    find_case,
    join_codes,
)
from app.store import store


class SourceCorrectionService(BaseModuleService):
    MODULE = "source_correction"
    ENTITY = "来源纠正回执"
    OPERATION_TERM = "发起来源更正"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "回执编号", "排查案件", "原来源编号", "更正后来源编号", "引用样点",
        "更正依据", "更正人", "更正日期", "回执状态", "现场核对通知",
        "关联领取编号", "实际核验地点", "待重查任务", "待重查指派", "备注说明",
    ]
    # 列表过滤栏可用的字段，和前端 filterFields 对齐。
    FILTER_FIELDS = ["回执编号", "排查案件", "原来源编号", "回执状态", "关联领取编号"]
    # 更正只作用于同一排查案件里已确认的来源，案件和原来源都必填。
    REQUIRED_FIELDS = ["排查案件", "原来源编号", "更正后来源编号"]
    STATUS_ORDER = [PENDING, VERIFIED, REJECTED]
    ACTION_RULES = {"核实更正": VERIFIED, "驳回更正": REJECTED}
    NEGATIVE_ACTIONS = []

    ACTION_ALIASES = {
        "确认更正": "核实更正",
        "核实来源更正": "核实更正",
        "确认来源更正": "核实更正",
        "驳回": "驳回更正",
        "驳回来源更正": "驳回更正",
        "补充备注": "补填备注",
        "补填说明": "补填备注",
    }

    # ---- 登记 ----
    def create_entry(
        self, values: dict[str, Any], *, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, list[str]]:
        case = find_case(values.get("排查案件"))
        if case is None:
            return None, [f"找不到排查案件：{values.get('排查案件') or '未填写'}"]
        return create_receipt(case, values, remark=remark)

    def create_error(self, problems: list[str]) -> str:
        return "；".join(problems)

    # ---- 动作 ----
    def run_action(
        self,
        entry_id: int,
        action: str,
        *,
        remark: str | None = None,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        action = self.ACTION_ALIASES.get(action, action)
        if action in ("核实更正", "驳回更正", "补填备注"):
            # 核实更正会同时写回排查案件并标记受影响指派，必须一个事务完成。
            with store.edit_many(
                ["source_correction", "pollution_source", "red_tide_patrol"]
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
        if action == "补填备注":
            # 弹窗里的备注说明优先，其次才是通用的操作说明。
            return self._append_remark(
                entry, str((values or {}).get("备注说明") or "") or remark
            )
        if action == "核实更正":
            return self._verify(entry, remark)
        if action == "驳回更正":
            return self._reject(entry, remark)
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

    def _verify(self, entry: dict[str, Any], remark: str | None) -> tuple[dict[str, Any] | None, str]:
        if entry.get("回执状态") != PENDING:
            return None, f"回执 {entry.get('回执编号')} 当前为「{entry.get('回执状态')}」，不能再次核实"
        case = find_case(entry.get("排查案件"))
        if case is None:
            return None, "排查案件不存在或已归档，无法核实更正"
        if case.get("status") != "已确认":
            return None, f"排查案件当前为「{case.get('status')}」，更正只作用于已确认的来源"
        if str(case.get("疑似来源") or "").strip() != str(entry.get("原来源编号") or "").strip():
            return None, (
                f"排查案件当前来源为「{case.get('疑似来源')}」，与原来源编号"
                f"「{entry.get('原来源编号')}」不一致，未写回更正"
            )
        case, changed = apply_correction(entry)
        if not changed:
            return None, "排查案件来源已变化，本次更正未写回，请重新发起更正"

        entry["回执状态"] = VERIFIED
        entry["status"] = VERIFIED
        entry["pending"] = False
        entry["abnormal"] = False
        if remark:
            self._append_remark(entry, remark)
        tasks, claims = affected_task_refs(case["id"], str(entry.get("原来源编号") or ""))
        entry["待重查任务"] = join_codes(entry.get("待重查任务"), tasks)
        entry["待重查指派"] = join_codes(entry.get("待重查指派"), claims)
        message = (
            f"来源更正已核实：{case_ref(case['id'])} 疑似来源 "
            f"{entry.get('原来源编号')} → {entry.get('更正后来源编号')}；"
            f"引用样点 {entry.get('引用样点') or '—'} 保持不变"
        )
        if tasks:
            message += f"；需重新确认的巡查任务：{'、'.join(tasks)}"
        return entry, message

    def _reject(self, entry: dict[str, Any], remark: str | None) -> tuple[dict[str, Any] | None, str]:
        if entry.get("回执状态") != PENDING:
            return None, f"回执 {entry.get('回执编号')} 当前为「{entry.get('回执状态')}」，不能驳回"
        entry["回执状态"] = REJECTED
        entry["status"] = REJECTED
        entry["pending"] = False
        if remark:
            self._append_remark(entry, remark)
        return entry, f"来源更正已驳回，排查案件来源保持「{entry.get('原来源编号')}」不变"

    def _append_remark(
        self, entry: dict[str, Any], remark: str | None
    ) -> tuple[dict[str, Any] | None, str]:
        text = str(remark or "").strip()
        if not text:
            return None, "补填备注需要填写说明内容"
        current = str(entry.get("备注说明") or "").strip()
        entry["备注说明"] = f"{current}；{text}" if current else text
        # 只追加说明：引用样点、来源编号和回执状态都不动。
        return entry, f"备注已补填，引用样点 {entry.get('引用样点') or '—'} 未被替换"
