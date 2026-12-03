# AI ghép nối tình nguyện viên và hoạt động

Ghép nối hai chiều dùng quy tắc và mô hình embedding đa ngôn ngữ chạy trên CPU của backend. AI so sánh ý nghĩa giữa kỹ năng/sở thích và nội dung hoạt động; các điều kiện tham gia vẫn do code kiểm tra trước. Chức năng không tự đăng ký, gửi lời mời, duyệt ứng viên hoặc chấm điểm đóng góp. [AI hỗ trợ phản hồi và bản nháp báo cáo](AI_PHAN_HOI_VA_BAO_CAO.md) dùng chung mô hình, ở mức thử nghiệm và cần người dùng kiểm tra.

## Sử dụng, điều kiện và API

Tình nguyện viên mở **Gợi ý phù hợp**, xem điểm/lý do rồi mở hoạt động để đăng ký. Nhà tổ chức chọn hoạt động trong **Ghép nối tình nguyện viên** để xem ứng viên. [Lời mời](HOAT_DONG_VA_THAM_GIA.md) là thao tác riêng do Nhà tổ chức chủ động gửi.

Trong hồ sơ, Volunteer bật **Cho phép Nhà tổ chức tìm thấy tôi trong gợi ý** rồi lưu. `matching_visible` mặc định `false`, có thể thu hồi; tắt không ảnh hưởng gợi ý hoạt động cho chính mình.

| Phương thức | API | Quyền/phạm vi |
| --- | --- | --- |
| GET | `/api/v1/matching/activities/` | Volunteer, theo hồ sơ của chính mình |
| GET | `/api/v1/organizer/activities/<id>/matching/` | Chủ hoạt động; chỉ Volunteer đang hoạt động và bật `matching_visible` |
| PATCH | `/api/v1/auth/profile/` | Chủ hồ sơ, body `{"volunteer":{"matching_visible":true}}` hoặc `false`, yêu cầu CSRF |

Chỉ xét hoạt động Công khai có `published_at`, chưa bắt đầu, còn chỗ được duyệt và Nhà tổ chức đang hoạt động. Loại người đã có đơn Chờ duyệt/Được duyệt/Bị từ chối của hoạt động; đơn tự hủy được xét lại. Loại xung đột với hoạt động Công khai khác đã được duyệt; hai hoạt động tiếp giáp giờ được chấp nhận, đơn chờ ở nơi khác không chặn gợi ý. Kiểm tra giờ/xung đột tuân theo `ACTIVITY_TIME_CHECKS_ENABLED`; xem [quy tắc thời gian](HOAT_DONG_VA_THAM_GIA.md).

Kết quả ứng viên chỉ trả ID, họ tên, điểm và giải thích phần kỹ năng/sở thích/lịch trùng, cùng trạng thái lời mời nếu có; không trả thông tin liên hệ, toàn bộ hồ sơ hoặc các khung giờ rảnh. Mỗi lần tải kiểm tra lại quyền và dữ liệu hiện tại. Không lưu lịch sử gợi ý hoặc gửi thông báo chỉ vì có gợi ý.

## Cài đặt và chuẩn bị mô hình

Chạy từ `D:\V-connect`, sau khi đã có `.venv` và cấu hình Django trong `backend/.env`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock
.\.venv\Scripts\python.exe backend/manage.py prepare_matching_model
```

Lệnh chuẩn bị cần Internet để tải các tệp mô hình công khai; không cần API key, GPU hoặc kết nối database. Lệnh kiểm tra đầu ra 384 chiều, ghi manifest và SHA-256 từng tệp sau khi tải thành công. Tải vào thư mục staging rồi mới chuyển sang thư mục dùng thật. Chạy lại sẽ kiểm tra mô hình đã chuẩn bị; dùng `--force` nếu cần tải lại. Khi thay thế, thư mục cũ được giữ dưới tên backup mà lệnh in ra.

Mô hình cố định là `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, bản ONNX lượng tử hóa từ repository `Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q`, revision `faf4aa4225822f3bc6376869cb1164e8e3feedd0`. Runtime dùng `fastembed==0.9.1` và ONNX Runtime với `CPUExecutionProvider`. Không đổi tên model trong `.env` để thay tùy ý sang mô hình khác: mã hiện tại kiểm tra đúng model và số chiều này.

