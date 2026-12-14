"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    hypotheses = memory["unverified_hypotheses"]
    for item in hypotheses:
        if isinstance(item, dict) and item.get("key") == key and item.get("value") == value:
            return
    hypotheses.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


_WALLET = re.compile(r"\b(?:khay ví|thẻ ví|ví thành viên|thông tin ví|ví điện tử|chi tiết ví)\b", re.I)
_RECEIVER = re.compile(
    r"(?im)^[ \t•·-]*(?:tài khoản|số tài khoản|stk|tk) (?:thụ hưởng|nhận(?: (?:tiền )?(?:đặt )?cọc)?)"
    r"(?: chính thức)?(?: (?:của )?thư viện)?[\s:–-]+"
    r"((?-i:TK-[A-Z0-9]+(?:-[A-Z0-9]+)*))(?=Copy\b|\s|$|[.,;])"
)
_DEPOSIT = re.compile(
    r"(?im)^[ \t•·-]*(?:(?:mức|khoản|số)?[ \t]*(?:tiền )?(?:cần |phải )?(?:đặt )?cọc|tiền ký quỹ)"
    r"(?: (?:theo )?quy định| bắt buộc| cần (?:đóng|nộp|trả)| phải (?:đóng|nộp|trả))?"
    r"[\s:–-]+(\d+(?:[., \u00a0\u202f]\d{3})*)\s*(?:đồng|đ|vnd|₫)(?=Copy\b|\s|$|[.,;])"
)
_DRAWER = re.compile(
    r"\b(?:ngăn (?:kệ|thẻ)(?: số)?|số (?:của )?ngăn(?: kệ| thẻ)?|mã ngăn(?: kệ| thẻ)?|"
    r"chữ số (?:đầu tiên|đầu|thứ nhất)(?: của (?:mã|tổ hợp)(?: kh(?:óa|oá))?)?)[\s:–-]+(\d)\b", re.I
)
_CLOSEUP = re.compile(r"(?:gáy sách in mã tem|tem lưu chiểu[^:\n]*|mã tem(?: gáy sách)?)"
                      r"[\s:]+(LC-\d{2})\b", re.I)
_SPINE = re.compile(
    r"\b(?:vị trí|ô số|ô kệ)\s*(\d+)[\s:·–-]+(?:(?:mã )?tem(?: gáy sách| lưu chiểu)?[\s:]+)?(LC-\d{2})\b", re.I
)
_CARRIED = re.compile(r"\bấn bản đang cầm[\s:]+(LC-\d{2})\b", re.I)
_UNLOCKED = re.compile(r"đã mở(?: kh(?:óa|oá))? thành công|đã mở kh(?:óa|oá)\b", re.I)
_WHEEL = re.compile(r'status "Bánh số ([123])": "?(\d)"?', re.I)


def _read_card(snapshot: Snapshot, memory: dict[str, Any], step: int) -> None:
    text = snapshot.get("text") or ""
    close = next((r for r in snapshot.get("refs", []) if r.get("name", "").startswith("Cất lại:")), None)
    panel = close.get("name", "") if close else ""
    # Không lấy con số từ danh sách đồ vật, số dư, bảng giao dịch hay biểu mẫu.
    body = text.partition("Cất lại")[2].strip() or text
    digits = list(_DRAWER.finditer(body))
    if len(digits) == 1 and (not panel or re.search(r"ngăn|hộc|thẻ mục lục", panel + " " + body[:55], re.I)):
        digit = digits[0]
        _put_verified(memory, "drawer_digit", digit[1], durability="durable",
                      channel="dom_text", step=step, exact_text=digit[0])

    heading = body.splitlines()[0] if body else ""
    if not _WALLET.search(panel or heading):
        return
    if any(r.get("role") in ("textbox", "combobox") for r in snapshot.get("refs", [])):
        return
    receivers = list(_RECEIVER.finditer(body))
    deposits = list(_DEPOSIT.finditer(body))
    # Hai giá trị phải có cùng nguồn, mỗi trường chỉ có một ứng viên.
    if len(receivers) != 1 or len(deposits) != 1:
        if receivers or deposits:
            for key in ("wallet_receiver", "deposit_amount"):
                memory["verified_facts"].pop(key, None)
        return
    receiver, deposit = receivers[0], deposits[0]
    _put_verified(memory, "wallet_receiver", receiver[1], durability="durable",
                  channel="dom_text", step=step, exact_text=receiver[0])
    _put_verified(memory, "deposit_amount", re.sub(r"\D", "", deposit[1]), durability="durable",
                  channel="dom_text", step=step, exact_text=deposit[0])


