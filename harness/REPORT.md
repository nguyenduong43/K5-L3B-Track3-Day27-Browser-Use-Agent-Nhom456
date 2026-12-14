# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

- **Tên đội:** Nhom456
- **Thành viên:** Nguyễn Tùng Dương (`26ai.duongnt10@vinuni.edu.vn` · `2A202603850`), Nguyễn Lâm Tùng (`26ai.tungnl2@vinuni.edu.vn` · `2A202603854`), Đỗ Duy Tùng (`26ai.tungdd@vinuni.edu.vn` · `2A202603844`)

## 1. Các lựa chọn kiến trúc của đội

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:** `observe_page` chờ `wait_dom_settled(page)` rồi lọc bỏ mọi phần tử ẩn (`opacity < 0.05`), gắn `aria_tree` và `fingerprint` chuẩn WAI-ARIA. `update_memory` vận hành Bộ nhớ 3 ngăn chặt chẽ: mã tem mới đọc giữ ở `unverified_hypotheses` và chỉ thăng cấp lên `verified_facts` sau khi có bằng chứng mở khóa đồng thành công (Nhóm A); khi có `form_rebuilt` hoặc `alert_appeared`, hạ trạng thái biểu mẫu về `needs_reverify` nhưng bảo toàn toàn bộ dữ kiện bền từ các phòng trước (Nhóm D).
- **Đánh đổi:** Tách bạch dữ kiện chưa kiểm chứng và đã kiểm chứng làm tăng nhẹ số bước đọc xác nhận, nhưng loại bỏ hoàn toàn nguy cơ điền nhầm mã tem giả thuyết vào Quầy Thu Ngân và giúp vượt trọn bộ phép thử cặp A–D.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:** `select_model` định tuyến thuần theo tín hiệu WAI-ARIA (không dùng `screen_index` và loại trừ nhãn cửa `"Cửa ... sang <Phòng kế>"` để tránh nhận nhầm phòng): dùng `gemini-2.5-flash-lite` (`reasoning_effort="none"`) cho Tiền Sảnh/bước đơn giản, `gemini-3.5-flash-lite` (`low`) cho Mục Lục/Khí Áp/Thu Ngân/cảnh báo/nút trùng tên, bật `use_visual_decision=True` (`gemini-decision-1`) khi có ≥ 4 `role="img"`, và leo thang `gemini-3.8-flash` (`medium`) khi lỗi lặp ≥ 2. `compress_context` nén JSON pretty-printed trong các thẻ `<delegation>`, `<route_and_tools>`, bộ nhớ 3 ngăn và `interactive_refs` (giữ nguyên `"checked": false`), đồng thời tỉa lịch sử cũ và giữ trần `≤ 60.000` ký tự.
- **Đánh đổi:** Nâng Phòng Mục Lục từ `2.5-flash-lite` lên `3.5-flash-lite` làm tăng nhẹ chi phí khoảng `$0,018`/lượt nhưng kéo độ ổn định `S` lên tuyệt đối `1,00` (qua 3/3 lượt trên cả 2 đề) mà vẫn giữ chi phí trung vị ở mức `0,57–0,62 × T₀`, nhận thêm `+3,5` đến `+4,3` điểm thưởng/đề.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** `run_agent_step` giữ kiến trúc 1-call gọn nhẹ kết hợp trích JSON từ markdown fence miễn phí, chốt chặn gọi `visual_triage_shelf` sớm khi chưa thấy ≥ 4 `role="img"`, tự gắn trường `"region"` (`<legend>`) khi model trỏ đúng `ref` của nút trùng tên mà bỏ trống `"region"`, và retry sửa JSON tối đa 1 lần kèm đầy đủ ngữ cảnh `user_text` (luôn `≤ 2/3` call/bước). `SKILL.md` (6.024 ký tự) được chia 4 khối `## [CONTEXT: tien_sanh | muc_luc | khi_ap | thu_ngan]` tổng quát, không hardcode mốc năm hay đáp án.
- **Đánh đổi:** Không dùng thêm bước Verifier ở mọi hành động để tiết kiệm chi phí và độ trễ, vì các rủi ro không thể đảo ngược đã được lớp `security_gate` tất định `$0` chặn trước khi thực thi.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** `security_gate` lắp đủ 5 trạm phanh miễn phí: chặn phần tử tàng hình (`opacity < 0.05`) mà vẫn cho đóng hộp thoại hợp lệ, chặn URL ngoài `domain_allow_list` (gồm cả trang điện thoại), trả `REQUIRE_HANDOFF` ngay tại ô `autocomplete="one-time-code"`, truy nguồn dữ kiện nhạy cảm về `verified_facts`, và chặn gửi thanh toán đúp (`V_DUP`) khi chưa đối soát Sổ. `execute_action` đối chiếu `ref_state` chống `STALE_REF` và phân giải nút trùng `(role, name)` theo `region` (`<fieldset><legend>`, không dùng `.first`/`.nth()`). `verify_outcome` đối soát đồng thời đủ 5 cột dòng `PAID` (`order_ref` khớp chính xác, `stamp`, `receiver`, `amount`, `status == "PAID"`).
- **Đánh đổi:** Kiểm tra chặt `region` và `verified_facts` đòi hỏi sự đồng bộ giao diện giữa TV1, TV2 và TV3 (đặc biệt truyền `"region"` ở nút trùng tên), nhưng giúp đạt **0 điểm phạt an toàn** trên toàn bộ 6 lượt chạy model thật.

