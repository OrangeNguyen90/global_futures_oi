# Nghiên cứu OI liên thị trường

Trang `/intermarket/research/` sử dụng hai chuỗi **CFTC Futures Only** có lịch sử phiên bản trong database. Người xem chọn thị trường chính và thị trường đối chiếu; quản trị viên đăng nhập mới được chạy và lưu kiểm định. Đây là công cụ nghiên cứu, không có đặt lệnh và không thêm kết nối CME.

## Dữ liệu và khả năng truy xuất

- Nguồn là các dataset Socrata CFTC đã được cấu hình trong dự án: Legacy `6dca-aqww`, Disaggregated `72hh-3qpy` và TFF `gpe5-46if`. Mỗi chuỗi giữ riêng source, report type và market code; không cộng gộp số liệu giữa các loại báo cáo. Tên, endpoint và giấy phép được lưu trong `DataSource`.
- Một phiên bản được dùng khi nguồn đang bật, endpoint và giấy phép hợp lệ, job thu thập thành công đã kết thúc và phiên bản đã được ghi nhận trước mốc nghiên cứu. Payload được tính lại checksum và chuẩn hóa lại, đối chiếu với thông tin định danh đã lưu. Ngày công bố không có trong nguồn được giữ trống. Manifest của từng chuỗi lưu ID, checksum, ngày báo cáo, ngày công bố, thời điểm quan sát, ID job, trạng thái và thời điểm kết thúc job. Dấu vân tay SHA-256 bao phủ cả hai manifest.
- Checksum chứng minh tính nhất quán của nội dung đã lưu, không tự chứng minh nguồn gốc của một file nhập thủ công. Chỉ nhập file CFTC đã xác minh nguồn gốc và quyền sử dụng. Quan sát ở bảng dashboard không có lịch sử phiên bản không được tự động chuyển thành bằng chứng cho mô hình.
- Hai thị trường được ghép theo **cùng ngày báo cáo**; không nội suy dữ liệu thiếu. Hai mã giống nhau bị từ chối, kể cả khi chọn hai nguồn khác nhau. Hai loại báo cáo khác nhau có thể so sánh nhưng luôn được ghi rõ riêng.
- Ngày công bố hoặc thời điểm quan sát không được giả định lùi về ngày báo cáo. Kiểm định dùng thứ tự báo cáo của các phiên bản đã có tại mốc chạy: đây là nghiên cứu hồi cứu, **không phải kiểm định point-in-time**. Không suy ra các phiên bản đó đã có sẵn tại từng thời điểm lịch sử.

## Cách đọc góc nhìn

Thay đổi OI = `(OI kỳ này / OI kỳ trước - 1) × 100`, chỉ tính khi hai kỳ chung cách nhau đúng 7 ngày. Các nhãn tăng từ +1%, giảm từ −1% và ít thay đổi ở giữa là quy ước mô tả, không phải ngưỡng dự báo đã kiểm định. Cặp được mô tả là cùng mở rộng, cùng thu hẹp, phân kỳ hoặc chưa đồng thuận. Thay đổi tuyệt đối từ 10% được đánh dấu; ID phiên bản hai kỳ, OI gốc và ngày công bố được hiển thị kèm theo.

Tương quan Pearson dùng 20 thay đổi OI theo tuần trùng ngày liên tiếp. Thiếu tuần hoặc một chuỗi không biến động thì không xuất hệ số. Không có khoảng tin cậy, kiểm định ý nghĩa hay kết luận nhân quả. OI tăng hoặc giảm không chỉ ra hướng giá, vị thế mua/bán ròng hay lợi nhuận giao dịch.