def _confirm_stamp(snapshot: Snapshot, memory: dict[str, Any], room_changed: bool) -> tuple[str, str, str] | None:
    """Trả về mã tem, kênh xác thực và bằng chứng khi có kết quả đáng tin cậy."""
    pending = memory.pop("_lock_attempt", None)
    completed = memory["progress_log"].get("rooms_completed", [])
    rooms_before = pending.get("rooms_before") if isinstance(pending, dict) else None
    stamp = pending.get("stamp") if isinstance(pending, dict) else None
    if (room_changed and type(rooms_before) is int and 0 <= rooms_before < len(completed)
            and isinstance(stamp, str) and re.fullmatch(r"LC-[0-9]{2}", stamp)):
        log = memory["tried_actions_log"]
        last = log[-1] if log else {}
        fingerprint = last.get("fingerprint", "")
        if (last.get("ok") and last.get("gate_verdict") == "ALLOW"
                and re.search(r"mở chốt\b", fingerprint, re.I)):
            return stamp, "action_result", fingerprint

    text = snapshot.get("text", "")
    sources = [text, *snapshot.get("statuses", [])]
    if any(re.search(r"đang kh(?:óa|oá)|chưa mở|mở kh(?:óa|oá) thất bại", s, re.I) for s in sources):
        return None
    for source in sources:
        carried = _CARRIED.search(source)
        if carried:
            channel = "dom_text" if source == text else "action_result"
            return carried[1].upper(), channel, carried[0]
        if _UNLOCKED.search(source) and re.search(r"kh(?:óa|oá)|chốt", source, re.I):
            codes = set(re.findall(r"\bLC-\d{2}\b", source))
            if len(codes) == 1:
                return codes.pop(), "action_result", source[:200]
    return None


def _track_stamp(snapshot: Snapshot, memory: dict[str, Any], step: int, room_changed: bool) -> None:
    """Lưu từng ứng viên riêng để không nhầm cuốn xem sau cùng với cuốn đã mở khóa."""
    candidates = memory["unverified_hypotheses"]
    confirmed = _confirm_stamp(snapshot, memory, room_changed)
    if confirmed:
        stamp, channel, evidence = confirmed
        _put_verified(memory, "selected_stamp", stamp, durability="durable",
                      channel=channel, step=step, exact_text=evidence)
        candidates[:] = [item for item in candidates if not (
            isinstance(item, dict) and item.get("key") == "selected_stamp"
        )]
        return

    text = snapshot.get("text") or ""
    seen = _CLOSEUP.search(text) or _SPINE.search(text)
    if seen and "selected_stamp" not in memory["verified_facts"]:
        _put_unverified(memory, "selected_stamp", seen.groups()[-1].upper(), step=step, exact_text=seen[0])

    # Runner có thể chuyển thẳng sang phòng mới. Lưu tổ hợp trên giao diện
    # trước khi bấm để đối chiếu với kết quả ở lần quan sát kế tiếp.
    wheels = dict(_WHEEL.findall(snapshot.get("ax_tree", "")))
    if len(wheels) == 3:
        code = "LC-" + wheels["2"] + wheels["3"]
        if any(item.get("key") == "selected_stamp" and item.get("value") == code
               for item in candidates if isinstance(item, dict)):
            memory["_lock_attempt"] = {
                "stamp": code,
                "rooms_before": len(memory["progress_log"].get("rooms_completed", [])),
            }


def _update_form(snapshot: Snapshot, memory: dict[str, Any], ctx: Mapping[str, Any],
                 events: Mapping[str, bool]) -> None:
    """Sau lỗi, chỉ bỏ cờ bẩn khi có bằng chứng đã nhập lại biểu mẫu."""
    invalid = any(ref.get("aria_invalid") for ref in snapshot.get("refs", []))
    if events["form_rebuilt"] or events["alert_appeared"] or snapshot.get("alerts") or invalid:
        for fact in memory["verified_facts"].values():
            if isinstance(fact, dict) and fact.get("durability") == "ephemeral":
                fact["status"] = "needs_reverify"
        memory["_form_dirty"] = True
        # Các giá trị còn trong ctx ngay khi form lỗi thuộc lần nhập cũ.
        memory["_stale_fields"] = list((ctx.get("form_values") or {}).keys())
        return

    if not memory.get("_form_dirty"):
        return
    values = ctx.get("form_values") or {}
    stale = [field for field in memory.get("_stale_fields", []) if values.get(field)]
    memory["_stale_fields"] = stale
    refilled = not stale and all(values.get(field) for field in ("artifact_stamp", "receiver", "amount"))
    if refilled or any(re.search(r"đã điền lại (?:đầy đủ|đủ)", msg, re.I)
                       for msg in snapshot.get("statuses", [])):
        memory.pop("_form_dirty", None)
        memory.pop("_stale_fields", None)


