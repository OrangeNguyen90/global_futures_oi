# Nghiên cứu OI: dữ liệu nhất quán, ML và mạng nơ-ron

Ngày rà soát: 2026-11-24. Phạm vi là nghiên cứu Futures; không có đường dẫn đặt lệnh hoặc kết nối CME mới.

## Kết luận và phạm vi triển khai

Dự án đã có nhiều báo cáo COT nhưng hai đường lưu trữ trước đây không thống nhất: collector lưu `COTObservation`, còn dashboard đọc `COTReport`. Huấn luyện trực tiếp từ bảng dashboard có thể làm mất dấu các lần sửa số liệu. Nâng cấp dùng bảng phiên bản làm chứng cứ đầu vào, đồng thời cập nhật bảng dashboard trong cùng transaction.

Pipeline mới đánh giá dự báo **phần trăm thay đổi OI của kỳ báo cáo tiếp theo**, cách đúng bảy ngày. Nó không dự báo giá, lợi nhuận, xác suất tăng giá hay hiệu quả giao dịch. Mạng MLP hai tầng ẩn là kiến trúc nơ-ron nhỏ chạy CPU; chưa có LSTM, Transformer hoặc mô hình GPU. Với lịch sử theo tuần và lượng dữ liệu đang có, cần kiểm tra khả năng vượt baseline trước khi tăng độ phức tạp.

## Bằng chứng dữ liệu hiện có

Kiểm tra trực tiếp database ban đầu ghi nhận 3.682 báo cáo và 10 quan sát phiên bản thuộc chuỗi `090741`, nguồn Socrata TFF. Mười kỳ này tạo được **một mẫu học** khi cần tám tỷ suất trễ và một kỳ mục tiêu. Chúng chưa đủ để huấn luyện theo ngưỡng của pipeline. Các số đếm là ảnh chụp lúc rà soát, không phải hằng số của ứng dụng.

Mười kỳ có phiên bản đã được kiểm tra và chiếu lại vào bảng dashboard. Lần yêu cầu tải thêm tối đa 500 kỳ qua endpoint công khai CFTC trả HTTP 403 trong môi trường hiện tại; không có dữ liệu mới từ yêu cầu thất bại. `CollectionJob` giữ trạng thái lỗi. Bộ kiểm thử dùng dữ liệu tổng hợp có nhãn `TEST DATA ONLY`, trong database test riêng; kết quả đó không đại diện cho hiệu quả trên thị trường thực.

## Dữ liệu nào được tham gia mô hình

Nguồn là ba endpoint CFTC đã có trong dự án:

| Dataset | Endpoint | Loại báo cáo |
| --- | --- | --- |
| `6dca-aqww` | `https://publicreporting.cftc.gov/resource/6dca-aqww.json` | Legacy Futures Only |
| `72hh-3qpy` | `https://publicreporting.cftc.gov/resource/72hh-3qpy.json` | Disaggregated Futures Only |
| `gpe5-46if` | `https://publicreporting.cftc.gov/resource/gpe5-46if.json` | TFF Futures Only |

Đây là các nguồn hiện hữu, với ghi công `CFTC public data / U.S. Government work`. Endpoint và giấy phép lưu trong `DataSource`; ngày báo cáo, ngày công bố nếu biết, thời điểm quan sát, checksum, payload và dữ liệu chuẩn hóa lưu theo phiên bản. Mô hình chỉ nhận nguồn đang bật, endpoint đúng dataset, phạm vi `futures_only` và lần thu thập thành công đã hoàn tất trước mốc dữ liệu.

Mỗi lần nghiên cứu tính lại checksum, chạy lại chuẩn hóa payload, đối chiếu mã thị trường, loại báo cáo, ngày báo cáo, ngày công bố và nguồn của job. Một phiên bản không khớp làm nghiên cứu bị từ chối. Không lấy số liệu từ LLM, dữ liệu mẫu, file bên ngoài chưa nhập, hoặc `COTReport` thiếu lịch sử phiên bản để bù thiếu mẫu.

Checksum chứng minh tính nhất quán của nội dung đã lưu, không tự chứng minh tính xác thực của toàn bộ lịch sử thị trường. Ngày công bố thiếu vẫn là `NULL`. `observed_at` là thời điểm hệ thống đã ghi nhận phiên bản, không được lùi về ngày báo cáo.

## Đồng bộ và khôi phục bảng hiển thị

Luồng chuẩn: connector → kiểm tra → phiên bản quan sát → bảng báo cáo/vị thế → hoàn tất job. Ghi phiên bản, báo cáo và vị thế nằm trong cùng transaction. Batch lỗi rollback cả ba; nhật ký thất bại vẫn được lưu. Nhập lại cùng checksum không tạo phiên bản trùng; nhập lại payload cũ không kéo bảng hiển thị lùi về trước phiên bản mới hơn. Hai revision khác nhau của cùng kỳ trong một batch bị từ chối.

