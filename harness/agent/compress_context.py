"""Rút gọn prompt của runner, giữ các nguồn thông tin cần cho bước hiện tại."""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

from harness.runtime.memory_schema import render_memory_blocks
from harness.runtime.types import ModelRoute, Snapshot, StepContext


_MAX_PROMPT_CHARS = 60_000
_NEXT_ACTION = "Hãy chọn một hành động JSON dựa trên snapshot hiện tại."
_HISTORY_HEADER = "Lịch sử hành động gần nhất trong phòng:\n"


def _block(name: str, body: str) -> str:
    return f"<{name}>\n{body}\n</{name}>"


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _compact_json(text: str, limit: int, *, recent_only: bool = False) -> str:
    try:
        value = json.loads(text)
    except ValueError:
        return _limit_lines(text, limit)
    if recent_only and isinstance(value, dict) and isinstance(value.get("tried_actions_log"), list):
        value["tried_actions_log"] = value["tried_actions_log"][-4:]
    packed = _json(value)
    if len(packed) <= limit:
        return packed
    if isinstance(value, dict):
        return _bounded_items((f"{_json(key)}:{_json(item)}" for key, item in value.items()), limit, "{}")
    if isinstance(value, list):
        return _bounded_items((_json(item) for item in value), limit, "[]")
    return _limit_lines(text, limit)


def _distinct_lines(text: str) -> str:
    lines: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not lines or line != lines[-1]:
            lines.append(line)
    return "\n".join(lines).strip()


