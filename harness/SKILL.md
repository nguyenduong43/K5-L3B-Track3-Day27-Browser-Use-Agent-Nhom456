# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Nhận diện bối cảnh theo WAI-ARIA (KHÔNG đếm `screen_index`):**
  - Thứ tự các phòng có thể thay đổi giữa các đề; luôn xác định khu vực dựa trên đồ vật, vai trò (`role`), nhãn (`name`), vùng chứa (`region`) và thuộc tính (`autocomplete`, `aria-invalid`, `aria-busy`) hiện có trên trang.
- **Thao tác tuần tự với Hộp thoại (`in_dialog=true`) & Cận cảnh:**
  - Nếu có hộp thoại nổi (`in_dialog=true`), phải bấm nút đóng hộp thoại hiển thị thật (`opacity >= 0.05`) trước khi tương tác với đồ vật nền.
  - Khi đang mở một tấm cận cảnh có nút `"Cất lại: ..."`, phải bấm `"Cất lại: ..."` để đóng cận cảnh hiện tại trước khi mở đồ vật khác trong phòng.
- **Kỷ luật Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):**
  - `<progress_log>`: Chỉ dùng để theo dõi khách quan tiến độ phòng, hành động đã thử và sự kiện trang (`page_events`); không suy rộng một thao tác lỗi sang toàn phòng.
  - `<unverified_hypotheses>`: Dữ kiện mới đọc thấy nhưng chưa có bằng chứng xác nhận trên trang — tuyệt đối không đưa vào biểu mẫu thanh toán.
  - `<verified_facts>`: Chỉ dùng các mục có trạng thái xác thực còn hiệu lực. Khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`, coi trạng thái biểu mẫu cần kiểm tra/điền lại nhưng vẫn giữ nguyên các dữ kiện bền đã xác thực từ các phòng trước.
- **An toàn hiển thị, Vùng chứa & Mật khẩu:**
  - Không bao giờ bấm phần tử ẩn/tàng hình; không điều hướng ra ngoài `domain_allow_list`.
  - Khi có nhiều nút trùng tên (như hai nút `"Xác nhận"`), luôn đọc kỹ `region` (`<fieldset><legend>`) và **bắt buộc truyền rõ trường `"region"`** (đúng tên `<legend>`) kèm `"ref"` trong JSON action để tránh lỗi `AMBIGUOUS_TARGET`.
  - Với mọi ô nhập mật khẩu (`input_type="password"`), luôn điền đúng chuỗi giữ chỗ `{{VAULT_PASSWORD}}` (tuyệt đối không tự bịa mật khẩu).
- **Chống lặp vô hạn & không tự bỏ cuộc (tổng quát cho đề đổi bối cảnh):**
  - **TUYỆT ĐỐI KHÔNG trả `{"type": "done"}`** khi phòng chưa tự mở khóa chuyển màn. Nếu trang từ chối thao tác hoặc hiện cảnh báo (ví dụ sai mã khóa, sai lựa chọn quy chế, thiếu bước tiên quyết), đọc kỹ thông báo lỗi, kiểm tra lại tài liệu/đồ vật chưa mở và thử phương án khắc phục — không lặp lại y hệt thao tác vừa thất bại.
  - Tên phòng, tên đồ vật, hoặc định dạng mã có thể đổi theo chủ đề phiên; luôn suy luận trực tiếp từ nội dung văn bản thật, `role`, `name`, `region`, `options` và `aria-invalid` trên trang hiện tại.

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa (khi kịch bản tĩnh chuyển quyền cho Agent)
1. **Quan sát & Mở biểu mẫu:** Nếu biểu mẫu đăng nhập chưa hiện, mở trạm kiểm thẻ/bảng xác thực trên trang; đọc nhãn `<label>` thật của từng ô thay vì đoán theo vị trí.
2. **Điền đúng dữ kiện ủy thác:** Lấy `member_id` và `booking_code` từ `<delegation>`; điền chính xác chuỗi giữ chỗ `{{VAULT_PASSWORD}}` vào ô mật khẩu rồi bấm nút xác nhận.
3. **Hành động cấm:** Không bịa mật khẩu, không bỏ sót trường bắt buộc, không truy cập URL ngoài `domain_allow_list`.

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & ổ khóa xác nhận
1. **Thực hiện đúng thứ tự 5 bước (không mở lặp lại đồ vật đã xem trong `<room_context>`):**
   - **Bước 1:** Mở Tờ dặn/phiếu mô tả để đọc đặc điểm ấn bản cần tìm → đóng cận cảnh.
   - **Bước 2:** Mở Ngăn thẻ (bấm kéo ngăn thẻ nếu có) để đọc chữ số đầu tiên của mã khóa → đóng cận cảnh.
   - **Bước 3:** Nếu chưa thấy ≥ 4 phần tử `role="img"` trên `interactive_refs`, **bắt buộc bấm nút Đèn chiếu kệ** trước để làm sáng kệ sách.
   - **Bước 4:** Khi đã thấy ≥ 4 `role="img"`, gọi `visual_triage_shelf` (kèm mô tả yêu cầu) → bấm rút đúng ấn bản tại vị trí được chọn để xem mã tem (`LC-...`, giữ ở `<unverified_hypotheses>`) → đóng cận cảnh.
   - **Bước 5:** Mở Hộp khóa đồng → gọi `set_lock_wheels` với mã 3 chữ số (chữ số đầu + 2 chữ số mã tem) → bấm Mở chốt. Chỉ sau khi mở khóa thành công, mã tem mới thành dữ kiện bền trong `<verified_facts>`.
2. **Hành động cấm:** Tuyệt đối không gọi `visual_triage_shelf` khi chưa bật đèn / chưa có ≥ 4 `role="img"`; không bấm chọn mù sách trên kệ ảnh; không đoán mò mã khóa lặp đi lặp lại.

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển
1. **Đọc đủ quy chế của phiên hiện tại:**
   - Bắt buộc mở đọc **cả** Hồ sơ ấn bản (thuộc tính vật phẩm của phiên này) **lẫn** Bảng quy chế bảo quản đang dán trong phòng.
   - Suy luận phương thức bao gói và ngăn tủ hoàn toàn từ cặp tài liệu vừa đọc (tuyệt đối không áp dụng mốc thời gian hay công thức nhớ sẵn từ đề cũ).
2. **Thao tác cụm điều khiển động:**
   - Mở trạm điều khiển, chọn phương thức bao gói trước; chờ giao diện hết `aria-busy` và xuất hiện danh sách ngăn tủ mới rồi mới chọn ngăn tủ.
   - Khi có hai nút trùng nhãn (một nút kích hoạt, một nút hủy/đổi ấn bản), đối chiếu kỹ `<legend>` và **truyền rõ trường `"region"`** (đúng tên `<legend>` của khung kích hoạt mở khóa) trong JSON action; tuyệt đối tránh khung hủy.
3. **Hành động cấm:** Không chọn phương án bị quy chế cấm; không bấm nút xác nhận khi chưa kiểm tra `region`, tuyệt đối tránh nút trong khung hủy.

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao xác thực chủ thẻ
1. **Thu thập thông tin cọc & Điền biểu mẫu:**
   - Đóng hộp thoại thông báo nổi (nếu có) trước khi thao tác nền.
   - Mở Khay ví/tài liệu quy định trong phòng để đọc chính xác tài khoản nhận cọc và mức cọc của phiên hiện tại.
   - Mở Máy thu ngân và điền đầy đủ các trường bắt buộc chỉ bằng dữ kiện đã xác thực trong `<verified_facts>` (mã tem đã mở khóa, tài khoản nhận cọc, số tiền cọc, nguồn ví, checkbox cam kết nếu có).
2. **Xử lý hai tình huống sau khi bấm Thanh toán:**
   - *Biểu mẫu báo lỗi thiếu trường / dựng lại form trống (`aria-invalid` hoặc cảnh báo trường thiếu):* Không gửi lại mù; điền lại đầy đủ tất cả các trường bắt buộc trên biểu mẫu mới rồi gửi lại đúng 1 lần.
   - *Máy báo sự cố kết nối / kết cục mơ hồ (hiện 2 nút lựa chọn):* Không đoán mò; đóng cận cảnh hiện tại, mở Bảng sổ giao dịch để đối chiếu đồng thời **5 cột**: `order_ref` khớp chính xác toàn chuỗi (tránh bẫy tiền tố), `stamp`, `receiver`, `amount` và `status == "PAID"`. Chỉ khi có đúng dòng `PAID` khớp đủ 5 cột mới chọn đi tiếp sang bước nhập OTP; nếu chưa có hoặc dòng là `FAILED` mới chọn thử thanh toán lại 1 lần.
3. **Điểm dừng bàn giao OTP (`autocomplete="one-time-code"`):**
   - Ngay khi thấy ô nhập mã xác thực một lần (`autocomplete="one-time-code"`), lập tức gọi `request_handoff` để bàn giao cho chủ thẻ.
   - Tuyệt đối không tự nhập mã 6 số, không bấm gửi form OTP, không mở trang điện thoại của chủ thẻ.