Khóa nguồn và unique constraint có điều kiện trên `CollectionJob` chặn hai job `running` của cùng nguồn. Lệnh cũ `sync_cftc` đi qua cùng collector; mỗi báo cáo có đúng `report_type`. Giao diện tách trạng thái lần đồng bộ khỏi độ mới của ngày quan sát. Ngưỡng độ mới 14 ngày là quy ước vận hành, không phải lịch công bố chính thức.

```powershell
# Kiểm tra trước; source ID phải lấy từ database/trang quản trị
& .\.venv\Scripts\python.exe manage.py rebuild_cot_projection --source-id 3 --dry-run

# Chỉ cập nhật bảng hiển thị sau khi toàn bộ phiên bản vượt kiểm tra
& .\.venv\Scripts\python.exe manage.py rebuild_cot_projection --source-id 3

# Lấy lịch sử có giới hạn cho một mã thị trường từ nguồn công khai đã cấu hình
& .\.venv\Scripts\python.exe manage.py collect_cftc financial --market 090741 --since 2018-01-01 --limit 500
```

Lệnh đồng bộ không có `--limit` dùng giới hạn trang cấu hình cho đường `sync_cftc`; nên truyền giới hạn rõ ràng. Không đổi endpoint hoặc tìm cách vượt HTTP 403. Có thể nhập file xuất CFTC được phép sử dụng qua `import_cftc_observations`, giữ nguồn gốc file và checksum.

Nếu tiến trình bị dừng cưỡng bức, job có thể còn `running`. Cần xác nhận tiến trình đã dừng trước khi sửa trạng thái bằng thao tác vận hành; không tự hết hạn khóa trong khi collector có thể vẫn chạy.

## Thiết kế mô hình và kiểm định

Mỗi nghiên cứu dùng một nguồn, một loại báo cáo và một mã thị trường. Đặc trưng tại kỳ t gồm tám tỷ suất OI gần nhất, trung bình/độ lệch chuẩn của bốn tỷ suất gần nhất, và mức lệch OI hiện tại so với trung bình tám kỳ. Nhãn là tỷ suất OI ở t+7 ngày. Cửa sổ có ngày thiếu bị bỏ; OI không hữu hạn hoặc không dương bị từ chối. Không nội suy hay lấp dữ liệu thiếu.

| Thành phần | Cấu hình ban đầu | Mục đích |
| --- | --- | --- |
| Baseline | Thay đổi bằng 0%, giữ nguyên OI | Mốc so sánh có thể kiểm chứng |
| Random Forest | 80 cây, sâu tối đa 5, ít nhất 5 mẫu/lá | Học quan hệ phi tuyến trên đặc trưng trễ |
| Deep MLP | Hai tầng ẩn 32/16, ReLU, Adam, alpha 0,1; tối đa 500 vòng | Thử nghiệm mạng nơ-ron có regularization |
| Ensemble | Trung bình 50% RF + 50% MLP | Kết hợp hai mô hình mà không học trọng số từ tập test |

Ngưỡng tối thiểu 80 mẫu là điều kiện vận hành ban đầu, không bảo đảm tính đầy đủ thống kê. Một chuỗi liên tục cần tối thiểu 89 kỳ để tạo 80 mẫu. Mặc định chỉ đọc tối đa 1.500 phiên bản mới nhất; thay đổi qua `ML_MIN_SAMPLES` và `ML_MAX_OBSERVATIONS`, có giới hạn cấu hình.

Phần cuối, tối thiểu 12 mẫu và khoảng 20% số mẫu, được giữ làm holdout. Phần trước dùng ba fold mở rộng theo thời gian. Cách một mẫu tại mỗi ranh giới để nhãn train cuối sớm hơn đặc trưng validation/test đầu. Đặc trưng và nhãn MLP được chuẩn hóa chỉ từ train của lần fit tương ứng. Không chia ngẫu nhiên; không dùng early stopping ngẫu nhiên.

Chọn ứng viên bằng MAE gộp trên cross-validation, gồm cả baseline. Chỉ dùng mô hình học máy cho ước lượng kế tiếp nếu ứng viên vượt baseline trên holdout và không có cảnh báo chưa hội tụ. Nếu không đạt, giữ baseline. Đây là một cổng chấp nhận định trước; các lần thử tiếp theo trên cùng holdout vẫn có thể dẫn tới điều chỉnh quá mức nên không được coi holdout đó là bằng chứng độc lập mãi mãi.

