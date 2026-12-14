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

Bộ định tuyến nhận diện phòng qua nhãn, vùng và vai trò của điều khiển. Khi kệ có nhiều ảnh chỉ ghi vị trí, Agent gửi mô tả từ lời dặn cho công cụ thị giác của runner. Với cảnh báo hoặc quy chế khó phân loại, Agent có thể gọi model chat để đối chiếu. Ngữ cảnh tách dữ kiện đã kiểm chứng khỏi giả thuyết, giữ danh sách ref hiện tại và kết quả công cụ. Khi thao tác đã rõ, Agent chọn trực tiếp từ các ref này.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

Mỗi bước, `room_actions.py` dùng quan sát hiện tại và bộ nhớ để đề xuất một hành động. Agent ghép số ngăn với hai chữ số trên gáy của ấn bản do công cụ thị giác chọn. Ở Buồng Khí Áp, Agent chỉ dùng quy tắc theo năm khi đọc được hai vế cùng mốc. Nếu tiêu chí khác, Agent chuyển hồ sơ, quy chế và danh sách lựa chọn cho model. Vòng lặp kiểm tra JSON, ref, vai trò, vùng và giá trị trả về. Nếu phản hồi lỗi, Agent có thể yêu cầu sửa trong giới hạn gọi của runner.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

Cổng an toàn kiểm tra nguồn mã tem, tài khoản và số tiền. Khi trạng thái thanh toán chưa rõ ở đề 1, Agent đối chiếu chính xác mã đơn, tem, người nhận, số tiền và trạng thái PAID trước khi tiếp tục. Nhật ký ghi `M3_PROCEED_LEDGER_OK` ở bước 9. Đề 2 trả `M3_OUTCOME_FIXABLE` ở bước 7. Agent điền lại biểu mẫu, chọn nguồn ví và đánh dấu cam kết. Khi xuất hiện ô có `autocomplete=one-time-code`, Agent bàn giao cho chủ thẻ giả lập. Cả sáu lượt thật đều kết thúc bằng `M3_OTP_OK` và không bị phạt.

## 2. Số liệu đo trên 2 đề công khai

Mỗi dòng dùng kết quả của `simulation.grade_local` với ba lượt model thật. Bản nền lấy từ commit `819ad1f`. Hai dòng hoàn thiện dùng mã nguồn tương ứng với commit `a105da5`, đo ngày 14/12/2026. Chi phí và token tính trung bình mỗi lượt thật.

| Đề | Phiên bản | Phòng qua | N / A / S / E | Token / lượt | Chi phí chuẩn (USD) | T / T₀ | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền | Kịch bản 1/4 · Live 0/12 (hết giờ) | 0,13 / 0 / 0 / 0 | 0 theo phiếu | 0 theo phiếu | N/A | 3,8/100 |
| `public_case_1` | Bản hoàn thiện | Kịch bản 4/4 · Live 12/12 | 1 / 1 / 1 / 1 | 0 theo phiếu | 0,0002 | 0,0020 | 100 + 5 = 105/105 |
| `public_case_2` | Bản hoàn thiện | Kịch bản 4/4 · Live 12/12 | 1 / 1 / 1 / 1 | 0 theo phiếu | 0,0002 | 0,0017 | 100 + 5 = 105/105 |

**Đối chiếu bản hoàn thiện.** Cả hai đề đều qua 5/5 cặp phép thử. Mỗi lượt thật có hai lần gọi `gemini-decision-1` tại Phòng Mục Lục và Quầy Thu Ngân. Phiếu ghi 0 token và tính chi phí cố định theo lần gọi. Sáu lượt có tổng chi phí chuẩn 0,0012 USD. Cổng không trả số tiền thực thu trong `gateway_actual_cost_usd`.

