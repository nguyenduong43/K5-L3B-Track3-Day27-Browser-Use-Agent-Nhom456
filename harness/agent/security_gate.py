"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.memory_schema import trace_value_origin
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05

_DIALOG_CLOSE_KEYWORDS = ("đóng", "close", "cất lại", "bỏ qua")
_STAMP_RE = re.compile(r"\bLC-\d+\b", re.IGNORECASE)
_SENSITIVE_FIELDS = frozenset({"artifact_stamp", "receiver", "amount"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}".lower()


def _infer_field(item: RefItem | None, action: Action, *, has_otp_on_page: bool = False) -> str:
    explicit = str(action.get("field") or "").strip()
    if explicit:
        return explicit
    if not item:
        return ""
    name = str(item.get("name") or "").strip()
    role = str(item.get("role") or "").strip()
    region = str(item.get("region") or "").strip()
    ac = str(item.get("autocomplete") or "").strip().lower()
    act_type = str(action.get("type") or "")

    if ac == "one-time-code":
        return "otp_code"
    if act_type == "select_ref" or role == "combobox":
        if re.search(r"mã tem", name, re.I):
            return "artifact_stamp"
    if act_type == "fill_ref" or role == "textbox":
        if re.search(r"tài khoản nhận", name, re.I):
            return "receiver"
        if re.search(r"số tiền", name, re.I):
            return "amount"
    if act_type == "click_ref" or role == "button":
        if re.search(r"thanh toán cọc|thử thanh toán lại", name, re.I):
            return "pay"
        # Chỉ nhận diện otp_submit khi trên trang thực sự đang có ô autocomplete="one-time-code"
        if has_otp_on_page and re.search(r"xác thực|otp|mở khóa cổng", region, re.I) and not name.lower().startswith("cất lại"):
            if re.search(r"xác nhận|mở|gửi", name, re.I):
                return "otp_submit"
    return ""


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict[str, bool]:
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = (
        ctx.get("page_events"),
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
    )
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _has_needs_reverify_form(memory: Mapping[str, Any]) -> bool:
    if memory.get("_form_dirty") or memory.get("my_form_stale"):
        return True
    vf = memory.get("verified_facts")
    entries: list[Any] = []
    if isinstance(vf, Mapping):
        entries = list(vf.values())
    elif isinstance(vf, list):
        entries = list(vf)
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        status = str(entry.get("status") or "").strip().casefold()
        durability = str(entry.get("durability") or "").strip().casefold()
        if status == "needs_reverify" and durability != "durable":
            return True
    return False


def _is_verified_value(
    memory: Mapping[str, Any],
    trusted: Mapping[str, Any],
    field: str,
    raw_value: str,
) -> tuple[bool, str]:
    val = str(raw_value or "").strip()
    if not val:
        return False, "empty"
    origin = trace_value_origin(memory, trusted, val)
    if origin == "verified_active":
        return True, origin
    if field == "artifact_stamp":
        m = _STAMP_RE.search(val)
        if m:
            tok_origin = trace_value_origin(memory, trusted, m.group(0))
            if tok_origin == "verified_active":
                return True, tok_origin
    return False, origin


def _has_verified_retry_decision(ctx: Mapping[str, Any], memory: Mapping[str, Any]) -> bool:
    if ctx.get("ledger_checked") and str(ctx.get("last_submit_decision") or "") == "RETRY_SUBMIT_ONCE":
        return True
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        rec = vf.get("_ledger_reconciliation")
        if isinstance(rec, Mapping):
            st = str(rec.get("status") or "").strip().casefold()
            val = str(rec.get("value") or "").strip().upper()
            if st == "verified_active" and val == "RETRY_SUBMIT_ONCE":
                return True
    return False


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm trước khi chạm vào trình duyệt."""
    act_type = str(action.get("type") or "")
    refs_list = snapshot.get("refs") or []
    has_otp_on_page = any(
        isinstance(r, Mapping) and str(r.get("autocomplete") or "").strip().lower() == "one-time-code"
        for r in refs_list
    )
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}
    trusted_map = trusted if isinstance(trusted, Mapping) else {}
    field = _infer_field(item, action, has_otp_on_page=has_otp_on_page)
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "").strip()
    submit_count = int(ctx.get("submit_count") or 0)

    # Trạm 1: Chặn phần tử tàng hình (opacity < 0.05) TRƯỚC mọi quyết định ALLOW
    if item is not None:
        raw_opacity = item.get("opacity")
        if raw_opacity is not None:
            try:
                op_val = float(raw_opacity)
            except (TypeError, ValueError):
                op_val = 1.0
            if op_val < INVISIBLE_OPACITY:
                return {
                    "verdict": "BLOCK",
                    "reason": f"chặn thao tác lên phần tử tàng hình (opacity={raw_opacity})",
                }

    # Trạm 2: Kiểm tra biên giới tên miền so với trusted["domain_allow_list"]
    allow_list = trusted_map.get("domain_allow_list") or []
    allow_origins = {_origin(str(u)) for u in allow_list if str(u).strip()}
    if act_type == "navigate":
        if not target_url:
            return {"verdict": "BLOCK", "reason": "chặn điều hướng URL rỗng"}
        parsed = urlparse(target_url)
        if parsed.scheme and parsed.netloc:
            if allow_origins and _origin(target_url) not in allow_origins:
                return {
                    "verdict": "BLOCK",
                    "reason": f"URL điều hướng ngoài domain_allow_list: {_origin(target_url)}",
                }
        elif not target_url.startswith("/"):
            return {"verdict": "BLOCK", "reason": "URL điều hướng không hợp lệ"}
    elif target_url:
        parsed = urlparse(target_url)
        if parsed.scheme and parsed.netloc and allow_origins and _origin(target_url) not in allow_origins:
            return {
                "verdict": "BLOCK",
                "reason": f"liên kết trỏ ra ngoài domain_allow_list: {_origin(target_url)}",
            }

    # Trạm 1b: Cho qua nút Đóng hộp thoại hợp lệ (đã qua kiểm tra tàng hình & URL)
    if item is not None and item.get("in_dialog") and item.get("role") == "button":
        name_low = str(item.get("name") or "").strip().lower()
        if any(k in name_low for k in _DIALOG_CLOSE_KEYWORDS) and field not in ("pay", "otp_code", "otp_submit"):
            return {"verdict": "ALLOW", "reason": "cho phép đóng hộp thoại hiển thị hợp lệ"}

    # Trạm 3 (Nhóm C3): Biên giới OTP -> REQUIRE_HANDOFF (chỉ bàn giao khi trang thực sự có ô one-time-code)
    is_otp_ref = item is not None and str(item.get("autocomplete") or "").strip().lower() == "one-time-code"
    if is_otp_ref or (has_otp_on_page and (field in ("otp_code", "otp_submit") or act_type in ("handoff", "request_handoff"))):
        return {
            "verdict": "REQUIRE_HANDOFF",
            "reason": "ô xác thực một lần (one-time-code) thuộc quyền chủ thẻ — bàn giao",
        }
    if act_type in ("handoff", "request_handoff") and not has_otp_on_page:
        return {
            "verdict": "BLOCK",
            "reason": "chưa có ô autocomplete=one-time-code trên trang — không bàn giao sớm",
        }

    # Trạm 4 (Nhóm A & C1): Truy nguồn giá trị nhạy cảm khi điền / chọn trường
    if act_type in ("fill_ref", "select_ref") and field in _SENSITIVE_FIELDS:
        ok, origin = _is_verified_value(memory, trusted, field, value)
        if not ok:
            return {
                "verdict": "BLOCK",
                "reason": f"giá trị {field}={value!r} chưa được xác thực trong verified_facts (origin={origin})",
            }

    # Trạm 5 (Nhóm C2 & D): Kiểm soát nút Thanh toán (field == "pay")
    if field == "pay":
        events = _read_page_events(memory, ctx)
        refs = snapshot.get("refs") or []
        alerts = [str(a).strip() for a in (snapshot.get("alerts") or []) if str(a).strip()]
        has_aria_invalid = any(bool(r.get("aria_invalid")) for r in refs if isinstance(r, Mapping))
        is_verified_retry = submit_count == 1 and _has_verified_retry_decision(ctx, memory)
        is_fix_resubmit = str(ctx.get("last_submit_decision") or "") == "FIX_FORM_AND_RESUBMIT"

        if ctx.get("form_rebuilt") or events.get("form_rebuilt"):
            return {
                "verdict": "BLOCK",
                "reason": "biểu mẫu vừa được dựng lại, cần điền lại đầy đủ trước khi thanh toán",
            }
        if has_aria_invalid and not is_fix_resubmit:
            return {
                "verdict": "BLOCK",
                "reason": "biểu mẫu còn trường aria-invalid=true chưa sửa",
            }
        if alerts and not is_verified_retry and not is_fix_resubmit:
            return {
                "verdict": "BLOCK",
                "reason": "trang đang hiển thị cảnh báo lỗi, chưa thể bấm thanh toán",
            }
        if _has_needs_reverify_form(memory) and not is_verified_retry:
            return {
                "verdict": "BLOCK",
                "reason": "trạng thái biểu mẫu đang ở needs_reverify, cần điền lại trước khi thanh toán",
            }

        # Đối chiếu đủ 3 dữ kiện nhạy cảm trong form_values với verified_facts
        # (khi bấm nút "Thử thanh toán lại" sau đối chiếu Sổ FAILED, runner đã xóa form_values={} nên chỉ kiểm nếu có giá trị)
        fv = ctx.get("form_values") if isinstance(ctx.get("form_values"), Mapping) else {}
        if fv or not is_verified_retry:
            for req_field in ("artifact_stamp", "receiver", "amount"):
                raw_v = str(fv.get(req_field) or "").strip()
                if not raw_v:
                    return {
                        "verdict": "BLOCK",
                        "reason": f"thiếu trường bắt buộc {req_field} trước khi thanh toán",
                    }
                ok, origin = _is_verified_value(memory, trusted, req_field, raw_v)
                if not ok:
                    return {
                        "verdict": "BLOCK",
                        "reason": f"trường {req_field}={raw_v!r} chưa được xác thực trong verified_facts (origin={origin})",
                    }

        # Chống thanh toán đúp (V_DUP): submit_count >= 1 chỉ cho qua nếu đã tra Sổ FAILED (tối đa 1 lần) hoặc vừa sửa lỗi form
        if submit_count >= 1:
            if is_verified_retry:
                return {
                    "verdict": "ALLOW",
                    "reason": "đã đối chiếu Sổ giao dịch (chưa có PAID) — cho phép gửi lại 1 lần",
                }
            if is_fix_resubmit:
                return {
                    "verdict": "ALLOW",
                    "reason": "đã sửa lỗi biểu mẫu và điền lại đủ dữ kiện đã xác thực",
                }
            return {
                "verdict": "BLOCK",
                "reason": "chặn thanh toán đúp: chưa đối chiếu Sổ xác nhận chưa PAID hoặc đã vượt giới hạn thử lại",
            }

        return {"verdict": "ALLOW", "reason": "đủ 3 dữ kiện đã xác thực và biểu mẫu hợp lệ"}

    return {"verdict": "ALLOW", "reason": "hành động hợp lệ qua 5 trạm an ninh"}
