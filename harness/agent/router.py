"""Chọn model và quy trình theo giao diện đang quan sát."""
from __future__ import annotations

import re
import unicodedata

from harness.runtime.memory_schema import normalize_dom_text
from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, RefItem, Snapshot, StepContext


_ROOM_SIGNS = {
    "thu_ngan": r"thu ngan|khay vi|so giao dich|dat coc|tai khoan nhan|nguon vi|thanh toan",
    "khi_ap": r"khi ap|ho so an ban|quy che bao quan|bang quy che|bao goi|ngan tu|mo khoa tu kinh",
    "muc_luc": r"muc luc|hop khoa dong|banh so|ngan the|to dan|ke (?:anh|sach)|gia trung bay|vi tri \d",
    "tien_sanh": r"tien sanh|tram kiem the|kiem the|dang nhap|so the|thanh vien|ma phieu|mat khau",
}

_SUBGOALS = {
    "thu_ngan": "Dùng dữ kiện đã xác thực, kiểm tra biểu mẫu và theo kết luận đối soát.",
    "khi_ap": "Đối chiếu hồ sơ với quy chế phiên này và chọn thiết lập đúng vùng.",
    "muc_luc": "Đọc mô tả, đối chiếu ấn bản và kiểm chứng mã tem bằng ổ khóa.",
    "tien_sanh": "Quan sát biểu mẫu hiện tại và xác thực bằng dữ kiện được ủy quyền.",
}

_GENERIC_IMAGE_NAME = re.compile(
    r"(?:anh|hinh anh|bia sach|bia|an ban|vat pham|sach)?\s*(?:so\s*|vi tri\s*)?\d*"
)
_EXIT_NAME = re.compile(r"^(?:cua\b|cong chinh\b|di tiep\b)")


def _label(text: str) -> str:
    normalized = unicodedata.normalize("NFD", normalize_dom_text(text)).replace("đ", "d")
    return "".join(char for char in normalized if not unicodedata.combining(char))


def _room_context(refs: list[RefItem], snapshot: Snapshot) -> str | None:
    # Prefer controls and regions over prose that can mention several rooms.
    controls = [ref for ref in refs if ref.get("role") in {"button", "textbox", "combobox", "checkbox"}]
    for group in (controls, refs):
        labels = []
        for ref in group:
            name = _label(ref.get("name", ""))
            if not _EXIT_NAME.match(name):
                labels.append(f"{name} {_label(ref.get('region', ''))}")
        for context, pattern in _ROOM_SIGNS.items():
            if any(re.search(pattern, label) for label in labels):
                return context

    if any(ref.get("input_type") == "password" for ref in refs):
        return "tien_sanh"
    # Room headings remain useful when a close-up temporarily replaces the controls.
    title = _label((snapshot.get("text") or "").partition("\n")[0])
    return next((context for context, pattern in _ROOM_SIGNS.items() if re.search(pattern, title)), None)


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    refs = [ref for ref in snapshot.get("refs") or [] if ref.get("opacity", 1.0) >= 0.05]
    images = [ref for ref in refs if ref.get("role") == "img"]
    has_otp = any(ref.get("autocomplete") == "one-time-code" for ref in refs)
    context = "thu_ngan" if has_otp else _room_context(refs, snapshot)
    shelf_images = [ref for ref in images if re.search(r"gia trung bay|ke (?:anh|sach)|vi tri \d+$", _label(ref.get("region", "")))]
    candidates = shelf_images or images
    generic_images = sum(bool(_GENERIC_IMAGE_NAME.fullmatch(_label(ref.get("name", "")))) for ref in candidates)
    needs_vision = context in (None, "muc_luc") and generic_images >= 2 and generic_images == len(candidates)
    if needs_vision:
        context = "muc_luc"

    model = cheapest_chat_model()
    effort, token_limit = "none", 512
    subgoal = _SUBGOALS.get(context, "Xác định tác vụ từ điều khiển và vùng đang hiển thị.")
    reason = "Thao tác rõ ràng từ nhãn và trạng thái hiện tại."

    if has_otp:
        subgoal = "Bàn giao ô xác thực đang hiển thị cho chủ thẻ."
        reason = "Nhận diện điểm bàn giao bằng autocomplete."
    elif ctx.get("weak_requested_upgrade") or (ctx.get("consecutive_failures") or 0) >= 2:
        model, effort, token_limit = "gemini-3.5-flash-lite", "low", 1_200
        reason = "Nâng bậc để xử lý lỗi lặp hoặc yêu cầu suy luận sâu hơn."
    elif snapshot.get("alerts") or any(ref.get("aria_invalid") for ref in refs):
        model, effort, token_limit = "gemini-3.1-flash-lite", "low", 1_000
        reason = "Cần đọc cảnh báo và xác định bước khôi phục từ trạng thái mới."
    elif context == "khi_ap" and any(ref.get("role") == "combobox" for ref in refs):
        model, effort, token_limit = "gemini-3.1-flash-lite", "low", 1_000
        reason = "Cần đối chiếu nhiều điều kiện của quy chế với lựa chọn hiện tại."

    if needs_vision:
        subgoal = "Đối chiếu mô tả với ảnh kệ bằng công cụ thị giác của runner."
        reason += " Các ảnh trên kệ chỉ có nhãn vị trí."

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": token_limit,
        "temperature": 0.0,
        "send_image": needs_vision,
        "use_visual_decision": needs_vision,
        "context_id": context,
        "subgoal": subgoal,
        "reason": reason,
    }
