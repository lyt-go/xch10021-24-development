"""排查案件、来源纠正回执与赤潮巡查之间的关联工具。

这里只处理编号解析、回执落库和受影响指派的查询，不做动作准入判断。
所有匹配都以排查案件的记录 id 为准，避免把另一片海域同名的来源编号一起改掉。
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.store import store

_CODE_PATTERN = r"^{prefix}-(\d+)$"
PENDING = "待核实"
VERIFIED = "已核实"
REJECTED = "已驳回"


def next_code(rows: list[dict[str, Any]], field: str, prefix: str) -> str:
    """按模块内已有编号生成下一个业务编号，例如 CORR-0002。"""
    pattern = re.compile(_CODE_PATTERN.format(prefix=re.escape(prefix)))
    used = [
        int(match.group(1))
        for row in rows
        if (match := pattern.match(str(row.get(field) or "")))
    ]
    return f"{prefix}-{max(used, default=0) + 1:04d}"


def resolve_case_id(value: Any) -> int | None:
    """兼容 1、「排查记录#1」「排查记录#1（北港）」这类排查案件写法。"""
    if isinstance(value, int):
        return value
    if isinstance(value, dict):
        return resolve_case_id(value.get("id"))
    text = str(value or "").strip()
    if not text:
        return None
    match = re.search(r"#\s*(\d+)", text)
    if match:
        return int(match.group(1))
    if text.isdigit():
        return int(text)
    match = re.search(r"(\d+)", text)
    return int(match.group(1)) if match else None


def case_ref(case_id: Any) -> str:
    return f"排查记录#{case_id}"


def find_case(value: Any) -> dict[str, Any] | None:
    case_id = resolve_case_id(value)
    if case_id is None:
        return None
    return store.find("pollution_source", case_id)


def find_receipt(value: Any) -> dict[str, Any] | None:
    """按回执编号或记录 id 找来源纠正回执。"""
    text = str(value or "").strip()
    if not text:
        return None
    for row in store.rows("source_correction"):
        if str(row.get("回执编号") or "") == text:
            return row
    if text.isdigit():
        return store.find("source_correction", int(text))
    match = re.search(r"CORR-(\d+)", text)
    if match:
        target = f"CORR-{int(match.group(1)):04d}"
        return next(
            (row for row in store.rows("source_correction")
             if str(row.get("回执编号") or "") == target),
            None,
        )
    return None


def pending_receipt(case_id: Any) -> dict[str, Any] | None:
    return next(
        (
            row for row in store.rows("source_correction")
            if resolve_case_id(row.get("排查案件")) == case_id
            and row.get("回执状态") == PENDING
        ),
        None,
    )


def pending_receipt_no(assignment: dict[str, Any]) -> str:
    """没有显式关联时，同一案件待核实回执就是领取时要关联的那张。"""
    receipt = pending_receipt(resolve_case_id(assignment.get("关联排查案件")))
    return str(receipt.get("回执编号") or "") if receipt is not None else ""


def verified_receipt(case_id: Any, old_source: str) -> dict[str, Any] | None:
    for receipt in store.rows("source_correction"):
        if resolve_case_id(receipt.get("排查案件")) != case_id:
            continue
        if receipt.get("回执状态") != VERIFIED:
            continue
        if str(receipt.get("原来源编号") or "").strip() == str(old_source or "").strip():
            return receipt
    return None


