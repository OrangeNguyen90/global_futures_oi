# Đường dẫn thu thập dữ liệu CFTC

Đối chiếu ngày 2026-10-26. Nguồn: CFTC public data / U.S. Government work;
giữ thông tin ghi công CFTC. Đây là dữ liệu nghiên cứu COT theo tuần.

## Nguồn được chỉ định: CME Futures Only

- Endpoint: https://www.cftc.gov/dea/futures/deacmesf.htm
- Loại: Legacy; phạm vi: Futures Only; thị trường thuộc CME.
- Có tổng Open Interest, Long/Short, Spreading, thay đổi tuần, tỷ trọng OI và số trader.
- Collector hiện có: `cot/cme_static.py`; lệnh `sync_cme_static`.
- Metadata lưu trong `DataSource` với mã `cftc-cme-static`:
  endpoint, giấy phép; `COTReport` lưu ngày báo cáo/ngày công bố nếu có;
  `SyncRun` lưu thời điểm tải và trạng thái đồng bộ.
- Ngày báo cáo lấy từ `POSITIONS AS OF`; ngày công bố chỉ lấy khi trang có
  trường `Updated` nhận diện được, nếu không giữ NULL. Không tự cộng ba ngày.
- Trạng thái kiểm tra: nội dung truy cập được qua công cụ web; chưa xác minh
  chạy collector trực tiếp thành công trong môi trường local ở lần bổ sung này.
- Collector này hiện upsert bảng COT cũ; chưa lưu lịch sử từng phiên bản trang.
  Không dùng nó để khẳng định khả năng backtest point-in-time.

```powershell
& .\.venv\Scripts\python.exe manage.py sync_cme_static --timeout 30
& .\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Dashboard `/` có liên kết mở nguồn gốc. Trang CFTC này không phải kết nối
API thương mại CME. Không trộn với TFF, Disaggregated hoặc Futures and Options Combined.

## Danh mục nguồn bổ sung

| Mục đích | URL chính thức | Trạng thái trong dự án |
|---|---|---|
| Tổng quan, định nghĩa nhóm COT | https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm | Tham khảo phương pháp |
| File lịch sử theo năm, loại báo cáo và phạm vi | https://www.cftc.gov/MarketReports/CommitmentsofTraders/HistoricalCompressed/index.htm | Tải đúng mục Futures Only rồi nhập file |
| Lịch công bố | https://www.cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm | Tham khảo; chưa tự động đồng bộ lịch |
| Legacy Futures Only JSON | https://publicreporting.cftc.gov/resource/6dca-aqww.json | Connector có sẵn; lần kiểm tra trước HTTP 403 |
| Disaggregated Futures Only JSON | https://publicreporting.cftc.gov/resource/72hh-3qpy.json | Connector có sẵn; chưa xác minh tải trực tiếp |
| TFF Futures Only JSON | https://publicreporting.cftc.gov/resource/gpe5-46if.json | Connector có sẵn; chưa xác minh tải trực tiếp |

Các endpoint JSON không chỉ giới hạn CME. Dùng mã thị trường CFTC đã xác minh
để lọc. File lịch sử phải chọn đúng loại báo cáo và Futures Only; không đoán URL
ZIP theo tên năm. Với nguồn chưa tải, ngày báo cáo/ngày công bố và trạng thái
đồng bộ chỉ được xác lập sau khi đọc dữ liệu; không gán ngày hiện tại làm ngày công bố.

Nếu nhận 403/CAPTCHA, dừng và dùng file tải hợp lệ; không vượt chặn truy cập.