Mặc định tệp nằm tại `backend/.models/matching`, đã được Git bỏ qua. Khi đưa ứng dụng sang máy khác cần chuẩn bị hoặc chuyển đầy đủ thư mục model, gồm manifest, sang máy đó. Request ghép nối chỉ mở tệp đã có với `local_files_only=True`; không tự tải model hoặc gọi dịch vụ AI bên ngoài.

Khởi động lại backend sau khi cài dependency hoặc thay biến môi trường. Mô hình được nạp lười ở lần ghép nối cần AI đầu tiên trong mỗi tiến trình.

## Cấu hình

Các giá trị sau được đọc từ `backend/.env`; đường dẫn model tương đối được tính từ thư mục `backend`.

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `MATCHING_AI_ENABLED` | `true` | Bật AI; đặt `false` để dùng quy tắc cũ |
| `MATCHING_AI_MODEL` | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | Model cố định được hỗ trợ |
| `MATCHING_AI_MODEL_DIR` | `.models/matching` | Thư mục chứa model và manifest |
| `MATCHING_AI_TIMEOUT` | `10` | Số giây chờ công việc embedding, gồm nạp model nếu chưa nạp |
| `MATCHING_AI_REQUEST_TIMEOUT` | `20` | Ngân sách mềm cho các đợt tính vector còn thiếu trong một lần ghép nối |
| `MATCHING_AI_THREADS` | `2` | Số luồng CPU của phiên ONNX |
| `MATCHING_AI_CACHE_SIZE` | `2048` | Số văn bản/vector tối đa lưu trong cache LRU của mỗi tiến trình; `0` tắt cache lưu lại |
| `MATCHING_AI_MAX_TEXTS` | `256` | Tối đa văn bản khác nhau trong mỗi đợt inference; một danh sách có thể được xử lý qua nhiều đợt |
| `MATCHING_AI_MAX_TEXT_CHARS` | `2000` | Tối đa ký tự đầu vào cho mỗi văn bản sau khi ghép các trường |
| `MATCHING_AI_MIN_SIMILARITY` | `0.35` | Ngưỡng cosine để bắt đầu cộng điểm AI |

Không đưa các cấu hình này vào biến `VITE_*`; frontend nhận trạng thái và kết quả từ API. Ngưỡng `0.35` là giá trị kỹ thuật ban đầu, chưa hiệu chỉnh trên dữ liệu vận hành.

## Đầu vào và cách tính điểm

Với mỗi hoạt động, hệ thống ghép tên hoạt động, tên kỹ năng yêu cầu và mô tả. Với hồ sơ, hệ thống ghép tên kỹ năng đã khai báo và các sở thích. Kỹ năng được sắp xếp ổn định; đầu vào bị cắt theo giới hạn ký tự. Không thêm họ tên, email, số điện thoại, bio, địa chỉ hoặc lịch rảnh vào văn bản embedding.

Sau giới hạn 2.000 ký tự, tokenizer của bản model này tiếp tục cắt ở **128 token**, gồm token đặc biệt. Phần cuối mô tả dài có thể không được mô hình đọc. Hiện chưa chia văn bản thành nhiều đoạn; tên và kỹ năng được đặt trước mô tả để giữ các thông tin chính trong đầu vào.

Hai vector được chuẩn hóa, so sánh bằng cosine `c` trong khoảng `[-1, 1]`. Khi AI chạy thành công, điểm tối đa 100 gồm:

| Thành phần | Điểm tối đa | Cách tính |
| --- | --- | --- |
| Kỹ năng khai báo trùng yêu cầu | 35 | `50 × số kỹ năng trùng / số kỹ năng yêu cầu × 0,7`; không yêu cầu kỹ năng thì 0 |
| Sở thích trùng cụm từ | 14 | `20 × 0,7` nếu có ít nhất một cụm sở thích trong tên/mô tả; bỏ khác biệt hoa thường, dấu tiếng Việt và dấu câu |
| Lịch rảnh bao phủ hoạt động | 21 | `30 × tỷ lệ thời gian được lịch rảnh bao phủ × 0,7`; lịch lặp hằng tuần theo giờ Việt Nam |
| Tương đồng nội dung bằng AI | 30 | `30 × max(0, (c - 0.35) / (1 - 0.35))` |