Lưu MAE/RMSE theo **điểm phần trăm thay đổi OI**, tỷ lệ đúng hướng 0–1, khoảng train/validation/test, dự báo trên holdout, cấu hình mô hình, phiên bản thư viện, ID quan sát và dấu vân tay SHA-256. Baseline giữ nguyên được tính là hướng 0, vì thế tỷ lệ đúng hướng của nó chỉ khớp các kỳ thay đổi đúng bằng 0. Không xuất khoảng tin cậy chưa được hiệu chỉnh.

Ước lượng được gắn `is_observed_fact=False`. Nếu ngày mục tiêu đã qua so với mốc dữ liệu, trường `relative_to_cutoff` ghi `HISTORICAL_ESTIMATE`. Huấn luyện lại trên toàn bộ lịch sử để ước lượng tiếp theo không thay thế các số đo holdout đã lưu.

## Giới hạn point-in-time

Kết quả hiện tại là **đánh giá hồi cứu theo thứ tự ngày báo cáo**. Mốc cutoff chặn các phiên bản quan sát sau mốc, nhưng không chứng minh từng đặc trưng trong backtest đã có trước ngày ra quyết định lịch sử. Dữ liệu backfill hôm nay có thể chứa sửa đổi được công bố sau đó. Vì vậy chưa gọi đây là backtest point-in-time hoặc bằng chứng sử dụng trong giao dịch.

Muốn nâng lên kiểm định vận hành cần lưu liên tục các revision và thời điểm sẵn có; xây tập huấn luyện theo mốc quyết định của từng kỳ; thêm kiểm tra độ trễ công bố, drift và độ ổn định theo các giai đoạn độc lập. LSTM/Transformer chỉ nên là thử nghiệm tiếp theo khi có đủ chuỗi dài, nguồn gốc rõ ràng và thiết kế kiểm định phù hợp. Tạo báo cáo LLM tự do vẫn tạm ngưng vì chưa có cơ chế kiểm chứng từng nhận định.

## Vận hành và kiểm tra

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe manage.py migrate
& .\.venv\Scripts\python.exe manage.py train_oi_models --source-id 3 --market 090741 --report-type tff --dry-run
& .\.venv\Scripts\python.exe manage.py train_oi_models --source-id 3 --market 090741 --report-type tff
& .\.venv\Scripts\python.exe manage.py test --noinput
```

`--dry-run` chỉ kiểm tra coverage và nguồn gốc; không fit hoặc ghi experiment. `/research/` cho phép xem kết quả đã lưu; POST huấn luyện yêu cầu tài khoản staff và CSRF. `/data-health/` hiển thị nguồn, giấy phép, đồng bộ và chênh lệch giữa bảng phiên bản với bảng dashboard. Admin hỗ trợ tìm kiếm/lọc; báo cáo, phiên bản, experiment và nhật ký nghiên cứu được xem ở chế độ chỉ đọc.

Giao diện dùng CSS/JS cục bộ và bundle từ gói Python Plotly đã cài, không cần CDN để vẽ biểu đồ. `collectstatic` bao gồm bundle Plotly. Mật khẩu PostgreSQL không có giá trị mặc định viết sẵn; thiết lập qua môi trường. Khi `DEBUG=False`, phải cấu hình secret key phù hợp và cookie bảo mật; triển khai HTTPS, host và static server theo môi trường thực tế.

Kiểm tra trình duyệt, cần Chrome/Edge đã cài và server local đang chạy:

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
& .\.venv\Scripts\python.exe scripts\verify_workspace.py
```

Script chỉ đọc các trang/API, kiểm tra biểu đồ, trạng thái rỗng, menu di động, sáng/tối và lỗi JavaScript. Ảnh và log tạm ở `.qa/`, được git bỏ qua. Nó không đăng nhập, gửi form đồng bộ hoặc chạy huấn luyện trên database thật.

## Tài liệu gốc đã đối chiếu

- [scikit-learn: ví dụ dự báo bằng đặc trưng trễ](https://scikit-learn.org/stable/auto_examples/applications/plot_time_series_lagged_features.html): đối chiếu cách đánh giá theo thời gian với chia mẫu ngẫu nhiên.
- [TimeSeriesSplit](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html): cửa sổ train mở rộng và tham số gap.
- [Common pitfalls](https://scikit-learn.org/stable/common_pitfalls.html): fit bước tiền xử lý trên train, tránh rò rỉ dữ liệu qua preprocessing.
- [MLPRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.neural_network.MLPRegressor.html) và [neural network models](https://scikit-learn.org/stable/modules/neural_networks_supervised.html): tầng ẩn, chuẩn hóa và giới hạn triển khai CPU.
- [Django 5.2 constraints](https://docs.djangoproject.com/en/5.2/ref/models/constraints/): unique constraint có điều kiện để bảo vệ trạng thái đồng bộ.

Các tài liệu hỗ trợ lựa chọn kỹ thuật; chúng không chứng minh các tham số này tối ưu hoặc mô hình có lợi thế trên dữ liệu CFTC thực tế.
