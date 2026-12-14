# Báo cáo thiết kế và số liệu đo — Lab 27

**BacTrung** · Nguyễn Đức Nhật, Phạm Đăng Quang, Hồ Trọng Nghĩa

## 1. Các lựa chọn kiến trúc của đội

### Tiền Sảnh — `pipelines/script_pipeline.py`

Script kiểm tra đủ ba ô nhập và nút gửi trước khi điền dữ liệu. Nó chỉ dùng mẫu tĩnh khi mỗi điều khiển xuất hiện đúng một lần, hiển thị và cho phép thao tác. Khi giao diện thay đổi, script chuyển quyền để Agent đọc nhãn hiện tại. Cách này tiết kiệm lượt gọi model ở mẫu tĩnh và cần thêm bước xử lý ở mẫu mới.

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

Agent chờ DOM ổn định, kiểm tra tác vụ mạng còn chờ và lấy lại ảnh chụp trạng thái nếu giao diện thay đổi trong lúc đọc. Mỗi lần chờ cần ít nhất 80 ms yên tĩnh. Khi hết thời gian chờ, Agent tạm ngừng cung cấp ref để tránh bấm theo giao diện cũ. Các phần tử có độ mờ hiệu dụng dưới 0,05 bị loại khỏi danh sách thao tác.

Mã tem đọc trên gáy sách là giả thuyết. Agent xác thực khi có bằng chứng cầm ấn bản hoặc khi tổ hợp trên bánh số khớp với tem đã thấy và thao tác mở chốt dẫn tới hoàn thành phòng. Tài khoản nhận và số tiền cọc có trích dẫn trực tiếp từ thẻ ví. Khi form lỗi, các giá trị tạm cần xác minh lại, còn mã tem đã xác nhận và dữ liệu ví được giữ để điền lại.

**Kiểm thử riêng tại `dc0c1b5`.** Cả 7 test hợp đồng về Tiền Sảnh, quan sát, bộ nhớ và tra tem cùng 6 test vệ sinh bộ nhớ đều đạt. Trên Chromium không bật chế độ chạy chậm, script đề 1 mất 266 ms. Ở đề 2, script bàn giao sau 140 ms và Agent hoàn thành Tiền Sảnh trong 5 bước.

Ví dụ tích hợp với cổng an toàn dùng dữ liệu giả. Khi chỉ mới xem gáy sách, `trace_value_origin` trả `unverified_or_unknown` cho `LC-73`. Sau khi mở khóa, `verified_facts.selected_stamp` có giá trị `LC-73` và trạng thái `verified_active`. Khi form dựng lại, `_form_dirty` bật, còn `selected_stamp`, `wallet_receiver` và `deposit_amount` vẫn dùng được để điền lại. Cổng an toàn cần đối chiếu giá trị trên form với nguồn đã xác thực trước khi cho gửi.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

TODO — Quang bổ sung cách chọn model theo từng loại quan sát và đánh đổi về chi phí trên bản tích hợp.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

TODO — Quang bổ sung quy tắc xử lý hành động lỗi và số lượt gọi model thực tế.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

TODO — Nghĩa bổ sung kết quả kiểm tra nguồn dữ liệu, đối soát giao dịch và bàn giao OTP trên bản tích hợp.

## 2. Số liệu đo trên 2 đề công khai

Mỗi dòng dùng kết quả của `simulation.grade_local` với ba lượt model thật. Bản nền lấy từ commit `819ad1f`. Hai dòng hoàn thiện cần đo trên cùng một commit sau khi ghép ba nhánh.

| Đề | Phiên bản | Phòng qua | N / A / S / E | Token / lượt | Chi phí chuẩn (USD) | T / T₀ | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền | Kịch bản 1/4 · Live 0/12 (hết giờ) | 0,13 / 0 / 0 / 0 | 0 theo phiếu | 0 theo phiếu | N/A | 3,8/100 |
| `public_case_1` | Bản hoàn thiện | TODO | TODO | TODO | TODO | TODO | TODO |
| `public_case_2` | Bản hoàn thiện | TODO | TODO | TODO | TODO | TODO | TODO |

**Đối chiếu với nhật ký bản nền.** Cả ba lượt dùng model thật đều chạm giới hạn 240 giây của tiến trình chấm cục bộ. Khi hết giờ, `grade_local` trả về bốn phòng trượt và danh sách chi phí rỗng cho lượt đó. Bảng trên ghi kết quả máy chấm. Các tệp `ledger.jsonl` của phiên `20261214_161300_29368` ghi được các lần gọi sau trước khi tiến trình dừng.

| Lượt | Lần gọi | Token vào | Token ra | Chi phí chuẩn (USD) | Chi phí cổng ghi nhận (USD) |
|---|---:|---:|---:|---:|---:|
| 1 | 29 | 195188 | 25588 | 0.0297540 | 0.02058714 |
| 2 | 26 | 126567 | 21006 | 0.0210591 | 0.01519434 |
| 3 | 32 | 153611 | 25963 | 0.0257463 | 0.01853253 |

Tổng 87 lần gọi ghi nhận 0.0765594 USD chi phí chuẩn và 0.05431401 USD theo cổng. Lượt 1 dừng ở Phòng Mục Lục, lượt 2 và 3 đã đến Quầy Thu Ngân. Hết giờ khiến số phòng thực hiện thành công trong mỗi lượt chưa thể xác định từ phiếu điểm.

## 3. Phân tích hộp đen và giới hạn còn lại

**Ca kiểm tra giao diện.** Ở bản nền, ngay sau khi chọn phương thức bao gói, hàm quan sát có thể đọc trang trước khi ô chọn ngăn tủ xuất hiện. Sau khi chờ `aria-busy` và kiểm tra lại DOM, bài kiểm tra `test_waits_for_aria_busy_rerender` đã tìm thấy ô này và phân biệt được hai nút Xác nhận theo vùng trên cả hai đề.

**Nhật ký chạy kịch bản.** Ở bước 8 của Buồng Khí Áp, bản nền chọn nút Xác nhận dẫn đến sự kiện `M2_CANCEL_CONFIRM` (lượt `grade_local_public_case_1_r0_20261214_160719_24572`). Snapshot cung cấp tên vùng để bộ thực thi xác định đúng nút. TODO — đối chiếu lại hành động trong nhật ký sau khi ghép phần thực thi của Nghĩa.

**Giới hạn còn lại.** Nếu trang thay đổi sau khi thu thập dữ liệu, một ref từng hợp lệ có thể trỏ tới phần tử vừa bị thay thế. Bộ thực thi cần kiểm tra lại fingerprint và trạng thái kết nối ngay trước thao tác.