Từng thành phần được làm tròn hai chữ số, tổng không vượt 100. Ví dụ cosine `0.675` cộng 15/30 điểm AI. Phần trăm tương đồng hiển thị là `max(0, c) × 100`, không phải xác suất được duyệt hoặc xác suất người dùng đồng ý tham gia. Điểm AI không biến một kỹ năng suy diễn thành kỹ năng người dùng đã khai báo.

Hồ sơ không có kỹ năng và sở thích không được tạo gợi ý chỉ từ embedding. Nếu cả danh sách không có đầu vào phù hợp để chạy AI, hệ thống giữ điểm quy tắc. Trong danh sách đang dùng AI có một hồ sơ thiếu nội dung, hồ sơ đó nhận 0 điểm semantic và các thành phần còn lại vẫn theo thang 35/14/21 chung.

Điều kiện công khai, tài khoản hoạt động, quyền xem, sự đồng ý xuất hiện trong gợi ý, số chỗ còn lại, trạng thái đăng ký và xung đột lịch được lọc trước inference. Các kiểm tra thời gian vẫn tuân theo `ACTIVITY_TIME_CHECKS_ENABLED` hiện có. Sau đó mới chấm điểm toàn bộ ứng viên đủ điều kiện, loại điểm 0, sắp xếp và phân trang. Không chỉ chấm AI cho trang đang xem.

## Dự phòng, riêng tư và giới hạn vận hành

Khi còn vector cần tính mà thiếu dependency/model, manifest lỗi, timeout, worker bận hoặc inference lỗi, **toàn danh sách của response** dùng công thức quy tắc cũ: kỹ năng 50, sở thích 20, lịch rảnh 30. Không trộn hai thang điểm giữa các dòng. Tắt AI cũng dùng công thức này. Danh sách lớn hơn 256 văn bản được chia thành nhiều đợt, không còn tự chuyển sang quy tắc chỉ vì vượt tổng số đầu vào này.

API ghép nối hiện có giữ nguyên URL. Các trường bổ sung ở đầu response gồm `method`, `ai`, `component_limits`, `explanation`:

| Giá trị | Ý nghĩa |
| --- | --- |
| `method=hybrid_embeddings_v1`, `ai.status=active` | Đã áp dụng embedding; trả model và revision |
| `method=rules_v1`, `ai.status=fallback` | Đã dùng quy tắc dự phòng; `ai.reason` là mã lỗi cố định |
| `ai.status=disabled` | AI bị tắt cấu hình |
| `ai.status=not_applicable` | Không có ứng viên hoặc không có nội dung hồ sơ để so sánh |

Khi AI hoạt động, mỗi dòng có thêm `rule_score` và `semantic` với cosine, phần trăm tương đồng và điểm AI. Không trả vector, toàn bộ văn bản đầu vào, đường dẫn local hoặc exception của thư viện cho client. Giải thích là các thành phần tính điểm; không gọi mô hình sinh văn bản để suy diễn năng lực ứng viên.

Vector ghép nối được lưu thêm trong bảng nội bộ `recommendations_matchingembedding`, theo từng hồ sơ hoặc hoạt động. Bảng chỉ lưu khóa nguồn, fingerprint, vector 384 chiều, phiên bản thay đổi và trạng thái cần tính lại; không sao chép văn bản đầu vào, tên, email hoặc số điện thoại. Fingerprint bao gồm đúng nội dung dùng để embedding, model/revision, số chiều, phiên bản dựng văn bản và giới hạn ký tự. Vector là dữ liệu suy ra từ hồ sơ nên vẫn cần bảo vệ và sao lưu như dữ liệu nội bộ; không có API công khai đọc bảng này. Xóa nguồn sẽ xóa cache tương ứng.

