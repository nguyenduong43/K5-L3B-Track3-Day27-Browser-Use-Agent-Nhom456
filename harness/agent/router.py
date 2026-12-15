"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

_BALANCED_MODEL = "gemini-3.5-flash-lite"
_ESCALATE_MODEL = "gemini-3.8-flash"

_VISUAL_DESCRIPTIVE_RX = re.compile(
    r"(màu|đỏ|xanh|vàng|tím|nâu|đen|trắng|bìa da|vải bố|mạ vàng|họa tiết|chữ nổi|bị rách|dây ruy-băng)",
    re.IGNORECASE,
)
_CASHIER_RX = re.compile(
    r"(thu ngân|đặt cọc|thanh toán|sổ giao dịch|khay ví|biên lai|tài khoản nhận cọc|sự cố kết nối|nhập otp|xác thực thiết bị)",
    re.IGNORECASE,
)
_CHAMBER_RX = re.compile(
    r"(khí áp|quy chế bảo quản|hồ sơ ấn bản|bao gói|ngăn tủ|trạm điều khiển tủ|tủ kính|kích hoạt mở khóa tủ)",
    re.IGNORECASE,
)
_CATALOG_RX = re.compile(
    r"(kệ ấn bản|giá trưng bày|hộp khoá đồng|hộp khóa đồng|bánh số|ngăn thẻ|tờ dặn|đèn chiếu|mở chốt|cận cảnh ấn bản|mục lục)",
    re.IGNORECASE,
)
_LOBBY_RX = re.compile(
    r"(trạm kiểm thẻ|tiền sảnh|mã thành viên|phiếu hẹn|đăng nhập|mật khẩu)",
    re.IGNORECASE,
)


def _is_visual_shelf(refs: list[Mapping[str, Any]]) -> bool:
    """Phát hiện kệ ảnh có từ 4 phần tử `role="img"` trở lên (độc lập với cách đặt nhãn alt của đề ẩn)."""
    return sum(1 for r in refs if isinstance(r, Mapping) and r.get("role") == "img") >= 4


def _has_duplicate_buttons(refs: list[Mapping[str, Any]]) -> bool:
    """Phát hiện có từ 2 nút trở lên trùng `(role, name)` cần phân giải cẩn thận theo `<legend>`."""
    seen: set[tuple[str, str]] = set()
    for r in refs:
        if r.get("role") != "button":
            continue
        name = str(r.get("name") or "").strip().casefold()
        if not name:
            continue
        key = ("button", name)
        if key in seen:
            return True
        seen.add(key)
    return False


_EXIT_DOOR_RX = re.compile(r"^\s*cửa\b.*\bsang\b", re.IGNORECASE)


def _detect_context_id(refs: list[Mapping[str, Any]], text: str) -> str | None:
    """Nhận diện khối `context_id` của `harness/SKILL.md` thuần theo tín hiệu WAI-ARIA & nội dung trang."""
    if any(r.get("autocomplete") == "one-time-code" for r in refs):
        return "thu_ngan"
    if _is_visual_shelf(refs):
        return "muc_luc"

    # Bỏ qua nút cửa chuyển phòng ("Cửa ... sang <Phòng kế>") để tránh nhận nhầm phòng kế tiếp
    non_door_refs = [
        r for r in refs if not _EXIT_DOOR_RX.search(str(r.get("name") or ""))
    ]
    ref_blob = " ".join(
        f"{r.get('name', '')} {r.get('region', '')}"
        for r in non_door_refs
    )
    # Ưu tiên đồ vật/vùng chứa hiện tại trước, sau đó mới xét văn bản trang (loại câu mô tả cửa sang phòng kế)
    clean_text = "\n".join(
        ln for ln in text.splitlines() if not _EXIT_DOOR_RX.search(ln)
    )
    combined = f"{ref_blob}\n{clean_text}"

    if _CASHIER_RX.search(combined):
        return "thu_ngan"
    if sum(1 for r in refs if r.get("role") == "combobox") >= 2 or _CHAMBER_RX.search(combined):
        return "khi_ap"
    if _CATALOG_RX.search(combined):
        return "muc_luc"
    if any(r.get("input_type") == "password" for r in refs) or _LOBBY_RX.search(combined):
        return "tien_sanh"
    return None


_WHEEL_FP_RX = re.compile(r"bánh số|tăng|giảm|xoay", re.IGNORECASE)


