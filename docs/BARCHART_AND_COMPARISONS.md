# Barchart và so sánh CFTC

## CFTC: 1 tuần, 20 ngày, 40 ngày

Mở `/analytics/`, chọn mã thị trường và ngày giới hạn. Mặc định ngày giới hạn là
ngày hiện tại. Báo cáo có ngày công bố đã biết sau ngày giới hạn bị loại.
Mỗi chuỗi được tách theo source, report_type, market_code; không cộng các nguồn
hoặc so sánh chéo nhóm Legacy/TFF/Disaggregated.

Từ ngày báo cáo mới nhất của từng chuỗi, trừ 7, 20 và 40 **ngày lịch**.
Lấy báo cáo gần nhất vào hoặc trước ngày mục tiêu. Hiển thị cả ngày mục tiêu,
ngày thực tế, số ngày lệch, ngày công bố, số liệu hiện tại/trước và chênh lệch.
Lệch quá 7 ngày là `stale`; không có lịch sử là `missing`; cả hai không tính delta.
Ví dụ mốc 20 ngày có thể dùng báo cáo 21 ngày trước vì COT theo tuần.

Chỉ tiêu: OI; Long, Short, Net cho từng nhóm có trong database. OI % =
(OI hiện tại - OI trước) / OI trước * 100; OI trước bằng 0 thì không xác định.
Không tính phần trăm thay đổi Net vì mẫu số âm hoặc đổi dấu dễ gây hiểu nhầm.
Không nội suy hoặc lấp vị thế thiếu. Ngày công bố NULL hiển thị "Chưa biết";
đây là so sánh dữ liệu báo cáo, không phải cam kết point-in-time cho backtest.

## Barchart

Nguồn chính thức: https://www.barchart.com/ondemand/api/getHistory
Endpoint tham khảo: https://ondemand.websol.barchart.com/getHistory.json
Ngày đối chiếu tài liệu: 2026-10-26. Giấy phép: dữ liệu thương mại theo hợp đồng
Barchart và quyền của sở giao dịch. Không mặc định tài khoản website cho phép API.
API vẫn chờ cấu hình/quyền truy cập; không scrape trang có CAPTCHA hoặc dùng
cookie/token website. Chưa có file thực/API key được xác minh trong workspace.

Đã triển khai nhập daily CSV/XLSX được cấp quyền, kho OHLCV/OI có phiên bản và
hiển thị tối đa 100 phiên bản trên `/analytics/`. Không gộp OI từng hợp đồng
Barchart với tổng OI thị trường CFTC. Bảng Barchart tách khỏi bộ lọc mã CFTC;
áp dụng ngày giới hạn, không có phép nối mã tự động.

Chuẩn nhập (tên cột phân biệt hoa thường):

```text
symbol,tradingDay,open,high,low,close,volume,openInterest,published_at
```

Các cột bắt buộc: symbol, tradingDay (YYYY-MM-DD), open, high, low, close.
volume/openInterest/published_at có thể bỏ trống; giá trị thiếu giữ NULL.
published_at nếu có phải là ISO 8601 kèm timezone, ví dụ hậu tố Z; không lấy ngày
giao dịch làm ngày công bố. Số hợp đồng phải là số nguyên không âm. Giá futures
âm được phép nếu OHLC hợp lệ. Nguồn lưu endpoint và giấy phép; job lưu tham chiếu
giấy phép, file SHA256, tên file, thời điểm tải, số dòng và trạng thái. Thay đổi
payload tạo phiên bản mới, không ghi đè dữ liệu cũ.

### Cấu hình mapping trong Django admin

1. Tạo DataSource: dataset_code=`barchart-history`, name duy nhất, endpoint như
   trên, license_name mô tả hợp đồng được cấp. Có thể giữ is_enabled=False để API
   chờ cấu hình; việc nhập file yêu cầu tham chiếu giấy phép riêng.
2. Tạo Instrument có Market ID chuẩn và metadata đã kiểm chứng: exchange,
   contract_code, contract_month, currency, multiplier, price_unit, timezone,
   trading_session; không suy đoán từ tên mã.
3. Tạo InstrumentSourceMapping trỏ đúng source/instrument; symbol đúng file,
   verified_at đã xác minh và evidence_url dẫn tới thông số hợp đồng chính thức.
4. Chạy lệnh với series-kind=contract cho hợp đồng hoặc continuous cho chuỗi liên
   tục. Các quy tắc rollover/điều chỉnh continuous phải được ghi vào metadata
   Instrument trước khi phân tích; hiện chưa tính rollover tự động.

Không cung cấp API key trong lệnh hoặc tham chiếu giấy phép. Tham chiếu giấy phép
chỉ là mã mô tả nội bộ, không phải bằng chứng hệ thống tự xác nhận với nhà cung cấp.

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe manage.py migrate
& .\.venv\Scripts\python.exe manage.py createsuperuser
& .\.venv\Scripts\python.exe manage.py import_barchart C:\Data\barchart_daily.csv --license-reference YOUR_AGREEMENT_REFERENCE --series-kind contract
& .\.venv\Scripts\python.exe manage.py test --keepdb --noinput
& .\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Đã thêm: `cot/comparisons.py`, `cot/test_comparisons.py`,
`ingestion/barchart.py`, `ingestion/test_barchart.py`, `ingestion/admin.py`,
`ingestion/management/commands/import_barchart.py`, migration `0003_barchartbar`.
Thay đổi: models ingestion, view và template analytics. Không đổi parser CFTC.
Chưa tích hợp số liệu Barchart vào báo cáo Ollama, chưa kiểm chứng dữ liệu thực
Barchart hoặc endpoint API; không tạo số liệu thay thế.

## Kết quả kiểm tra thực tế

Người dùng xác nhận chưa có quyền truy cập Barchart (2026-10-26). Đã đăng ký
metadata nguồn `barchart-history` ở trạng thái disabled/chờ giấy phép; số bar
Barchart thực tế là 0. Chỉ nhập dữ liệu khi được cấp quyền.

Migration 0003 đã áp dụng; `makemigrations --check --dry-run` không phát hiện
thay đổi thiếu migration. `.venv` chạy `python manage.py test --keepdb --noinput`
đạt 25/25 test, bao gồm fixture CSV/XLSX, idempotency, revision, rollback,
tách nguồn/loại báo cáo, publication cutoff và mốc so sánh không khớp ngày.
Trên PostgreSQL hiện có: 3.625 báo cáo CFTC giữ nguyên; tạo được 5.136 dòng
chỉ tiêu so sánh, trong đó 297 dòng OI có baseline phù hợp. `/analytics/` trả
HTTP 200 bằng Django client. Chưa thực hiện kiểm tra trình duyệt end-to-end.