Khi kỹ năng, sở thích, tên hoặc mô tả hoạt động thay đổi, hệ thống đánh dấu cần cập nhật trong cùng transaction. Thay đổi danh sách hoặc tên kỹ năng cũng cập nhật các nguồn liên quan. Các trường tên người, thông tin liên hệ, ảnh, địa chỉ và lịch rảnh không thuộc đầu vào embedding nên không làm tính lại vector. Lịch rảnh, sức chứa, trạng thái đăng ký và quyền xem luôn được đối chiếu riêng trên dữ liệu hiện tại; không lưu sẵn kết quả xếp hạng cuối cùng.

Mỗi lần ghép nối đối chiếu fingerprint hiện tại trước khi dùng vector, kể cả trường hợp cập nhật bằng `QuerySet.update()` bỏ qua signal. Nguồn thay đổi trong lúc tính không được ghi vector cũ thành hợp lệ. Chỉ phần thiếu hoặc không còn hợp lệ mới chạy mô hình; các văn bản giống nhau trong một lượt chỉ tính một lần. Cache đã hợp lệ có thể dùng sau khi backend khởi động lại và không cần nạp ONNX. Công tắc tắt AI và cấu hình model vẫn được kiểm tra, kể cả khi tất cả vector đã có.

Cache LRU của engine vẫn nằm trong RAM từng tiến trình và chứa văn bản đầu vào cùng vector. Văn bản có thể còn đến khi bị đẩy khỏi cache hoặc tiến trình kết thúc. Thu hồi `matching_visible`, khóa tài khoản hoặc thay đổi điều kiện tham gia được kiểm tra trước khi đọc vector cho danh sách ở request tiếp theo. API vẫn trả `no-store` và chỉ trả các trường ứng viên theo quyền hiện có.

Mỗi tiến trình có tối đa một công việc inference, không xếp hàng thêm. Timeout là giới hạn chờ mềm: công việc ONNX đã chạy không bị hủy cưỡng bức và có thể hoàn tất rồi đưa kết quả vào cache; request mới khi engine đang bận sẽ dùng quy tắc dự phòng. Ngoài timeout từng lần gọi, ghép nối kiểm tra ngân sách mềm trước và sau mỗi đợt để tránh tiếp tục tính không giới hạn. Đợt đang chạy có thể kết thúc sau ngân sách; các giá trị này không phải cam kết thời gian tối đa cho truy vấn database, chấm quy tắc hoặc toàn bộ HTTP request. Nếu một đợt lỗi, các đợt đã hoàn tất được giữ trong cache để lượt sau tiếp tục, còn toàn bộ kết quả của lượt lỗi vẫn dùng điểm quy tắc.

## Tính trước và cập nhật vector

Sau khi sao lưu, áp dụng migration mới bằng `python backend/manage.py migrate --noinput` trong `.venv`. Lần nâng cấp này bổ sung bảng cache; không sửa nội dung hồ sơ hoặc hoạt động.

Tính trước các nguồn hiện có từ thư mục gốc:

```powershell
.\.venv\Scripts\python.exe backend/manage.py precompute_matching_embeddings
```

Mặc định lệnh xử lý một lượt, tối đa 512 nguồn cần cập nhật, mỗi nhóm tối đa 64 nguồn và không vượt `MATCHING_AI_MAX_TEXTS`. Nếu còn nhiều nguồn, chạy lại, tăng `--limit` hoặc dùng `--loop`; nguồn đã có vector hợp lệ sẽ được bỏ qua. `--batch-size` cho phép đổi kích thước nhóm trong giới hạn đã cấu hình.

Duy trì tiến trình cập nhật để xử lý các nguồn mới hoặc vừa thay đổi, tách khỏi tiến trình phục vụ website:

```powershell
.\.venv\Scripts\python.exe backend/manage.py precompute_matching_embeddings --loop
```

