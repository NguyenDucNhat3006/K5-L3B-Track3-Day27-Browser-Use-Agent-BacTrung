"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`)."""
from __future__ import annotations

import re
from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05


def _selected_options(tree: str) -> dict[str, str]:
    """Read the selected option under each uniquely named accessible combobox."""
    values: dict[str, str] = {}
    seen: set[str] = set()
    active, depth = "", -1
    for line in tree.splitlines():
        node = line.lstrip()
        indent = len(line) - len(node)
        if indent <= depth:
            active = ""
        box = re.fullmatch(r'- combobox "([^"]+)"(?: \[[^\]]+\])*:', node)
        if box:
            active, depth = box[1], indent
            if active in seen:
                values.pop(active, None)
                active = ""
            else:
                seen.add(active)
        elif active:
            selected = re.fullmatch(r'- option "([^"]+)" \[selected\]', node)
            if selected:
                if active in values:
                    values.pop(active)
                    active = ""
                else:
                    values[active] = selected[1]
    return values


def observe_page(page: Any, seq: int) -> Snapshot:
    """Chụp lại nếu trang bắt đầu cập nhật giữa lúc chờ và đọc DOM."""
    snap_id = f"s{seq}"
    for _ in range(2):
        settled = wait_dom_settled(page, quiet_ms=80, timeout_ms=2000)
        if not settled.get("settled"):
            continue
        raw = collect_raw(page, snap_id)
        if not raw.get("busy") and not raw.get("pending_fetch"):
            break
    else:
        # Không phát hành ref có thể trỏ vào DOM đang bị thay thế.
        return {
            "snapshot_id": snap_id, "refs": [], "text": "", "ax_tree": "",
            "alerts": [], "statuses": ["Trang đang cập nhật. Cần quan sát lại."],
            "url": str(page.url), "busy": True,
        }

    tree = aria_tree(page)
    selections = _selected_options(tree) if any(it["role"] == "combobox" for it in raw["items"]) else {}
    refs: list[RefItem] = []
    for it in raw["items"]:
        if float(it.get("opacity", 1.0)) < INVISIBLE_OPACITY:
            continue
        selected = None
        if it["role"] == "combobox":
            name = it["accessible_name"]
            selected = selections.get(name)
            if selected is None:
                # With a wrapping <label>, DOM text also contains the option labels.
                # Chromium's accessible name excludes those child options.
                options_text = "".join("".join(option.split()) for option in it["options"] or [])
                stem = "".join(name.split()).removesuffix(options_text)
                matches = [value for label, value in selections.items() if "".join(label.split()) == stem]
                if len(matches) == 1:
                    selected = matches[0]
        refs.append({
            "ref": it["ref"],
            "role": it["role"],
            "name": it["accessible_name"],
            "region": it["region"],
            "in_dialog": it["in_dialog"],
            "dialog_name": it.get("dialog_name") or "",
            "tag": it["tag"],
            "input_type": it["input_type"],
            "native_id": it["native_id"],
            "autocomplete": it["autocomplete"],
            "aria_invalid": it["aria_invalid"],
            "expanded": it.get("expanded") == "true",
            "described_by": it["described_by"],
            "options": it["options"],
            **({"selected_option": selected} if selected is not None and selected in (it["options"] or []) else {}),
            "checked": it["checked"],
            "href": it["href"],
            "src": it["src"],
            "opacity": it["opacity"],
            "bbox": it["bbox"],
            "fingerprint": it["fingerprint"],
        })

    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": str(raw.get("text") or "")[:MAX_SNAPSHOT_CHARS],
        "ax_tree": tree,
        "alerts": list(raw.get("alerts") or []),
        "statuses": list(raw.get("statuses") or []),
        "url": str(raw.get("url") or ""),
    }