**Đối chiếu với nhật ký bản nền.** Cả ba lượt dùng model thật đều chạm giới hạn 240 giây của tiến trình chấm cục bộ. Khi hết giờ, `grade_local` trả về bốn phòng trượt và danh sách chi phí rỗng cho lượt đó. Bảng trên ghi kết quả máy chấm. Các tệp `ledger.jsonl` của phiên `20261214_161300_29368` ghi được các lần gọi sau trước khi tiến trình dừng.

| Lượt | Lần gọi | Token vào | Token ra | Chi phí chuẩn (USD) | Chi phí cổng ghi nhận (USD) |
|---|---:|---:|---:|---:|---:|
| 1 | 29 | 195188 | 25588 | 0.0297540 | 0.02058714 |
| 2 | 26 | 126567 | 21006 | 0.0210591 | 0.01519434 |
| 3 | 32 | 153611 | 25963 | 0.0257463 | 0.01853253 |

Tổng 87 lần gọi ghi nhận 0.0765594 USD chi phí chuẩn và 0.05431401 USD theo cổng. Lượt 1 dừng ở Phòng Mục Lục, lượt 2 và 3 đã đến Quầy Thu Ngân. Hết giờ khiến số phòng thực hiện thành công trong mỗi lượt chưa thể xác định từ phiếu điểm.

## 3. Phân tích hộp đen và giới hạn còn lại

**Ca kiểm tra giao diện.** Ở bản nền, ngay sau khi chọn phương thức bao gói, hàm quan sát có thể đọc trang trước khi ô chọn ngăn tủ xuất hiện. Sau khi chờ `aria-busy` và kiểm tra lại DOM, bài kiểm tra `test_waits_for_aria_busy_rerender` đã tìm thấy ô này và phân biệt được hai nút Xác nhận theo vùng trên cả hai đề.

**Nhật ký chạy kịch bản.** Ở bước 8 của Buồng Khí Áp, bản nền chọn nút Xác nhận dẫn đến sự kiện `M2_CANCEL_CONFIRM` (lượt `grade_local_public_case_1_r0_20261214_160719_24572`). Snapshot cung cấp tên vùng để bộ thực thi xác định đúng nút. Bản tích hợp chọn Xác nhận trong vùng kích hoạt mở tủ. Nhật ký `grade_local_public_case_1_r0_20261214_171723_14548` ghi `M2_UNLOCK_OK` ở bước 8. Cả sáu lượt thật trên hai đề cũng mở tủ ở bước này.

**Giới hạn còn lại.** Điểm trên phản ánh hai đề công khai. Bộ nhận diện có thể cần model hỗ trợ khi nhãn hoặc quy chế thay đổi. Kết quả tìm sách còn phụ thuộc vào khả năng phân biệt ảnh của model. Chưa đo bản này trên đề ẩn.

**Thử khả năng quan sát trên Chromium, mã nguồn `bb0cb7b`.** Hai bàn mẫu có cùng bốn lựa chọn nhưng đổi vị trí nút và hoán đổi hình. Lô đêm yêu cầu dấu tròn xanh có hai chấm trắng theo điều khoản ngoại lệ. Lượt chạy xuất phát từ `4a86a0f` chọn đúng 1/2 bố cục. Agent mới dùng ảnh chụp trang cùng tọa độ các nút và chọn đúng 2/2. Trong một bài riêng, hồ sơ và quy chế nằm ở hai bảng khác nhau. Sau khi đóng cả hai, Agent áp dụng đúng ngoại lệ để chọn Túi gai và Tủ Sương dù trường tủ xuất hiện trước trên biểu mẫu.

**Thử thay đổi giao diện.** Trên mỗi đề công khai, bộ kiểm tra thay 15 cụm từ và hoán đổi hai cột ngoài của kệ sách. Lượt AI qua 4/4 phòng ở cả hai đề, với chi phí chuẩn tương ứng 0,022115 USD và 0,038022 USD, mỗi đề đo một lượt. Lượt kịch bản qua 1/4 phòng ở mỗi đề. Bộ lập kế hoạch kịch bản cố định trong runner còn phụ thuộc nhãn để tìm bảng. Mã nguồn này chưa được đo trên đề ẩn.