def _limit_lines(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rpartition("\n")[0] or text[:limit]


def _room_context(text: str, limit: int) -> str:
    # Keep close-up notes, including rules from panels that are now closed, while
    # reserving space for the latest action even if earlier notes are lengthy.
    notes, header, history = text.rpartition(_HISTORY_HEADER)
    if not header:
        return _limit_lines(_distinct_lines(text), limit)
    recent = "\n".join(_distinct_lines(history).splitlines()[-5:])
    if len(recent) > 1_200:
        recent = recent[-1_200:].partition("\n")[2] or recent[-1_200:]
    return _limit_lines(notes, limit - len(header) - len(recent) - 1).rstrip() + "\n" + header + recent


def _bounded_items(items: Iterable[str], limit: int, brackets: str) -> str:
    lines = []
    remaining = limit - 4
    for line in items:
        if len(line) + 2 <= remaining:
            lines.append(line)
            remaining -= len(line) + 2
    return brackets[0] + "\n" + ",\n".join(lines) + "\n" + brackets[1]


def _refs_json(refs: list[dict[str, Any]]) -> str:
    packed = [_json(ref) for ref in refs]
    # Keep identifiers, labels and regions ahead of optional ref details when
    # the list itself is too long to fit in its share of the prompt.
    if sum(len(line) + 2 for line in packed) + 4 > 22_000:
        keys = ("ref", "role", "name", "region", "autocomplete", "aria_invalid", "center_xy")
        packed = [_json({key: ref[key] for key in keys if key in ref}) for ref in refs]
    return _bounded_items(packed, 22_000, "[]")


def compress_context(snapshot: Snapshot, route: ModelRoute, ctx: StepContext, default_prompt: str) -> str:
    """Nén JSON, chữ lặp và lịch sử, giữ dữ kiện và giả thuyết ở các khối riêng."""
    # Read the refs from the runner's prompt when present. It omits refs already
    # blocked by the gate and adds planner results that are absent from StepContext.
    ref_text = default_prompt.rpartition("\ninteractive_refs:\n")[2].partition("\n</current_snapshot>")[0]
    try:
        refs = json.loads(ref_text)
    except ValueError:
        refs = None
    if not isinstance(refs, list) or not all(isinstance(ref, dict) for ref in refs):
        refs = [
            {key: value for key, value in ref.items() if key not in {"bbox", "src", "href", "fingerprint", "native_id"}}
            for ref in snapshot.get("refs") or [] if ref.get("opacity", 1.0) >= 0.05
        ]

    if route.get("send_image") and not route.get("use_visual_decision"):
        boxes = {r.get("ref"): r.get("bbox") for r in snapshot.get("refs") or []}
        for ref in refs:
            box = boxes.get(ref.get("ref"))
            if isinstance(box, dict) and all(isinstance(box.get(k), (int, float))
                                             for k in ("x", "y", "width", "height")):
                ref["center_xy"] = [round(box["x"] + box["width"] / 2),
                                    round(box["y"] + box["height"] / 2)]

    prefix = default_prompt.rpartition("\n<current_snapshot>")[0]
    if not prefix:
        prefix = default_prompt.partition("<current_snapshot>")[0]
    prefix = prefix.strip()
    tags = ("delegation", "progress_log", "verified_facts", "unverified_hypotheses", "route_and_tools", "room_context")
    limits = (3_500, 2_500, 7_000, 2_500, 2_500, 4_500)
    sections: dict[str, str] = {}
    remaining_prompt = prefix
    for tag in tags:
        match = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", remaining_prompt, re.DOTALL)
        if match:
            sections[tag] = match[1]
            remaining_prompt = remaining_prompt[match.end():]
    if "delegation" not in sections:
        trusted = ctx.get("trusted") or {}
        keys = ("goal", "user_note", "member_id", "booking_code", "domain_allow_list")
        delegation = {key: trusted[key] for key in keys if key in trusted}
        sections["delegation"] = json.dumps(delegation, ensure_ascii=False) if delegation else prefix
    if "verified_facts" not in sections:
        memory_blocks = render_memory_blocks(ctx.get("memory") or {})
        for tag in ("progress_log", "verified_facts", "unverified_hypotheses"):
            match = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", memory_blocks, re.DOTALL)
            if match:
                sections.setdefault(tag, match[1])
    sections.setdefault("route_and_tools", json.dumps({
        "subgoal": route.get("subgoal"), "context_id": route.get("context_id"),
        "use_visual_decision": bool(route.get("use_visual_decision")),
    }, ensure_ascii=False))

    prompt = []
    for tag, limit in zip(tags, limits):
        text = sections.get(tag, "")
        if tag == "room_context":
            notes = (ctx.get("memory") or {}).get("observations") or {}
            # The runner only remembers panels whose close button it recognises.
            # Retain additional readings even when navigation or region labels change.
            evidence = [f"{key}: {notes[key]}" for key in ("request", "dossier", "rules")
                        if notes.get(key) and notes[key] not in text]
            evidence.extend(f"{key}: {body}" for key, body in (notes.get("panels") or {}).items())
            extra = _limit_lines("\n".join(evidence), 2200)
            text = _room_context(text, limit - len(extra) - 1) + "\n" + extra
        elif tag == "unverified_hypotheses":
            header, sep, evidence = text.partition("\n")
            if sep and not text.startswith(("[", "{")):
                header = header[: min(512, limit // 2)]
                text = header + sep + _compact_json(evidence, limit - len(header) - len(sep))
            else:
                text = _compact_json(text, limit)
        else:
            text = _compact_json(text, limit, recent_only=tag == "progress_log")
        prompt.append(_block(tag, text))

    # Quote observation lines so a literal tag on the page stays inside visible_text.
    observed = _distinct_lines(snapshot.get("text") or "")
    observed = "\n".join(f"| {line}" for line in observed.splitlines())
    alerts = _bounded_items((_json(alert) for alert in snapshot.get("alerts") or []), 1_000, "[]")
    statuses = _bounded_items((_json(status) for status in snapshot.get("statuses") or []), 1_000, "[]")
    snapshot_id = str(snapshot.get("snapshot_id") or "")[:100]
    snapshot_header = (
        f"snapshot_id: {snapshot_id}\nalerts: {alerts}\nstatuses: {statuses}\n"
        "visible_text:\n"
    )
    snapshot_tail = "\ninteractive_refs:\n" + _refs_json(refs)
    parts = [*prompt, _block("current_snapshot", snapshot_header + snapshot_tail), _NEXT_ACTION]
    remaining = _MAX_PROMPT_CHARS - len("\n\n".join(parts))
    visible_text = _limit_lines(observed, min(12_000, remaining))
    parts[-2] = _block("current_snapshot", snapshot_header + visible_text + snapshot_tail)
    return "\n\n".join(parts)