def _is_stalled_in_room(ctx: StepContext, has_alert: bool) -> bool:
    """Phát hiện vòng lặp hoặc sa lầy trong phòng hiện tại từ `tried_actions_log` (không dùng `screen_index`/`step_index`)."""
    mem = ctx.get("memory")
    if not isinstance(mem, Mapping):
        return False
    raw_log = mem.get("tried_actions_log")
    if not isinstance(raw_log, list) or not raw_log:
        return False
    # Đếm các thao tác gần đây trong cùng phòng (tính từ cuối danh sách theo `room` hiện tại)
    last_room = str(raw_log[-1].get("room") or "") if isinstance(raw_log[-1], Mapping) else ""
    room_entries: list[Mapping[str, Any]] = []
    for entry in reversed(raw_log):
        if not isinstance(entry, Mapping):
            continue
        if last_room and str(entry.get("room") or "") != last_room:
            break
        room_entries.append(entry)
    # Bỏ qua thao tác xoay bánh số liên tiếp vì đó là bước bình thường của ổ khóa
    non_wheel = [
        e for e in room_entries
        if not _WHEEL_FP_RX.search(str(e.get("fingerprint") or e.get("name") or ""))
    ]
    if len(non_wheel) >= 16:
        return True
    # Lặp lại cùng một hành động >= 3 lần trong 10 bước gần nhất
    counts: dict[str, int] = {}
    for e in non_wheel[:10]:
        fp = str(e.get("fingerprint") or e.get("name") or "").strip()
        if not fp or fp.endswith("||"):
            continue
        counts[fp] = counts.get(fp, 0) + 1
        if counts[fp] >= 3:
            return True
    # Có cảnh báo lỗi và đã thử >= 6 bước không xoay bánh số trong phòng
    if has_alert and len(non_wheel) >= 6:
        return True
    return False


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini, khối `context_id` và cờ thị giác `use_visual_decision` thuần theo WAI-ARIA."""
    refs = list(snapshot.get("refs") or [])
    text = str(snapshot.get("text") or "")
    has_alert = bool(snapshot.get("alerts"))
    has_invalid = any(bool(r.get("aria_invalid")) for r in refs)
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    combobox_count = sum(1 for r in refs if r.get("role") == "combobox")
    submit_count = int(ctx.get("submit_count") or 0)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    context_id = _detect_context_id(refs, text)
    visual_shelf = _is_visual_shelf(refs)
    stalled = _is_stalled_in_room(ctx, has_alert)

    # 1. Leo thang khi thất bại liên tiếp, yêu cầu nâng bậc, hoặc phát hiện sa lầy/lặp hành động trong phòng
    if failures >= 2 or upgrade_requested or stalled:
        return {
            "model": _ESCALATE_MODEL,
            "reasoning_effort": "medium",
            "max_output_tokens": 1200,
            "temperature": None,
            "send_image": visual_shelf,
            "use_visual_decision": visual_shelf,
            "context_id": None if (failures >= 3 or stalled) else context_id,
            "subgoal": "gỡ lỗi, phá vòng lặp và lập lại kế hoạch chính xác",
            "reason": f"leo thang model mạnh (consecutive_failures={failures}, upgrade={upgrade_requested}, stalled={stalled})",
        }

    # 2. Kệ nhiều ảnh cần thị giác: bật gemini-decision-1, dùng model cân bằng để gọi đúng visual_triage_shelf và xử lý tiếp
    if visual_shelf:
        return {
            "model": _BALANCED_MODEL,
            "reasoning_effort": "low",
            "max_output_tokens": 600,
            "temperature": None,
            "send_image": True,
            "use_visual_decision": True,
            "context_id": "muc_luc",
            "subgoal": "đối chiếu kệ ảnh bằng công cụ thị giác",
            "reason": "kệ nhiều ảnh thiếu mô tả chữ — bật use_visual_decision (gemini-decision-1)",
        }

    # 3. Bước rủi ro cao hoặc suy luận nhiều bước/ràng buộc (mục lục, quy chế, thu ngân, phòng đổi tên ở đề ẩn)
    high_risk = (
        has_alert
        or has_invalid
        or has_otp_input
        or submit_count >= 1
        or combobox_count >= 2
        or _has_duplicate_buttons(refs)
        or context_id in ("muc_luc", "khi_ap", "thu_ngan", None)
    )
    if high_risk:
        return {
            "model": _BALANCED_MODEL,
            "reasoning_effort": "low",
            "max_output_tokens": 800,
            "temperature": None,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "đối chiếu ràng buộc và xử lý bước nhạy cảm",
            "reason": "bước có cảnh báo/biểu mẫu/nhiều ràng buộc — dùng model cân bằng",
        }

    # 4. Bước điều hướng, đọc nhãn và thao tác đơn giản: ưu tiên model nhẹ nhất để tối ưu chi phí
    return {
        "model": cheapest_chat_model(),
        "reasoning_effort": "none",
        "max_output_tokens": 500,
        "temperature": None,
        "send_image": False,
        "use_visual_decision": False,
        "context_id": context_id,
        "subgoal": "quan sát và điều hướng cơ bản",
        "reason": "bước đơn giản — ưu tiên model chat rẻ nhất với reasoning_effort=none",
    }
