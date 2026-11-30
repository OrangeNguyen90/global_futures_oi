# Global Futures OI Intelligence

Đường dẫn dữ liệu CFTC và lệnh crawl: [docs/CFTC_SOURCES.md](docs/CFTC_SOURCES.md).

Nhập Barchart và so sánh CFTC 1 tuần/20 ngày/40 ngày: [hướng dẫn](docs/BARCHART_AND_COMPARISONS.md).

Hệ thống Django thu thập, lưu trữ và phân tích Open Interest/COT từ nguồn công khai CFTC. Giai đoạn đầu chỉ dùng API Socrata công khai của CFTC; không tự động thu thập CME hoặc nguồn bị hạn chế bản quyền.

## Chức năng hiện có

- Django 5.2 + cấu hình PostgreSQL 17 qua biến môi trường.
- Ba dataset CFTC: `6dca-aqww`, `72hh-3qpy`, `gpe5-46if`.
- Lưu ngày báo cáo, ngày công bố nếu API cung cấp, nguồn, payload gốc và trạng thái từng lần đồng bộ.
- Chống trùng bằng khóa duy nhất `(source, report_date, market_code)` và `update_or_create`.
- Lệnh quản trị `sync_cftc`, log lỗi, timeout và kiểm thử idempotency.
- Collector phân trang `$limit/$offset`, retry tối đa 3 lần, transaction và upsert vị thế theo nhóm nhà giao dịch.
- Phân tích pandas: OI Change % theo chuỗi lịch sử, Net Position, Net Position/Total OI và xếp hạng tăng/giảm.
- Dashboard tại `/` có lọc thị trường/nhóm tài sản và biểu đồ Plotly.

## Chạy local

```powershell
Copy-Item .env.example .env
# sửa POSTGRES_PASSWORD và các biến PostgreSQL trong .env
& .\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt
& .\\.venv\\Scripts\\python.exe manage.py makemigrations
& .\\.venv\\Scripts\\python.exe manage.py migrate
& .\\.venv\\Scripts\\python.exe manage.py test
& .\\.venv\\Scripts\\python.exe manage.py sync_cftc legacy --limit 100
# các dataset được hỗ trợ: legacy, disaggregated, financial hoặc all
& .\\.venv\\Scripts\\python.exe manage.py sync_cftc all --limit 5000
# nhập file CFTC TFF đã tải về; có thể truyền XLS và TXT cùng lúc
& .\\.venv\\Scripts\\python.exe manage.py import_cftc_file data\\cfc\\raw\\FinFutYY.xls data\\cfc\\raw\\FinFutYY.txt --dry-run
& .\\.venv\\Scripts\\python.exe manage.py import_cftc_file data\\cfc\\raw\\FinFutYY.xls data\\cfc\\raw\\FinFutYY.txt
# chạy dashboard phát triển
& .\\.venv\\Scripts\\python.exe manage.py runserver 127.0.0.1:8000
```

## Phase 2 data infrastructure

Migration `cot.0005` adds source metadata. Migration `ingestion.0004` adds
contracts, futures/forex/OI price records, quality logs, publication calendars
and import batches. Both are additive; existing CFTC tables and rows are not
renamed, rewritten or deleted. Mappings default to `UNVERIFIED` and require
evidence before licensed imports can use them.

The database health page is `/data-health/`. Its staff-only action runs a
bounded CFTC collection and rejects a concurrent running job. Barchart and
OANDA remain `NOT_CONFIGURED` until licensed credentials are supplied through
environment variables. No CAPTCHA or login automation is present.

Before production migration, create a PostgreSQL backup:

```powershell
$env:PGPASSWORD = "<local password>"
& "C:\Program Files\PostgreSQL\17\bin\pg_dump.exe" -h 127.0.0.1 -p 5432 -U postgres -d global_futures_oi -Fc -f .phase2-postgres-backup.dump
& .\.venv\Scripts\python.exe manage.py migrate
```

The backup is ignored by git. Never put passwords or API keys in source files.

## Giai đoạn 3: OI Analytics và AI Analyst

Trang phân tích ở `http://127.0.0.1:8000/analytics/`. Các chỉ số được tính từ dữ liệu CFTC đã lưu trong database, tách theo `source_id`, `report_type` và mã thị trường; không cộng gộp Legacy, Disaggregated và TFF.