Lệnh nền không gửi thông tin ra ngoài và không tự tải model. Signal chỉ đánh dấu cần cập nhật, không chạy mô hình trong thao tác lưu hồ sơ. Nếu chưa chạy tiến trình nền, request ghép nối sẽ tự tính phần vector còn thiếu trong giới hạn tài nguyên rồi lưu lại. Với dữ liệu lớn, nên tính trước để giảm thời gian của lần mở trang đầu tiên. Có thể dùng `scripts/dev.ps1 -Target matching-ai` nếu máy cho phép chạy PowerShell script. Không cần chạy lại lệnh chuẩn bị hoặc tải lại model mỗi khi dữ liệu thay đổi.

## Kiểm tra cache và danh sách lớn ngày 01/12/2026

[Số đo đầy đủ](AI_GHEP_NOI_CACHE_HIEU_SUAT.json) dùng 301 hoạt động tổng hợp trong database kiểm thử riêng, tạo 302 văn bản khác nhau. Mô hình thật chạy CPU hai luồng, giới hạn 256 văn bản mỗi đợt, timeout từng lần gọi 10 giây và ngân sách mềm 20 giây. Đầu vào được chia thành hai đợt **256 + 46**, không chuyển sang quy tắc vì vượt 256 văn bản.

| Pha đo | Thời gian phần xếp hạng và cache | Văn bản đưa vào engine | Số truy vấn SQL trong pha |
| --- | --- | --- | --- |
| Chưa có vector, chưa nạp mô hình | 9,200 giây | 302 | 36 |
| Đã có cache, cùng tiến trình | 0,588 giây | 0 | 17 |
| Đã có cache, sau khi xóa trạng thái engine trong RAM | 0,468 giây | 0 | 17 |

Điểm, thành phần điểm, cosine đã làm tròn và toàn bộ thứ tự xếp hạng giống nhau ở ba pha. Pha cuối mô phỏng mất cache/model trong RAM bằng `reset_embedding_state()`, không phải thử khởi động một máy chủ mới. Lần dùng cache không gọi engine nên cũng không cần nạp lại model. Đo từ `rank_matches()` với các nguồn đã lấy và prefetch quan hệ; thời gian chưa bao gồm tải nguồn, xác thực, serialize, mạng hoặc render trang. Đây là một lượt trên máy hiện tại, không phải số đo p95, kiểm thử tải đồng thời hay chứng minh chất lượng gợi ý tăng.

Kiểm thử API bổ sung kiểm tra cả hai chiều với hơn 300 nguồn, xếp hạng toàn bộ trước phân trang, thu hồi đồng ý/khóa tài khoản khi cache đã có, và lỗi ở đợt thứ hai trả toàn bộ về điểm quy tắc. Các kiểm thử cache kiểm tra thay đổi nội dung, tên/danh sách kỹ năng, rollback, cập nhật bỏ qua signal, vector lỗi và nguồn thay đổi trong lúc inference.

Chạy phép đo mô hình thật trong database kiểm thử riêng bằng runner của dự án:

```powershell
$env:MATCHING_AI_CACHE_BENCHMARK='true'
.\.venv\Scripts\python.exe backend/manage.py test apps.reports.tests.test_matching_cache_benchmark --noinput
```

Kết quả mới được ghi vào `tmp/matching-cache-benchmark.json`, không ghi đè số đo lưu trong tài liệu. Không chạy đồng thời với backend tests hoặc Playwright khác dùng cùng database kiểm thử. Nếu không bật biến này, riêng ca benchmark được bỏ qua; các kiểm thử nghiệp vụ vẫn dùng inference mô phỏng và không cần model.

Embeddings không hiểu chắc chắn phủ định, điều kiện cá nhân hoặc mọi cách diễn đạt. Chỉ khai báo lịch rảnh mới được dùng tính điểm lịch; không suy lịch từ sở thích. Model không được huấn luyện thêm trên dữ liệu V-Connect và không dùng dữ liệu nhạy cảm để suy đoán năng lực. Quyết định tham gia và xét duyệt vẫn do người dùng.

## Đánh giá mô hình thật

Bộ [20 cặp tiếng Việt](AI_GHEP_NOI_DANH_GIA.json) là dữ liệu tổng hợp, gán nhãn thủ công, không có thông tin người thật. Mỗi ca gồm một hồ sơ, một hoạt động được gán nhãn phù hợp hơn và một hoạt động gần chủ đề nhưng ít phù hợp hơn. Có 15 ca khác cách diễn đạt và 5 ca kiểm soát khớp kỹ năng trực tiếp. Hai hoạt động đều có điểm lịch bằng 0.