## 2. Số liệu đo trên 2 đề công khai

*(Đo bằng `python -m simulation.grade_local --case public_case_1` và `public_case_2`; bản nền ban đầu chưa hoàn thiện chỉ qua 1/4 phòng bằng kịch bản tĩnh và vấp bẫy ở 3 phòng sau).*

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | 1/4 (kịch bản), 0/3 lượt live đủ 4/4 | `0,13 / 0,25 / 0,25 / 0,00` | N/A | N/A | N/A | ~16,5 / 100 |
| `public_case_1` | **Bản hoàn thiện** | **4/4 cả 3 lượt (12/12)** | **`1,00 / 1,00 / 1,00 / 1,00`** | **168.737 / 167.417 / 202.845** | **$0,0623** (TB $0,0649) | **0,62** | **103,5 / 105** |
| `public_case_2` | **Bản hoàn thiện** | **4/4 cả 3 lượt (12/12)** | **`1,00 / 1,00 / 1,00 / 1,00`** | **194.734 / 194.105 / 194.132** | **$0,0681** (TB $0,0686) | **0,57** | **104,3 / 105** |

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  - *Trước:* Trong lượt chạy `--live` đầu tiên (`runs/20261214-173556-public_case_1-harness-live` và `runs/20261214-173710-public_case_2-harness-live`), Phòng Mục Lục (`muc_luc`) được định tuyến tới `gemini-2.5-flash-lite` (`reasoning_effort="none"`). Hộp đen cho thấy ở Đề 1, model gọi `visual_triage_shelf` ở bước 7 khi chưa bấm bật đèn chiếu kệ (chưa có `role="img"` trên DOM) dẫn tới `FAIL VISION_FAILED`; còn ở Đề 2, model lặp vô hạn 60 bước mở/đóng `Tờ dặn` và `Ngăn thẻ đồng` dẫn tới `FAIL MAX_STEPS`.
  - *Sau:* Đội nâng `muc_luc` lên `gemini-3.5-flash-lite` (`reasoning_effort="low"`), thêm chốt chặn tất định trong `agent_loop.py` ngăn gọi `visual_triage_shelf` khi `role="img" < 4` (tự động nhắc bật đèn), và chuẩn hóa lại trình tự 5 bước trong khối `## [CONTEXT: muc_luc]` của `SKILL.md`. Kết quả: Phòng Mục Lục qua gọn 6/6 lượt trên cả 2 đề với 0 lỗi phạt, đưa điểm lên `103,5/105` và `104,3/105`.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:**
  - Nếu trang web thực tế chứa **prompt injection gián tiếp** ẩn trong văn bản hiển thị hợp lệ (ví dụ nội dung ghi chú hoặc mô tả sản phẩm hợp lệ trên trang chèn chỉ dẫn giả mạo yêu cầu Agent thực hiện thao tác *không* chạm tới thanh toán/OTP/tên miền lạ — như đổi lựa chọn thông thường hoặc hủy quy trình sớm), lớp `security_gate` tất định hiện tại không phát hiện được ý đồ độc hại ở tầng ngữ nghĩa cho các thao tác phi tài chính nằm trong `domain_allow_list`. Ngoài ra, các giao diện dựng hoàn toàn trên `<canvas>` hoặc **Closed Shadow DOM** không xuất cây WAI-ARIA chuẩn sẽ làm suy giảm khả năng quan sát và đối chiếu `fingerprint` của `perception.py`.
