"""Đăng nhập Tiền Sảnh khi giao diện khớp trọn vẹn với mẫu tĩnh."""
from __future__ import annotations

from typing import Any, Mapping

from harness.runtime.agent_dom import collect_raw


def _fallback(code: str, detail: str) -> dict[str, Any]:
    return {
        "ok": False,
        "passed": False,
        "error_code": code,
        "fallback_to_agent": True,
        "detail": detail,
    }


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Chỉ điền khi đã kiểm tra cả biểu mẫu. Runner xác minh kết quả sau khi gửi."""
    fields = {
        "member_id": "#member-id",
        "password": "#member-password",
        "booking_code": "#booking-ref",
    }
    if not all(credentials.get(key) for key in fields):
        return _fallback("MISSING_CREDENTIALS", "Thiếu thông tin xác thực Tiền Sảnh.")

    try:
        kiosk = page.get_by_role("button", name="Trạm kiểm thẻ thành viên", exact=True)
        if kiosk.count() == 1 and kiosk.is_visible() and not page.locator("#member-id").is_visible():
            kiosk.click(timeout=700)

        # Playwright vẫn coi phần tử opacity:0 là visible. Kiểm tra cả lớp cha.
        raw = collect_raw(page, "kiosk")
        visible = {
            "#" + item["native_id"] for item in raw["items"]
            if item["native_id"] and item["opacity"] >= 0.05
        }
        submit_selector = "#btn-checkin-submit"
        for selector in (*fields.values(), submit_selector):
            if selector not in visible or page.locator(selector).count() != 1:
                return _fallback("NOT_FOUND", "Biểu mẫu thay đổi hoặc có điều khiển trùng, ẩn.")

        inputs = {key: page.locator(selector) for key, selector in fields.items()}
        submit = page.locator(submit_selector)
        if not all(field.is_editable(timeout=500) for field in inputs.values()) or not submit.is_enabled(timeout=500):
            return _fallback("NOT_READY", "Biểu mẫu chưa cho phép nhập hoặc gửi.")
        if inputs["password"].get_attribute("type", timeout=500) != "password":
            return _fallback("UNEXPECTED_FIELD", "Không nhận diện được ô mật khẩu.")

        for key, field in inputs.items():
            field.fill(str(credentials[key]), timeout=500)
        submit.click(timeout=700)
    except Exception:
        # Thông báo lỗi Playwright có thể chứa giá trị vừa nhập.
        return _fallback("EXEC_ERROR", "Giao diện thay đổi khi thao tác. Cần quan sát lại.")

    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        "fallback_to_agent": True,
        "detail": "Đã gửi biểu mẫu Tiền Sảnh bằng Playwright.",
    }