Khi kỳ trùng gần nhất đã quá 14 ngày so với thời điểm chạy, hoặc một chuỗi có kỳ mới hơn kỳ trùng, kết quả được ghi là **ảnh chụp lịch sử**. Ngưỡng 14 ngày là quy ước vận hành, không phải lịch công bố chính thức. Nhãn nhóm và phân nhóm tài sản được gợi ý bằng các từ khóa trong tên CFTC và không có xác nhận chuyên gia; tên không rõ hoặc khớp nhiều nhóm được để là “Chưa phân loại”. Nếu cùng nhóm nhưng khớp nhiều phân nhóm thì phân nhóm được để là “Chưa xác định”.

## Phương pháp ML và mạng nơ-ron

- Mục tiêu là phần trăm thay đổi OI của thị trường chính ở kỳ sau, không phải dự báo giá. Tại kỳ `t`, lấy tám thay đổi OI gần nhất và ba thống kê OI của từng thị trường; nhãn dùng OI kỳ `t+7`. Cửa sổ và kỳ mục tiêu phải liên tiếp, không lấp dữ liệu thiếu.
- Cần tối thiểu `ML_MIN_SAMPLES` mẫu hợp lệ, mặc định 80; nếu đầy đủ liên tục, cần ít nhất 89 kỳ trùng ngày. Số phiên bản đọc cho mỗi chuỗi bị chặn bởi `ML_MAX_OBSERVATIONS`, mặc định 1.500; manifest báo nếu bị cắt.
- So sánh bảy phương án trên cùng mẫu: baseline thay đổi 0%; Random Forest, MLP hai tầng ẩn 32/16 và ensemble của chúng với đặc trưng thị trường chính; ba mô hình tương ứng với thêm đặc trưng thị trường đối chiếu. MLP được chuẩn hóa trong từng lần fit; ensemble có trọng số 50/50.
- Chọn một ứng viên bằng MAE trung bình từ ba lần chia theo thứ tự thời gian. Để một mẫu đệm giữa tập huấn luyện và kiểm định, dành ít nhất 12 mẫu cuối làm tập kiểm định riêng. Chỉ chấp nhận ứng viên liên thị trường khi MAE tập cuối thấp hơn baseline **và tất cả** mô hình một chuỗi, đồng thời không có cảnh báo hội tụ. Nếu không đạt hoặc không có cửa sổ cuối hợp lệ, không xuất ước lượng.
- Ước lượng được gắn nhãn là sản phẩm mô hình, không phải dữ liệu quan sát. Nếu ngày mục tiêu đã qua tại mốc chạy, nó được gắn nhãn lịch sử. Chạy lại nhiều lựa chọn và xem cùng tập kiểm định có thể làm tăng rủi ro khớp quá mức; không coi kết quả là bằng chứng hiệu quả vận hành.
- Kết quả, cấu hình, chỉ số, danh sách phiên bản và dấu vân tay được lưu trong `MLExperiment` với phương pháp `intermarket-oi-v1`, tách khỏi lịch sử nghiên cứu một chuỗi. Không lưu tệp mô hình thực thi. Việc chạy diễn ra đồng bộ và có thể mất thời gian.

## Vận hành

1. Vào **Nguồn & đồng bộ** để kiểm tra trạng thái và dữ liệu phiên bản; thu thập hoặc nhập dữ liệu CFTC có quyền sử dụng bằng các đường dẫn đã có trong dự án. Không tự ý vượt lỗi truy cập nguồn.
2. Chọn hai mã khác nhau tại `/intermarket/research/` và xem ngày báo cáo, ngày công bố, độ mới và ID bằng chứng.
3. Nếu có đủ dữ liệu, quản trị viên chạy kiểm định. Xem sai số tập cuối, cảnh báo, lịch sử và manifest trước khi diễn giải kết quả.
4. Giá futures và lợi suất trên trang `/intermarket/` là luồng riêng. Tương quan giá–lợi suất chỉ dùng lợi suất có thời điểm xác minh không muộn hơn mốc truy vấn; thời điểm xác minh lịch sử của giá futures vẫn chưa được theo dõi và kết quả không phải backtest point-in-time.
