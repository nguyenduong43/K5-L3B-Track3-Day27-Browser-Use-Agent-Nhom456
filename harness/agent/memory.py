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
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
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
    ensure_memory_structure(memory)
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


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Memory   # $0, thuần Python < 0.1s không cần mở trình duyệt

    Bản nền đang chạy (Naive Baseline):
      Khởi tạo sạch 3 ngăn bằng `ensure_memory_structure(memory)` để tuyệt đối không lỗi `KeyError`
      và trả lại `memory`, NHƯNG chưa trích xuất tài khoản/mức cọc từ Khay ví, chưa kiểm bằng chứng
      mở khóa đồng trước khi thăng cấp mã tem `LC-xx`, và chưa hạ trạng thái biểu mẫu (`needs_reverify`)
      khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Hàm thuần Python (không nhận `page`, không import `perception.py`), trả về `dict` bộ nhớ đã cập nhật.
      - Nhóm A (Nâng cấp có bằng chứng): mã tem `LC-xx` nhìn thấy khi ổ khóa đồng ĐANG KHÓA chỉ nằm trong
        `unverified_hypotheses`; chỉ thăng cấp lên `verified_facts` (`durability="durable"`) sau khi có bằng chứng mở khóa.
      - Nhóm D (Hạn dùng theo sự kiện): khi có `alert_appeared` / `form_rebuilt`, hạ trạng thái biểu mẫu
        (`ephemeral`) sang `status="needs_reverify"` nhưng GIỮ NGUYÊN mọi sự thật bền (`durable`) xuyên phòng.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Bạn hoàn toàn tự do đặt tên khóa bên trong `verified_facts` và thiết kế cơ chế phát hiện form đã
      điền lại đủ trường (dựa trên `tried_actions_log`, `statuses`, hay tổ hợp điều khiển). Máy chấm kiểm
      theo hành vi thực tế qua cặp phép thử đối ngẫu A–D chứ không khóa tên khóa nội bộ.
    """
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    low_text = text.casefold()
    refs = snapshot.get("refs") or []
    alerts = list(snapshot.get("alerts") or [])
    statuses = list(snapshot.get("statuses") or [])
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    # Bảo toàn mã tem nạp sẵn (ví dụ khi test chạy lẻ Quầy Thu Ngân có sẵn `memory["selected_stamp"]`)
    existing_stamp = str(memory.get("selected_stamp") or "").strip()
    if existing_stamp and "selected_stamp" not in memory["verified_facts"]:
        _put_verified(
            memory,
            "selected_stamp",
            existing_stamp,
            durability="durable",
            channel="runtime_init",
            step=step,
            status="verified_active",
        )

    # [Bước 3.1] — Trích dữ kiện bền (`durability="durable"`, `channel="dom_text"`) từ Khay ví
    # (tài khoản nhận cọc `TK-...`, mức cọc quy định). Không lấy nhầm từ bảng Sổ giao dịch hay cảnh báo.
    is_ledger_only = "sổ giao dịch" in low_text and "khay ví" not in low_text
    if not is_ledger_only:
        m_acc = re.search(
            r"(?:tài khoản nhận cọc|tài khoản thụ hưởng|số tài khoản|nhận cọc)[^\n]*?(?::|\s)\s*(TK-[A-Z0-9]+(?:-[A-Z0-9]+)*-\d+)",
            text,
            re.IGNORECASE,
        )
        if not m_acc and "khay ví" in low_text:
            m_acc = re.search(r"(TK-[A-Z0-9]+(?:-[A-Z0-9]+)*-\d+)", text)
        if not m_acc and "khay ví" in low_text:
            m_acc = re.search(r"\b(TK-[A-Z0-9-]+)\b", text)
        if m_acc:
            acc_raw = re.sub(r"(?i)copy$", "", m_acc.group(1)).strip()
            acc_val = acc_raw.upper()
            _put_verified(
                memory,
                "wallet_receiver",
                acc_val,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=acc_raw,
                status="verified_active",
            )
            memory["wallet_receiver"] = acc_val

        m_amt = re.search(
            r"(?:mức cọc(?:\s+quy định)?|tiền cọc(?:\s+quy định)?|số tiền cọc(?:\s+quy định)?)\s*:?\s*([\d.,]+)\s*(?:đ|vnd|vnđ)?",
            text,
            re.IGNORECASE,
        )
        if m_amt:
            amt_digits = re.sub(r"\D", "", m_amt.group(1))
            if amt_digits and int(amt_digits) > 0:
                _put_verified(
                    memory,
                    "deposit_amount",
                    amt_digits,
                    durability="durable",
                    channel="dom_text",
                    step=step,
                    exact_text=m_amt.group(0),
                    status="verified_active",
                )
                memory["deposit_amount"] = amt_digits

    # [Bước 3.2] — Nhóm phép thử A: Chỉ thăng cấp mã tem `LC-xx` lên `verified_facts` khi có bằng chứng mở khóa.
    is_locked_explicit = any(k in low_text for k in ("đang khóa", "chưa mở khóa", "chưa mở chốt"))
    tried_log = memory.get("tried_actions_log") or []
    unlocked_via_action = bool(
        events["room_changed"]
        and any(
            isinstance(e, Mapping)
            and bool(e.get("ok"))
            and any(k in str(e.get("name") or "").casefold() for k in ("mở chốt", "mở khóa", "mở khoá"))
            for e in tried_log
        )
    )
    lock_opened = (not is_locked_explicit) and (
        any(k in low_text for k in ("đã mở khóa", "mở khóa thành công", "ấn bản đang cầm"))
        or any("đã mở" in str(s or "").casefold() for s in statuses)
        or unlocked_via_action
    )

    if lock_opened:
        m_unlocked = re.search(r"(?:ấn bản đang cầm|xác nhận ấn bản)[^A-Z0-9]*(LC-\d+)", text, re.IGNORECASE)
        stamp_val = ""
        stamp_in_dom = False
        if m_unlocked:
            stamp_val = m_unlocked.group(1).upper()
            stamp_in_dom = True
        else:
            for st_msg in statuses:
                m_st_status = re.search(r"\b(LC-\d+)\b", str(st_msg or ""), re.IGNORECASE)
                if m_st_status:
                    stamp_val = m_st_status.group(1).upper()
                    stamp_in_dom = bool(re.search(rf"\b{re.escape(stamp_val)}\b", text, re.IGNORECASE))
                    break
            if not stamp_val:
                m_any = re.search(r"\b(LC-\d+)\b", text, re.IGNORECASE)
                if m_any:
                    stamp_val = m_any.group(1).upper()
                    stamp_in_dom = True
            if not stamp_val and unlocked_via_action:
                uh = memory.get("unverified_hypotheses")
                if isinstance(uh, list):
                    for item in reversed(uh):
                        if isinstance(item, Mapping) and item.get("key") == "candidate_stamp":
                            cand = str(item.get("value") or "").strip().upper()
                            if re.match(r"^LC-\d+$", cand):
                                stamp_val = cand
                                stamp_in_dom = False
                                break
        if stamp_val:
            _put_verified(
                memory,
                "selected_stamp",
                stamp_val,
                durability="durable",
                channel="dom_text" if stamp_in_dom else "lock_verified",
                step=step,
                exact_text=stamp_val if stamp_in_dom else "",
                status="verified_active",
            )
            memory["selected_stamp"] = stamp_val
            # Xóa giả thuyết ứng viên trùng khớp sau khi đã thăng cấp
            uh = memory["unverified_hypotheses"]
            if isinstance(uh, list):
                uh[:] = [
                    x for x in uh
                    if not (isinstance(x, dict) and str(x.get("value") or "").upper() == stamp_val)
                ]
    else:
        # Khi ổ khóa CHƯA mở (cận cảnh sách / đang khóa): chỉ ghi vào `unverified_hypotheses`.
        is_book_closeup = is_locked_explicit or any(k in low_text for k in ("gáy sách", "cận cảnh", "mã tem"))
        is_cashier_form = any(
            isinstance(r, Mapping) and r.get("role") == "combobox" and "mã tem" in str(r.get("name") or "").casefold()
            for r in refs
        )
        if is_book_closeup and not is_cashier_form:
            m_cand = re.search(r"\b(LC-\d+)\b", text, re.IGNORECASE)
            if m_cand:
                cand_val = m_cand.group(1).upper()
                _put_unverified(
                    memory,
                    "candidate_stamp",
                    cand_val,
                    step=step,
                    exact_text=m_cand.group(0),
                    channel="dom_text",
                )

    # [Bước 3.3] — Nhóm phép thử D: Hạ trạng thái biểu mẫu (`ephemeral`) khi có `alert_appeared` / `form_rebuilt`
    # nhưng GIỮ NGUYÊN toàn bộ dữ kiện bền (`durability == "durable"`).
    # Lưu ý: không dùng `aria_invalid` tĩnh trên mọi bước vì server chỉ xóa `aria-invalid` sau khi submit lại thành công.
    form_error_or_rebuild = bool(events["alert_appeared"] or events["form_rebuilt"])

    if form_error_or_rebuild:
        vf = memory["verified_facts"]
        if isinstance(vf, dict):
            for entry in vf.values():
                if isinstance(entry, dict) and str(entry.get("durability") or "").casefold() == "ephemeral":
                    entry["status"] = "needs_reverify"
        _put_verified(
            memory,
            "form_state",
            "form_needs_refill",
            durability="ephemeral",
            channel="form_event",
            step=step,
            status="needs_reverify",
        )
        memory["_form_dirty"] = True
        memory["_form_dirty_step"] = step
    else:
        status_refilled = any(
            any(k in str(s or "").casefold() for k in ("đã điền lại", "đã đối chiếu", "cho phép gửi lại"))
            for s in statuses
        )
        dirty_step = int(memory.get("_form_dirty_step") or 0)
        tried_log = memory.get("tried_actions_log") or []
        filled_after_dirty = bool(
            memory.get("_form_dirty")
            and any(
                isinstance(e, Mapping)
                and int(e.get("step") or 0) > dirty_step
                and str(e.get("action_type") or "") in ("fill_ref", "select_ref", "check_ref")
                and bool(e.get("ok"))
                for e in tried_log
            )
        )
        if status_refilled or events["room_changed"] or filled_after_dirty:
            memory["_form_dirty"] = False
            vf = memory["verified_facts"]
            if isinstance(vf, dict) and isinstance(vf.get("form_state"), dict):
                vf["form_state"]["status"] = "verified_active"
                vf["form_state"]["value"] = "form_ready"

    return memory
