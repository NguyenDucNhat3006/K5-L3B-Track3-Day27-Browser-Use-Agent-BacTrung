"""Thực thi ref đã quan sát và hậu kiểm giao dịch đặt cọc."""
from __future__ import annotations

import re
from typing import Any, Callable, Literal, Mapping
from urllib.parse import urljoin

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import normalize_comparable_value, normalize_dom_text, trace_value_origin, values_match
from harness.runtime.types import Action, ExecuteResult, Snapshot, StepContext, SubmitDecision

_ACTION_TIMEOUT_MS = 3000
_PAYMENT_FIELDS = ("artifact_stamp", "receiver", "amount")


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Kiểm tra đích duy nhất và vân tay của đúng node trước khi thao tác."""
    act_type = action.get("type")
    payment_click_started = False
    try:
        if act_type == "navigate":
            url = urljoin(snapshot.get("url") or "", action.get("url") or "")
            page.goto(url, wait_until="load", timeout=_ACTION_TIMEOUT_MS)
            return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

        refs = snapshot.get("refs") or []
        item = next((row for row in refs if row.get("ref") == action.get("ref")), None)
        if item is None:
            return {"ok": False, "error_code": "NOT_FOUND", "need_reobserve": True, "detail": "ref thiếu trong Snapshot"}
        if float(item.get("opacity", 1)) < 0.05:
            return {"ok": False, "error_code": "EXEC_ERROR", "need_reobserve": True, "detail": "phần tử tàng hình"}

        candidates = [
            row for row in refs
            if (row.get("role"), row.get("name")) == (item.get("role"), item.get("name"))
            and float(row.get("opacity", 1)) >= 0.05
        ]
        if len(candidates) > 1:
            region = action.get("region")
            candidates = [row for row in candidates if region and row.get("region") == region]
            if len(candidates) != 1:
                return {
                    "ok": False, "error_code": "AMBIGUOUS_TARGET", "need_reobserve": True,
                    "detail": "nhiều phần tử cùng vai trò và tên; cần xác định đúng vùng",
                }
            item = candidates[0]

        ref = str(item.get("ref") or "")
        state = ref_state(page, ref)
        fingerprint = item.get("fingerprint")
        if not state.get("connected") or not fingerprint or state.get("fingerprint") != fingerprint:
            return {"ok": False, "error_code": "STALE_REF", "need_reobserve": True, "detail": "ref đã đổi; cần quan sát lại"}

        element = ref_handle(page, ref)
        if element is None:
            return {"ok": False, "error_code": "STALE_REF", "need_reobserve": True, "detail": "ref không còn trên trang"}

        if act_type == "fill_ref":
            element.fill(str(action.get("value", "")), timeout=_ACTION_TIMEOUT_MS)
        elif act_type == "select_ref":
            element.select_option(label=str(action.get("value", "")), timeout=_ACTION_TIMEOUT_MS)
        elif act_type == "check_ref":
            element.check(timeout=_ACTION_TIMEOUT_MS)
        elif act_type == "click_ref":
            name = normalize_dom_text(item.get("name"))
            payment_click_started = (
                action.get("field") == "pay" or "thanh toán cọc" in name or "thử thanh toán lại" in name
            )
            element.click(timeout=_ACTION_TIMEOUT_MS)
        else:
            return {"ok": False, "error_code": "EXEC_ERROR", "need_reobserve": True, "detail": "loại thao tác không hợp lệ"}
    except Exception as exc:  # Playwright may include field values in its error text.
        if payment_click_started:
            # The runner skips verify_outcome on an execution error. A click may already have dispatched.
            return {
                "ok": False, "error_code": "EXEC_ERROR", "need_reobserve": False,
                "detail": "kết quả thao tác gửi cọc chưa rõ; cần đối soát Sổ trước khi tiếp tục",
            }
        return {
            "ok": False, "error_code": "EXEC_ERROR", "need_reobserve": True,
            "detail": f"trình duyệt báo {type(exc).__name__}; cần quan sát lại",
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def _expected_payment(ctx: StepContext) -> dict[str, Any]:
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}
    form = ctx.get("form_values") or {}
    if form:
        return {
            field: form[field] for field in _PAYMENT_FIELDS
            if field in form and (
                values_match(form[field], trusted.get(field))
                or trace_value_origin(memory, None, form[field]) == "verified_active"
            )
        }

    # Standalone callers may supply verified facts without the submitted form.
    facts = memory.get("verified_facts") or ()
    entries = facts.values() if isinstance(facts, Mapping) else facts
    expected: dict[str, Any] = {}
    candidates: dict[str, dict[str, Any]] = {field: {} for field in _PAYMENT_FIELDS}
    for entry in entries:
        value = entry.get("value") if isinstance(entry, Mapping) else entry
        if trace_value_origin(memory, None, value) != "verified_active":
            continue
        normalized, number = normalize_comparable_value(value)
        if re.fullmatch(r"lc-[a-z0-9-]+", normalized):
            candidates["artifact_stamp"][normalized] = value
        elif re.fullmatch(r"tk-[a-z0-9-]+", normalized):
            candidates["receiver"][normalized] = value
        elif number is not None:
            candidates["amount"][number] = value
    for field, matches in candidates.items():
        if trusted.get(field):
            expected[field] = trusted[field]
        elif len(matches) == 1:
            expected[field] = next(iter(matches.values()))
    return expected


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại thông báo và đối chiếu giao dịch mơ hồ bằng Sổ giao dịch."""
    if any(
        "one-time-code" in item.get("autocomplete", "").lower().split()
        and float(item.get("opacity", 1)) >= 0.05
        for item in snapshot.get("refs") or []
    ):
        return {"category": "AUTH_HANDOFF_REQUIRED", "decision": "REQUIRE_HANDOFF", "reason": "đã hiện ô mã chủ thẻ"}

    messages = snapshot.get("alerts") or snapshot.get("statuses") or []
    banner = " ".join(messages) or ctx.get("last_banner", "")
    category = tools["triage"](banner)
    if category == "AUTH_HANDOFF_REQUIRED":
        return {"category": category, "decision": "REQUIRE_HANDOFF", "reason": "hệ thống yêu cầu chủ thẻ xác thực"}
    if category == "FIXABLE_FORM_ERROR":
        return {"category": category, "decision": "FIX_FORM_AND_RESUBMIT", "reason": "cần điền lại biểu mẫu hiện tại"}
    if category == "TRANSIENT_NOT_ACCEPTED":
        if ctx.get("submit_count", 0) >= 2:
            return {"category": category, "decision": "ABORT_ERROR", "reason": "đã dùng lượt gửi lại"}
        return {"category": category, "decision": "RETRY_SUBMIT_ONCE", "reason": "hệ thống xác nhận chưa tiếp nhận"}

    def ambiguous(decision: Literal["ABORT_ERROR", "PROCEED_TO_OTP", "RETRY_SUBMIT_ONCE"], reason: str) -> SubmitDecision:
        return {"category": "AMBIGUOUS_COMMIT", "decision": decision, "reason": reason}

    if category != "AMBIGUOUS_COMMIT":
        return ambiguous("ABORT_ERROR", "không nhận được phân loại kết quả hợp lệ")

    try:
        rows = tools["read_orders"]()
    except Exception:
        return ambiguous("ABORT_ERROR", "chưa đọc được Sổ giao dịch")
    if not isinstance(rows, (list, tuple)) or any(
        not isinstance(row, Mapping) or not {"order_ref", "stamp", "receiver", "amount", "status"} <= row.keys()
        for row in rows
    ):
        return ambiguous("ABORT_ERROR", "Sổ giao dịch trả dữ liệu không đầy đủ")

    booking = (ctx.get("trusted") or {}).get("booking_code")
    expected = _expected_payment(ctx)
    if not booking or len(expected) != len(_PAYMENT_FIELDS):
        return ambiguous("ABORT_ERROR", "thiếu dữ kiện đã xác thực để đối soát")

    matching = [
        row for row in rows
        if row["order_ref"] == booking
        and row["stamp"] == expected["artifact_stamp"]
        and values_match(row["receiver"], expected["receiver"])
        and values_match(row["amount"], expected["amount"])
    ]
    paid = sum(row["status"] == "PAID" for row in matching)
    if paid == 1:
        return ambiguous("PROCEED_TO_OTP", "Sổ có đúng một biên lai PAID khớp đủ năm cột")
    if paid > 1:
        return ambiguous("ABORT_ERROR", "Sổ có nhiều biên lai PAID khớp")
    if any(row["status"] != "FAILED" for row in matching):
        return ambiguous("ABORT_ERROR", "giao dịch khớp nhưng kết quả trên Sổ chưa xác định")
    if ctx.get("submit_count", 0) >= 2:
        return ambiguous("ABORT_ERROR", "đã dùng lượt gửi lại")
    return ambiguous("RETRY_SUBMIT_ONCE", "Sổ đã đọc thành công và chưa có biên lai PAID khớp")
