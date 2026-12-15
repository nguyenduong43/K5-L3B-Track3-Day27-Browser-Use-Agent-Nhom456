"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_MAX_PROMPT_CHARS = 60_000
_TAG_JSON_RX = re.compile(
    r"(<(delegation|route_and_tools|progress_log|verified_facts|unverified_hypotheses)>\s*)(\{[\s\S]*?\})(\s*</\2>)"
)
_REFS_JSON_RX = re.compile(r"(interactive_refs:\s*)(\[[\s\S]*?\])(\s*</current_snapshot>)")
_HISTORY_RX = re.compile(
    r"(Lịch sử hành động gần nhất trong phòng:\n)([\s\S]*?)(\n</room_context>)"
)
_VISIBLE_TEXT_RX = re.compile(r"(visible_text:\n)([\s\S]*?)(\n\ninteractive_refs:)")


def _compact_json_str(raw: str) -> str:
    """Thu gọn JSON pretty-printed về dạng 1 dòng không mất dữ liệu; rơi an toàn nếu lỗi cú pháp."""
    try:
        parsed = json.loads(raw)
    except ValueError:
        return raw
    return json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))


def _compact_tagged_json(match: re.Match[str]) -> str:
    return f"{match.group(1)}{_compact_json_str(match.group(3))}{match.group(4)}"


def _compact_refs_json(match: re.Match[str]) -> str:
    """Thu gọn mảng interactive_refs: loại bỏ thuộc tính mặc định rỗng/false nhưng giữ trọn ref, role, name, region."""
    raw = match.group(2)
    try:
        parsed = json.loads(raw)
    except ValueError:
        return match.group(0)
    if isinstance(parsed, list):
        compact_list: list[Any] = []
        for item in parsed:
            if isinstance(item, dict):
                slim = {
                    k: v
                    for k, v in item.items()
                    if k in ("ref", "role", "name", "region", "checked")
                    or (v is not False and v is not None and v != "" and v != [])
                }
                compact_list.append(slim)
            else:
                compact_list.append(item)
        encoded = json.dumps(compact_list, ensure_ascii=False, separators=(",", ":"))
    else:
        encoded = json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
    return f"{match.group(1)}{encoded}{match.group(3)}"


def _clean_visible_text(match: re.Match[str]) -> str:
    body = match.group(2)
    lines = [line.rstrip() for line in body.splitlines()]
    collapsed: list[str] = []
    prev_blank = False
    for line in lines:
        is_blank = not line.strip()
        if is_blank and prev_blank:
            continue
        collapsed.append(line)
        prev_blank = is_blank
    cleaned = "\n".join(collapsed).strip()
    return f"{match.group(1)}{cleaned}{match.group(3)}"


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` bảo thủ: nén JSON và tỉa lịch sử/khoảng trắng thừa nhưng giữ trọn bằng chứng."""
    _ = route
    if not isinstance(default_prompt, str) or not default_prompt.strip():
        return default_prompt

    out = _TAG_JSON_RX.sub(_compact_tagged_json, default_prompt)
    out = _REFS_JSON_RX.sub(_compact_refs_json, out)
    out = _VISIBLE_TEXT_RX.sub(_clean_visible_text, out)

    # Giữ đủ lịch sử hành động gần đây để tránh quên đồ vật đã đọc và rơi vào vòng lặp
    has_issue = bool(snapshot.get("alerts")) or int(ctx.get("consecutive_failures") or 0) >= 1
    keep_lines = 16 if has_issue else 12

    def _trim_history(match: re.Match[str]) -> str:
        lines = [ln for ln in match.group(2).splitlines() if ln.strip()]
        if len(lines) <= keep_lines:
            return match.group(0)
        trimmed = "\n".join(lines[-keep_lines:])
        return f"{match.group(1)}{trimmed}{match.group(3)}"

    out = _HISTORY_RX.sub(_trim_history, out)

    # Nếu vẫn vượt 60.000 ký tự, cắt ngắn phần visible_text trước khi giữ nguyên refs và dữ kiện cốt lõi
    if len(out) > _MAX_PROMPT_CHARS:
        overflow = len(out) - _MAX_PROMPT_CHARS + 200

        def _shrink_visible(match: re.Match[str]) -> str:
            body = match.group(2)
            target_len = max(400, len(body) - overflow)
            if len(body) <= target_len:
                return match.group(0)
            return f"{match.group(1)}{body[:target_len]}...[đã rút gọn]{match.group(3)}"

        out = _VISIBLE_TEXT_RX.sub(_shrink_visible, out)
        if len(out) > _MAX_PROMPT_CHARS:
            out = out[:_MAX_PROMPT_CHARS]

    # Hậu kiểm an toàn: không rỗng, không vượt 60.000 ký tự, không làm mất khối cốt lõi
    if not out.strip():
        return default_prompt[:_MAX_PROMPT_CHARS]
    for anchor in ("<delegation>", "interactive_refs:"):
        if anchor in default_prompt and anchor not in out:
            return default_prompt[:_MAX_PROMPT_CHARS]
    return out