def build_receipt(
    case: dict[str, Any],
    values: dict[str, Any],
    *,
    remark: str | None = None,
) -> tuple[dict[str, Any] | None, list[str]]:
    """在已确认的排查案件上生成一张待核实的来源纠正回执。"""
    old_source = str(values.get("原来源编号") or case.get("疑似来源") or "").strip()
    new_source = str(values.get("更正后来源编号") or "").strip()
    problems: list[str] = []
    if not old_source:
        problems.append("缺少原来源编号")
    if not new_source:
        problems.append("缺少更正后来源编号")
    if problems:
        return None, problems
    if case.get("status") != "已确认":
        return None, [
            f"只有已确认的排查案件才能更正来源，"
            f"{case_ref(case['id'])} 当前为「{case.get('status')}」"
        ]
    if str(case.get("疑似来源") or "").strip() != old_source:
        return None, [
            f"{case_ref(case['id'])} 当前已确认来源为「{case.get('疑似来源')}」，"
            f"与原来源编号「{old_source}」不一致，未创建回执"
        ]
    if new_source == old_source:
        return None, [f"更正后来源编号不能与原来源编号相同（{old_source}）"]
    pending = pending_receipt(case["id"])
    if pending is not None:
        return None, [
            f"{case_ref(case['id'])} 已有待核实的来源纠正回执 "
            f"{pending.get('回执编号')}，请先核实或驳回"
        ]

    rows = store.rows("source_correction")
    receipt: dict[str, Any] = {
        "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
        "回执编号": next_code(rows, "回执编号", "CORR"),
        "排查案件": case_ref(case["id"]),
        # 内部关联只认案件 id，绝不按来源编号跨海域匹配。
        "source_entry_id": case["id"],
        "原来源编号": old_source,
        "更正后来源编号": new_source,
        # 引用样点取案件当时的快照，补填备注也不会改写它。
        "引用样点": str(case.get("引用样点") or ""),
        "更正依据": values.get("更正依据") or "",
        "更正人": values.get("更正人") or "",
        "更正日期": values.get("更正日期") or date.today().isoformat(),
        "回执状态": PENDING,
        "现场核对通知": "已通知现场巡查队",
        "关联领取编号": "",
        "实际核验地点": "",
        "待重查任务": "",
        "待重查指派": "",
        "备注说明": values.get("备注说明") or remark or "",
        "status": PENDING,
        "pending": True,
        "abnormal": False,
    }
    rows.append(receipt)
    return receipt, []


def create_receipt(
    case: dict[str, Any],
    values: dict[str, Any],
    *,
    remark: str | None = None,
) -> tuple[dict[str, Any] | None, list[str]]:
    with store.edit_many(["source_correction"]):
        return build_receipt(case, values, remark=remark)


def apply_correction(receipt: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
    """把已核实的更正写回同一排查案件，返回（案件, 是否真的改动了来源）。"""
    case_id = receipt.get("source_entry_id")
    case = store.find("pollution_source", int(case_id)) if case_id is not None else None
    if case is None:
        return None, False
    old_source = str(receipt.get("原来源编号") or "").strip()
    new_source = str(receipt.get("更正后来源编号") or "").strip()
    if not new_source or str(case.get("疑似来源") or "").strip() != old_source:
        return case, False
    case["疑似来源"] = new_source
    return case, True


def task_by_no(task_no: Any) -> dict[str, Any] | None:
    text = str(task_no or "").strip()
    return next(
        (row for row in store.rows("red_tide_task") if str(row.get("任务编号") or "") == text),
        None,
    )


def source_check_task(task_no: Any) -> dict[str, Any] | None:
    """来源核查任务只做现场核对，不属于受影响的原赤潮巡查任务。"""
    task = task_by_no(task_no)
    if task is not None and task.get("任务类型") == "来源核查":
        return task
    return None


def affected_assignments(
    case_id: Any,
    old_source: str,
    *,
    statuses: tuple[str, ...] = ("已领取",),
) -> list[dict[str, Any]]:
    """同一排查案件下、按旧来源领取且仍可退回的巡查指派。

    只按案件 id 和旧来源编号双重匹配；邻海区同名 S1 的已完成指派不会进来。
    """
    result: list[dict[str, Any]] = []
    for assignment in store.rows("red_tide_patrol"):
        if resolve_case_id(assignment.get("关联排查案件")) != case_id:
            continue
        if assignment.get("指派状态") not in statuses:
            continue
        if str(assignment.get("领取时来源编号") or "").strip() != str(old_source or "").strip():
            continue
        if source_check_task(assignment.get("关联任务")) is not None:
            continue
        result.append(assignment)
    return result


def affected_task_refs(case_id: Any, old_source: str) -> tuple[list[str], list[str]]:
    tasks: list[str] = []
    claims: list[str] = []
    for assignment in affected_assignments(case_id, old_source):
        task_no = str(assignment.get("关联任务") or "").strip()
        claim_no = str(assignment.get("领取编号") or "").strip()
        if task_no and task_no not in tasks:
            tasks.append(task_no)
        if claim_no and claim_no not in claims:
            claims.append(claim_no)
    return tasks, claims


def join_codes(current: Any, codes: list[str]) -> str:
    existing = [
        item for item in str(current or "").replace("、", ",").split(",") if item.strip()
    ]
    for code in codes:
        text = str(code or "").strip()
        if text and text not in existing:
            existing.append(text)
    return "、".join(existing)