```powershell
# Kiểm tra prompt và metrics từ database, không gọi Ollama và không lưu báo cáo
& .\\.venv\\Scripts\\python.exe manage.py generate_ai_oi_report --dry-run --as-of 2026-10-13

```

Tạo báo cáo AI đang tạm ngưng vì chưa thể chứng minh toàn bộ dữ liệu đầu vào và từng nhận định của mô hình đã được xác minh. `--dry-run` chỉ xem trước số liệu đã lưu; lọc theo ngày báo cáo không chứng minh tính point-in-time.

Để chạy test không cần PostgreSQL, đặt `USE_SQLITE=True` trong `.env`.

Collector dùng endpoint Socrata công khai chính thức `https://publicreporting.cftc.gov/resource/{dataset}.json` cho `6dca-aqww`, `72hh-3qpy`, `gpe5-46if`. Nguồn được lưu trong `DataSource` cùng endpoint, giấy phép/ghi công, ngày báo cáo, ngày công bố (nếu API cung cấp) và trạng thái từng `SyncRun`. Report có ngày tương lai hoặc ngày công bố tương lai bị từ chối; ngày công bố thiếu được giữ là `NULL` và được hiểu là ngày công bố chưa được API cung cấp, không tự bịa ngày.

## Nghiên cứu ML và giao diện mới

Chi tiết phương pháp, giới hạn dữ liệu, lệnh vận hành và tài liệu gốc: [ML_RESEARCH.md](docs/ML_RESEARCH.md).

- `/research/`: so sánh baseline, Random Forest, MLP hai tầng ẩn và ensemble bằng kiểm định theo thời gian; giữ lịch sử dữ liệu và sai số thực tế.
- Giao diện chung có điều hướng di động, sáng/tối, bộ lọc nguồn/loại báo cáo và biểu đồ Plotly cục bộ.
- Collector ghi phiên bản và bảng dashboard trong cùng transaction; chặn chạy đồng thời cùng nguồn. Có lệnh `rebuild_cot_projection --dry-run` để kiểm tra dữ liệu cũ.
- `train_oi_models --dry-run` kiểm tra coverage; chưa đủ mẫu sẽ không tạo dự báo. Không coi kết quả hồi cứu là backtest point-in-time.

## CME Futures Only static table
Nguồn CME Futures Only chính thức của CFTC được tải bằng `python manage.py sync_cme_static`. Endpoint và giấy phép được lưu trong `DataSource`; dữ liệu dùng source riêng và report type `legacy`, không cộng gộp với Disaggregated hoặc TFF. Bảng là dữ liệu COT theo tuần, gồm OI, commitments, thay đổi tuần và vị thế long/short; các chỉ số analytics hiện tại sẽ phân tích theo từng source/market/report type.

## Lợi suất Treasury và tương quan cuộn

Thông tin nguồn, quyền sử dụng, giới hạn thời điểm công bố, ma trận chức năng và lệnh vận hành: [báo cáo nâng cấp](docs/macro_upgrade_2026-11-13.md). Trang `/intermarket/` hiển thị spread Treasury và truy cập API tương quan cuộn. Nguồn Treasury hiện có thể xem trước mà không ghi database; thao tác lưu yêu cầu tài liệu xác nhận quyền sử dụng và tùy chọn `--save`. Không tự xem thời gian `updated` của feed là thời gian công bố.

## Góc nhìn OI liên thị trường

Tại `/intermarket/research/`, chọn hai thị trường CFTC để xem thay đổi OI cùng kỳ, nhãn phân loại theo tên, dữ liệu cần chú ý và nguồn gốc các phiên bản. Quản trị viên có thể lưu một nghiên cứu so sánh baseline, Random Forest và mạng MLP của một thị trường với các mô hình bổ sung chuỗi đối chiếu. Chỉ hiển thị ước lượng khi ứng viên liên thị trường vượt các mốc kiểm định độc lập; dữ liệu cũ được ghi rõ là lịch sử. Điều kiện dữ liệu, ý nghĩa các ngưỡng và cách vận hành được mô tả tại [INTERMARKET_RESEARCH.md](docs/INTERMARKET_RESEARCH.md).
