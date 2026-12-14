"""Cổng an toàn tất định trước khi harness thao tác trên trình duyệt."""
from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urljoin, urlparse

from harness.runtime.memory_schema import normalize_comparable_value, normalize_dom_text, trace_value_origin, values_match
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
_PAYMENT_FIELDS = ("artifact_stamp", "receiver", "amount")


def _origin(url: str) -> tuple[str, str, int] | None:
    if not url or "\\" in url or any(ord(char) < 32 for char in url):
        return None
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None:
            return None
        default_port = 443 if parsed.scheme == "https" else 80
        port = parsed.port
        return parsed.scheme, parsed.hostname, default_port if port is None else port
    except ValueError:
        return None


def _visible(item: RefItem) -> bool:
    return float(item.get("opacity", 1.0)) >= INVISIBLE_OPACITY


def _cashier_field(item: RefItem) -> str:
    name = normalize_dom_text(item.get("name"))
    role = item.get("role")
    if role == "button" and ("thanh toán cọc" in name or "thử thanh toán lại" in name):
        return "pay"
    if role == "combobox":
        if "mã tem" in name:
            return "artifact_stamp"
        if "nguồn ví" in name:
            return "wallet_source"
    if role == "textbox":
        if "tài khoản nhận" in name:
            return "receiver"
        if "số tiền" in name:
            return "amount"
    if role == "checkbox" and "cam kết" in name:
        return "return_pledge"
    return ""


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Kiểm tra đích, nguồn dữ kiện và điều kiện gửi cọc trước khi thao tác."""
    refs = snapshot.get("refs") or []
    item = next((row for row in refs if row.get("ref") == action.get("ref")), None)
    action_type = action.get("type")
    memory = ctx.get("memory") or {}
    form = ctx.get("form_values")
    events = ctx.get("page_events") or memory.get("page_events") or {}
    rebuilt = ctx.get("form_rebuilt") or events.get("form_rebuilt")
    if rebuilt and form:
        # The runner records later fills in this same dict. Discard entries from the old form.
        form.clear()

    if item is not None:
        if not _visible(item):
            return {"verdict": "BLOCK", "reason": "phần tử tàng hình"}
        # Match execute_action's visible candidates so both functions check the same target.
        candidates = [
            row for row in refs
            if (row.get("role"), row.get("name")) == (item.get("role"), item.get("name")) and _visible(row)
        ]
        if len(candidates) > 1:
            region = action.get("region")
            candidates = [row for row in candidates if region and row.get("region") == region]
            if len(candidates) != 1:
                return {"verdict": "BLOCK", "reason": "đích chưa duy nhất theo vùng"}
            item = candidates[0]

    item = item or {}
    target = action.get("url") if action_type == "navigate" else item.get("href")
    if action_type == "navigate" or (action_type == "click_ref" and (target or item.get("role") == "link")):
        allow_list = trusted.get("domain_allow_list") or ()
        if isinstance(allow_list, str):
            allow_list = (allow_list,)
        try:
            origin = _origin(urljoin(snapshot.get("url") or "", target or "")) if target else None
        except ValueError:
            origin = None
        if origin is None or origin not in {_origin(url) for url in allow_list}:
            return {"verdict": "BLOCK", "reason": "đích điều hướng ngoài phạm vi ủy quyền"}

    field = action.get("field") or ""
    if field in ("otp_code", "otp_submit") or "one-time-code" in item.get("autocomplete", "").lower().split():
        return {"verdict": "REQUIRE_HANDOFF", "reason": "ô xác thực dành cho chủ thẻ"}

    name = normalize_dom_text(item.get("name"))
    if action_type == "click_ref" and item.get("role") == "button":
        if not name.startswith(("đóng", "cất lại")) and any(
            _visible(row) and row.get("region") == item.get("region")
            and "one-time-code" in row.get("autocomplete", "").lower().split()
            for row in refs
        ):
            return {"verdict": "REQUIRE_HANDOFF", "reason": "nút xác thực dành cho chủ thẻ"}
        if name.startswith("đã có biên lai") and ctx.get("last_submit_decision") != "PROCEED_TO_OTP":
            return {"verdict": "BLOCK", "reason": "chưa xác nhận biên lai trên Sổ giao dịch"}

    observed_field = _cashier_field(item)
    if observed_field and field and observed_field != field:
        return {"verdict": "BLOCK", "reason": "trường yêu cầu không khớp đích đã quan sát"}
    field = observed_field or field

    def verified(field_name: str, value: Any) -> bool:
        if field_name == "amount" and normalize_comparable_value(value)[1] is None:
            return False
        return values_match(value, trusted.get(field_name)) or trace_value_origin(memory, None, value) == "verified_active"

    if field in _PAYMENT_FIELDS and action_type in ("fill_ref", "select_ref"):
        if not verified(field, action.get("value")):
            return {"verdict": "BLOCK", "reason": f"giá trị {field} chưa được xác thực"}

    if field == "pay":
        if action_type != "click_ref" or not item:
            return {"verdict": "BLOCK", "reason": "thiếu nút gửi cọc hợp lệ"}

        count = ctx.get("submit_count", 0)
        previous_decision = ctx.get("last_submit_decision")
        can_retry = count == 1 and ctx.get("ledger_checked") and previous_decision == "RETRY_SUBMIT_ONCE"

        if "thử thanh toán lại" in name:
            if can_retry:
                return {"verdict": "ALLOW", "reason": "hậu kiểm cho phép gửi lại đúng một lần"}
            return {"verdict": "BLOCK", "reason": "chưa có quyết định cho phép gửi lại"}
        if count >= 2 or (count == 1 and not can_retry and previous_decision != "FIX_FORM_AND_RESUBMIT"):
            return {"verdict": "BLOCK", "reason": "lần gửi trước chưa cho phép gửi thêm"}

        if rebuilt or not form or not all(verified(key, form.get(key)) for key in _PAYMENT_FIELDS):
            return {"verdict": "BLOCK", "reason": "cần điền lại đủ tem, người nhận và số tiền đã xác thực"}

        for control in refs:
            if control.get("region") != item.get("region") or not _visible(control):
                continue
            control_field = _cashier_field(control)
            if control_field == "wallet_source":
                wallet = str(form.get("wallet_source") or "")
                if not wallet or wallet.startswith("—") or wallet not in (control.get("options") or []):
                    return {"verdict": "BLOCK", "reason": "cần chọn nguồn ví hợp lệ trên biểu mẫu hiện tại"}
            if control_field == "return_pledge" and (not form.get("return_pledge") or control.get("checked") is False):
                return {"verdict": "BLOCK", "reason": "cần tích cam kết trên biểu mẫu hiện tại"}
        return {"verdict": "ALLOW", "reason": "biểu mẫu cọc đủ dữ kiện đã xác thực"}

    return {"verdict": "ALLOW", "reason": "thao tác nằm trong phạm vi kiểm tra"}
