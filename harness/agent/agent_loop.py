"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import Snapshot, StepContext

_VALID_ACTION_TYPES = frozenset({
    "click_ref",
    "fill_ref",
    "select_ref",
    "check_ref",
    "navigate",
    "visual_triage_shelf",
    "set_lock_wheels",
    "request_handoff",
    "handoff",
    "wait",
    "done",
})
_JSON_FENCE_RX = re.compile(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", re.IGNORECASE)
_JSON_OBJ_RX = re.compile(r"\{[\s\S]*\}")


def _sanitize_action(candidate: Any) -> dict[str, Any] | None:
    """Kiểm tra `type` hợp lệ và loại bỏ các khóa nội bộ bắt đầu bằng `_`."""
    if not isinstance(candidate, Mapping):
        return None
    action = {
        k: v
        for k, v in candidate.items()
        if isinstance(k, str) and not k.startswith("_")
    }
    atype = str(action.get("type") or "").strip()
    if atype not in _VALID_ACTION_TYPES:
        return None
    action["type"] = atype
    return action


def _extract_valid_action(resp: Any) -> dict[str, Any] | None:
    """Ưu tiên `resp["parsed"]`; nếu thiếu/lỗi thì thử trích JSON từ `text`/`raw_text` mà không tốn thêm call."""
    if not isinstance(resp, Mapping):
        return None
    direct = _sanitize_action(resp.get("parsed"))
    if direct is not None:
        return direct

    raw_text = str(resp.get("text") or resp.get("raw_text") or "").strip()
    if not raw_text:
        return None

    for candidate_str in (
        *(m.group(1) for m in _JSON_FENCE_RX.finditer(raw_text)),
        raw_text,
        *(m.group(0) for m in _JSON_OBJ_RX.finditer(raw_text)),
    ):
        try:
            loaded = json.loads(candidate_str)
        except ValueError:
            continue
        cleaned = _sanitize_action(loaded)
        if cleaned is not None:
            return cleaned
    return None


def _attach_region_if_needed(snapshot: Snapshot, action: dict[str, Any] | None) -> dict[str, Any] | None:
    """Đính kèm trường `region` (<legend>) từ `snapshot` khi ref đích trùng `(role, name)` mà model bỏ trống `region`."""
    if action is None or str(action.get("region") or "").strip():
        return action
    ref_id = str(action.get("ref") or "").strip()
    if not ref_id:
        return action
    refs = snapshot.get("refs") or []
    item = next((r for r in refs if isinstance(r, Mapping) and str(r.get("ref") or "") == ref_id), None)
    if item is None:
        return action
    target_role = str(action.get("role") or item.get("role") or "").strip()
    target_name = str(action.get("name") or item.get("name") or "").strip()
    same_count = sum(
        1
        for r in refs
        if isinstance(r, Mapping)
        and str(r.get("role") or "").strip() == target_role
        and str(r.get("name") or "").strip() == target_name
    )
    if same_count >= 2 and str(item.get("region") or "").strip():
        action["region"] = str(item["region"]).strip()
    return action


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi 1 bước suy luận gọn nhẹ (1-call + tối đa 1 retry sửa JSON lỗi, luôn ≤ 2/3 call/bước)."""
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    model_name = str(route.get("model") or "")

    # Lần gọi 1: lập kế hoạch hành động chuẩn
    resp = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=user_text,
        model=model_name,
        reasoning_effort=str(route.get("reasoning_effort") or "default"),
        max_output_tokens=route.get("max_output_tokens"),
        temperature=route.get("temperature"),
        send_image=send_img,
    )
    action = _attach_region_if_needed(snapshot, _extract_valid_action(resp))
    # Chặn gọi visual_triage_shelf sớm khi kệ chưa sáng (chưa có >= 4 role="img" trên snapshot)
    img_count = sum(1 for r in (snapshot.get("refs") or []) if isinstance(r, Mapping) and r.get("role") == "img")
    premature_vision = bool(action is not None and action.get("type") == "visual_triage_shelf" and img_count < 4)
    # Chặn tự bỏ cuộc ("done"): hệ thống tự chuyển phòng khi mở khóa thành công, trả "done" sẽ kết thúc phòng với lỗi AGENT_GAVE_UP
    premature_done = bool(action is not None and action.get("type") == "done")
    if action is not None and not premature_vision and not premature_done:
        return action

    # Lần gọi 2 (tối đa 1 lần retry): yêu cầu sửa đúng định dạng JSON, bật đèn trước khi gọi thị giác, hoặc tiếp tục xử lý thay vì bỏ cuộc
    bad_snippet = ""
    if isinstance(resp, Mapping):
        bad_snippet = str(resp.get("text") or resp.get("raw_text") or resp.get("parsed") or "")[:400]
    allowed_str = ", ".join(sorted(t for t in _VALID_ACTION_TYPES if t != "done"))
    if premature_vision:
        extra_note = (
            "LỖI: Trên trang hiện chưa có đủ ảnh kệ (role='img' < 4), nên KHÔNG được gọi visual_triage_shelf. "
            "Hãy đóng cận cảnh đang mở (nếu có) và bấm nút bật đèn chiếu kệ (hoặc đọc đồ vật còn thiếu) trước."
        )
    elif premature_done:
        extra_note = (
            "LỖI: Phòng hiện tại CHƯA hoàn thành nên TUYỆT ĐỐI KHÔNG được trả {\"type\": \"done\"} (sẽ bị tính tự bỏ cuộc). "
            "Nếu thao tác trước bị từ chối hoặc có cảnh báo, hãy đọc kỹ thông báo lỗi, mở kiểm tra lại đồ vật/tài liệu liên quan "
            "hoặc chọn một hành động khắc phục hợp lệ trên interactive_refs."
        )
    else:
        extra_note = f"Phản hồi trước không đúng định dạng JSON hành động hợp lệ: {bad_snippet}"
    repair_prompt = (
        f"{user_text}\n\n"
        f"[SỬA HÀNH ĐỘNG JSON] {extra_note}\n"
        f"Chỉ trả về DUY NHẤT 1 đối tượng JSON có khóa \"type\" thuộc [{allowed_str}] "
        f"cùng các trường cần thiết (ref/value/region/reason; bắt buộc ghi rõ \"region\" theo <legend> nếu có nút trùng tên), "
        f"không kèm giải thích ngoài JSON."
    )
    retry_resp = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=repair_prompt,
        model=model_name or cheapest_chat_model(),
        reasoning_effort="low" if (premature_vision or premature_done) else "none",
        max_output_tokens=400,
        temperature=0.0,
        send_image=False,
    )
    repaired = _attach_region_if_needed(snapshot, _extract_valid_action(retry_resp))
    if repaired is not None and repaired.get("type") == "done":
        return {"type": "wait", "reason": "tránh tự bỏ cuộc — quan sát lại trang"}
    return repaired