def _reading_panel(snapshot: Snapshot) -> tuple[str, str]:
    """Extract descriptive text inside the named, expanded accessibility region."""
    refs = snapshot.get("refs") or []
    dialogs = {r.get("dialog_name") for r in refs if r.get("in_dialog") and r.get("dialog_name")}
    titles = dialogs or {r["name"] for r in refs if r.get("expanded") and r.get("role") == "button" and r.get("name")}
    if len(titles) != 1:
        return "", ""
    title = next(iter(titles))
    if any((r.get("region") == title or r.get("dialog_name") == title)
           and r.get("role") in ("textbox", "combobox", "spinbutton") for r in refs):
        return "", ""
    depth = None
    lines = []
    for line in (snapshot.get("ax_tree") or "").splitlines():
        indent = len(line) - len(line.lstrip())
        node = line.strip()
        if depth is None:
            if node in (f'- region "{title}":', f'- dialog "{title}":', f'- group "{title}":', f'- alertdialog "{title}":'):
                depth = indent
            continue
        if node and indent <= depth:
            break
        content = re.match(r'^- (?:paragraph|text|strong|emphasis|term|definition|listitem|cell|columnheader|rowheader): (.+)', node)
        if content:
            lines.append(content[1].strip('"'))
    return title, "\n".join(lines)[:3500]


def _observe_panel(snapshot: Snapshot, memory: dict[str, Any]) -> None:
    """Ghi nội dung của bảng đang mở, không lưu thông tin đăng nhập hoặc OTP."""
    close = next((r for r in snapshot.get("refs", []) if r.get("name", "").startswith("Cất lại:")), None)
    if any(r.get("input_type") == "password" or "one-time-code" in (r.get("autocomplete") or "")
           for r in snapshot.get("refs") or []):
        return
    body = (snapshot.get("text") or "").partition("Cất lại")[2].strip() if close else ""
    title = close["name"] if close else ""
    if not body:
        title, body = _reading_panel(snapshot)
    if not body:
        return
    title = title.casefold()
    notes = memory.setdefault("observations", {})
    heading = body.splitlines()[0].casefold()
    spines = _SPINE.findall(body)
    if len(spines) == 1:
        slot, stamp = spines[0]
        notes.setdefault("spines", {})[slot] = stamp.upper()
    elif re.search(r"quy chế|quy định bảo quản|nội quy|quy tắc bảo quản|bảng phân loại", title + " " + heading):
        notes["rules"] = body[:3500]
    elif re.search(r"hồ sơ|phiếu thông tin|lý lịch|thông tin (?:ấn bản|vật phẩm)|phiếu mô tả", title + " " + heading):
        notes["dossier"] = body[:2000]
    elif re.search(r"tờ dặn|lời dặn|phiếu yêu cầu|lời nhắn|ghi chú|thư tay|thư nhắn|mẩu giấy", title) or re.search(
        r"nhờ bạn|lấy giúp|hãy tìm", heading
    ):
        # Chỉ bỏ dòng giới thiệu. Dấu hai chấm trong mô tả có thể phân tách các manh mối.
        request = re.sub(r"^[^\n:]{0,100}(?:lấy giúp|nhờ bạn|yêu cầu)[^:\n]{0,40}:\s*\n", "", body, flags=re.I)
        notes["request"] = request.split("\n—")[0].strip()[:900]
    elif re.search(r"nhận tại|nhận ở|chuyển đến", body, re.I) and re.search(r"\bdùng\b|bao gói|đóng gói", body, re.I):
        notes["rules"] = body[:3500]
    elif re.search(r"năm (?:in|xuất bản)|chất liệu|tình trạng giấy", body, re.I) and not _WALLET.search(title):
        notes["dossier"] = body[:2000]
    elif title and not _WALLET.search(title) and not any(
        r.get("role") in ("textbox", "combobox", "spinbutton") for r in snapshot.get("refs") or []
    ):
        panels = notes.setdefault("panels", {})
        if title not in panels and len(panels) >= 4:
            panels.pop(next(iter(panels)))
        panels[title] = body[:900]


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Cập nhật dữ kiện theo bằng chứng, giữ tiến trình do runner quản lý."""
    ensure_memory_structure(memory)
    # Runtime chấp nhận cả list và dict cho hai ngăn dữ kiện.
    facts = memory["verified_facts"]
    if isinstance(facts, list):
        memory["verified_facts"] = {
            (fact.get("key") or str(i)) if isinstance(fact, dict) else str(i): fact
            for i, fact in enumerate(facts)
        }
    hypotheses = memory["unverified_hypotheses"]
    if isinstance(hypotheses, dict):
        memory["unverified_hypotheses"] = [
            {"key": key, **item} if isinstance(item, dict) else {"key": key, "value": item}
            for key, item in hypotheses.items()
        ]
    ctx = ctx or {}
    step = int(ctx.get("step_index") or 0)
    events = _read_page_events(memory, ctx)
    _observe_panel(snapshot, memory)
    _read_card(snapshot, memory, step)
    _track_stamp(snapshot, memory, step, events["room_changed"])
    _update_form(snapshot, memory, ctx, events)
    return memory
