"""Chọn model và quy trình theo giao diện đang quan sát."""
from __future__ import annotations

import re
import unicodedata

from harness.agent.room_actions import stalled_refs
from harness.runtime.memory_schema import normalize_dom_text
from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, RefItem, Snapshot, StepContext


_ROOM_SIGNS = {
    "thu_ngan": r"thu ngan|khay vi|the vi|vi thanh vien|vi dien tu|so giao dich|dat coc|tai khoan (?:nhan|thu huong)|tien coc|nguon vi|thanh toan",
    "khi_ap": r"khi ap|ho so|phieu thong tin|thong tin an ban|quy che|quy (?:tac|dinh) bao quan|bang phan loai|bao goi|dong goi|boc sach|ngan tu|tu nhan|mo khoa tu kinh",
    "muc_luc": r"muc luc|hop khoa|o khoa|banh so|ngan the|hoc the|to dan|loi nhan|phieu yeu cau|ke (?:anh|sach)|gia trung bay|vi tri \d",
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
    if any(ref.get("input_type") == "password" for ref in controls):
        return "tien_sanh"
    # Khi đang xem cận cảnh, ưu tiên trường trong biểu mẫu trước tên các vật khác.
    fields = [ref for ref in controls if ref["role"] != "button"]
    if any(r.get("role") == "combobox" and any(
        re.fullmatch(r"LC-\d+", option, re.I) for option in r.get("options") or []
    ) for r in fields) and any(r.get("role") == "textbox" for r in fields):
        return "thu_ngan"
    for group in (fields, controls, refs):
        labels = []
        for ref in group:
            name = _label(ref.get("name", ""))
            if not _EXIT_NAME.match(name):
                labels.append(f"{name} {_label(ref.get('region', ''))}")
        for context, pattern in _ROOM_SIGNS.items():
            if any(re.search(pattern, label) for label in labels):
                return context

    # Room headings remain useful when a close-up temporarily replaces the controls.
    title = _label((snapshot.get("text") or "").partition("\n")[0])
    return next((context for context, pattern in _ROOM_SIGNS.items() if re.search(pattern, title)), None)


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    refs = [ref for ref in snapshot.get("refs") or [] if ref.get("opacity", 1.0) >= 0.05]
    images = [ref for ref in refs if ref.get("role") == "img"]
    has_otp = any("one-time-code" in (ref.get("autocomplete") or "").lower().split() for ref in refs)
    sensitive = has_otp or any(r.get("input_type") == "password" for r in refs)
    context = "thu_ngan" if has_otp else _room_context(refs, snapshot)
    shelf_images = [ref for ref in images if re.search(r"gia trung bay|ke (?:anh|sach)|vi tri \d+$", _label(ref.get("region", "")))]
    candidates = shelf_images or images
    generic_images = sum(bool(_GENERIC_IMAGE_NAME.fullmatch(_label(ref.get("name", "")))) for ref in candidates)
    # Ảnh và nút cùng số vị trí vẫn nhận diện được kệ khi tên vật phẩm thay đổi.
    # Bỏ qua ảnh trang trí không có nút chọn tương ứng.
    slots = {"img": set(), "button": set()}
    for ref in refs:
        if ref.get("role") in slots:
            position = re.search(r"\bvi tri (\d+)$", _label(ref.get("name", "")))
            if position:
                slots[ref["role"]].add(position[1])
    paired = len(slots["img"] & slots["button"]) >= 2
    needs_vision = not sensitive and (paired or (
        context in (None, "muc_luc") and generic_images >= 2 and generic_images == len(candidates)
    ))
    if needs_vision:
        context = "muc_luc"
    # Công cụ của runner đọc các ảnh có nhãn kết thúc bằng "vị trí N", đánh số từ 1.
    # Nếu kệ không theo định dạng này, dùng ảnh trang và ref thật qua model chat.
    tiles = [(int(m[1]), image.get("src") or "") for image in images
             if (m := re.search(r"vị trí (\d)$", image.get("name", ""), re.I))]
    numbers = sorted(number for number, _ in tiles)
    tile_tool = (not sensitive and (needs_vision or context == "muc_luc") and len(numbers) >= 2
                 and numbers == list(range(1, len(numbers) + 1))
                 and all(not src or (src.startswith("/") and not src.startswith("//")) for _, src in tiles))
    stalled = bool(stalled_refs(refs, ctx))
    # Named images and buttons may share a board even when its labels say nothing
    # about the features to compare. Use the screenshot to pair them spatially.
    buttons = [r for r in refs if r.get("role") == "button"]
    visual_board = (len(images) >= 2 and len(buttons) >= 2
                    and context in (None, "muc_luc", "khi_ap"))
    needs_orientation = context in (None, "muc_luc", "khi_ap") and (stalled or ctx.get("_idle", 0) >= 3)
    page_image = not sensitive and not tile_tool and (visual_board or needs_vision or needs_orientation)

    model = cheapest_chat_model()
    effort, token_limit = "none", 512
    subgoal = _SUBGOALS.get(context, "Xác định tác vụ từ điều khiển và vùng đang hiển thị.")
    reason = "Thao tác rõ ràng từ nhãn và trạng thái hiện tại."

    remaining = ctx.get("budget_remaining_usd")
    can_upgrade = remaining is None or remaining >= 0.02
    if has_otp:
        subgoal = "Bàn giao ô xác thực đang hiển thị cho chủ thẻ."
        reason = "Nhận diện điểm bàn giao bằng autocomplete."
    elif can_upgrade and (stalled or page_image or ctx.get("weak_requested_upgrade")
                          or (ctx.get("consecutive_failures") or 0) >= 2):
        model, effort, token_limit = "gemini-3.8-flash", "medium", 2_400
        reason = "Cần đối chiếu ảnh hoặc tìm chiến lược khác sau khi thao tác bị lặp."
    elif snapshot.get("alerts") or any(ref.get("aria_invalid") for ref in refs):
        model = "gemini-3.8-flash" if can_upgrade else "gemini-3.5-flash-lite"
        effort, token_limit = "low", 2_400
        reason = "Cần đọc cảnh báo và xác định bước khôi phục từ trạng thái mới."
    elif context == "khi_ap" and any(ref.get("role") == "combobox" for ref in refs):
        model = "gemini-3.8-flash" if can_upgrade else "gemini-3.5-flash-lite"
        effort, token_limit = "medium", 2_400
        reason = "Đối chiếu điều kiện và ngoại lệ của quy chế với hồ sơ và lựa chọn hiện tại."
    elif context is None or context in ("muc_luc", "khi_ap", "thu_ngan"):
        model, effort, token_limit = "gemini-3.5-flash-lite", "low", 1_400
        reason = "Dự phòng khi có nhãn chưa biết hoặc thiếu dữ kiện."

    if tile_tool:
        subgoal = "Đối chiếu mô tả với ảnh kệ bằng công cụ thị giác của runner."
        reason += " Các ảnh trên kệ chỉ có nhãn vị trí."
    elif page_image:
        subgoal += " Đối chiếu ảnh trang với nhãn, vùng và ref để tìm bước tiếp theo."
        reason = "Không xác định được đích từ các nhãn hoặc thao tác vừa rồi không tiến triển."

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": token_limit,
        "temperature": 0.0,
        "send_image": tile_tool or page_image,
        "use_visual_decision": tile_tool,
        "context_id": context,
        "subgoal": subgoal,
        "reason": reason,
    }