Lượt chạy mô hình thật ngày 08/11/2026 trong [báo cáo JSON](AI_GHEP_NOI_DANH_GIA_KET_QUA.json), dùng đúng bộ dựng văn bản và công thức production:

| Cách xếp hạng | Hoạt động dương cao hơn | Bằng điểm | Hoạt động âm cao hơn |
| --- | --- | --- | --- |
| Quy tắc cũ | 5/20 | 15/20 | 0/20 |
| Cosine mô hình | 19/20 | 0/20 | 1/20 |
| Điểm kết hợp triển khai | 19/20 | 1/20 | 0/20 |

Ca hỗ trợ di chuyển cho người khuyết tật có cosine hoạt động dương cao hơn nhưng cả hai đều dưới ngưỡng `0.35`, nên điểm kết hợp bằng nhau. Ca thiết kế đồ họa có thứ tự cosine sai; điểm kỹ năng khai báo giữ thứ tự đúng trong công thức kết hợp. Chẩn đoán câu sở thích có phủ định vẫn cho cosine khoảng `0.414` với hoạt động nấu ăn, cho thấy không thể xem embedding là xác nhận mong muốn tham gia.

Đây là kết quả trên **20 cặp tổng hợp**, không phải độ chính xác chung của hệ thống, không đo tỉ lệ được duyệt, tỉ lệ chấp nhận lời mời hoặc chất lượng với hồ sơ thực tế. Bộ dữ liệu chưa đại diện vận hành và không dùng để điều chỉnh ngưỡng/trọng số sau khi xem kết quả. Cần bộ đánh giá độc lập, có sự đồng ý sử dụng dữ liệu và thêm ngữ cảnh thực tế trước khi hiệu chỉnh.

Chạy lại từ thư mục gốc; lệnh chỉ đọc bộ dữ liệu và gọi model local, không cần truy cập MySQL:

```powershell
.\.venv\Scripts\python.exe scripts/evaluate_matching_ai.py --output tmp/matching-ai-evaluation.json
.\.venv\Scripts\python.exe -m unittest discover -s scripts -p test_matching_ai_evaluation.py -v
```

Báo cáo lưu model revision, checksum bộ dữ liệu, kết quả từng ca và kết quả riêng từng nhóm. `--minimum-accuracy` là tùy chọn kiểm tra ngưỡng tỉ lệ xếp đúng của **điểm kết hợp**, không phải số đo xác suất.

Kiểm thử nghiệp vụ dùng inference mô phỏng để kiểm tra công thức, vector lỗi, dự phòng, hồ sơ rỗng, phân trang và phân quyền. Luồng model thật kiểm tra điểm AI, bật/thu hồi quyền xuất hiện và gửi/chấp nhận lời mời; đây là kiểm tra tích hợp, tách biệt với chất lượng ngữ nghĩa ở bảng đánh giá trên. Cờ hồ sơ được bổ sung bởi migration `accounts.0006_volunteerprofile_matching_visible`; migration của app `recommendations` bổ sung cache vector. Tối ưu cache và chia đợt không thay đổi trọng số, ngưỡng cosine hoặc mô hình đã dùng trong phép đánh giá chất lượng.

Chạy kiểm thử trình duyệt với model thật đã chuẩn bị và database kiểm thử riêng theo hướng dẫn runner của dự án:

```powershell
$env:E2E_MATCHING_AI='true'
.\.venv\Scripts\python.exe scripts/test_e2e.py matching-ai-flow.spec.js matching-ai-ui.spec.js matching.spec.js volunteer-matching-ui.spec.js volunteer-discovery-flow.spec.js invitations.spec.js
```

`matching-ai-flow.spec.js` bắt buộc API báo AI đang hoạt động với đúng model/revision; không chấp nhận kết quả quy tắc dự phòng. Khi không đặt `E2E_MATCHING_AI=true`, riêng ca này được bỏ qua để các lượt kiểm thử không có model vẫn chạy được.
