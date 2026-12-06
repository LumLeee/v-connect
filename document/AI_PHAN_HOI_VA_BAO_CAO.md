# AI hỗ trợ phản hồi và bản nháp báo cáo

Cập nhật ngày 01/12/2026. Phân tích phản hồi kết hợp mô hình embedding dùng cho [ghép nối](AI_GHEP_NOI.md) với một bộ phân loại cảm xúc riêng; bản nháp báo cáo tiếp tục dùng embedding để chọn trích dẫn. Cả hai chạy trên backend, không cần API key hoặc mô hình sinh văn bản. Cần chuẩn bị thêm mô hình cảm xúc một lần; các yêu cầu sử dụng hằng ngày chạy offline. Đây là công cụ hỗ trợ thử nghiệm; người dùng đọc nguồn và quyết định xử lý.

## Sử dụng

Nhà tổ chức mở **Phản hồi hoạt động** của hoạt động mình quản lý, chọn mức sao và thứ tự rồi bấm **Phân tích AI**. Admin dùng nút này trong **Quản lý phản hồi**, theo bộ lọc Tất cả/Chưa ẩn/Đã ẩn. Phân tích áp dụng cho phạm vi bộ lọc qua các trang, tối đa số mẫu cấu hình; không chỉ cho trang danh sách đang mở. Kết quả cho biết phạm vi, số phản hồi được xem, giới hạn mẫu, thời điểm lấy dữ liệu, nhãn gợi ý, chủ đề, trích dẫn và nội dung cần đọc lại.

Mở **Rà soát nhãn từng phản hồi** để xác nhận hoặc sửa nhãn của từng mẫu đã phân tích, kể cả mẫu không có cờ cảnh báo. Bốn nhãn thống nhất là **Tích cực**, **Trung tính**, **Cần cải thiện** và **Chưa rõ**. Gợi ý ban đầu vẫn được hiển thị riêng; **Nhãn bạn rà soát** là đánh giá của tài khoản hiện tại, không phải nhãn chung được ghi đè giữa Nhà tổ chức và Admin. Sau khi ghi nhận, hệ thống lưu thời gian và hiển thị lại nhãn khi phân tích lại cùng nội dung. Việc này không sửa lời phản hồi, số sao, số đếm AI, không tự ẩn phản hồi và **không tự huấn luyện lại mô hình**.

Nhà tổ chức hoặc Admin mở **Mẫu báo cáo tổng kết** của hoạt động Hoàn thành đủ điều kiện lập tổng kết rồi bấm **Soạn bản nháp AI**. Có thể sửa tiêu đề và các đoạn ngay trên trang, xem phản hồi làm căn cứ rồi sao chép. Tạo lại bản nháp sau khi đã chỉnh sửa cần xác nhận thay thế; lỗi tạo lại giữ nội dung đang sửa. Bản nháp chưa được lưu vào database hoặc tự phát hành. Nút in/lưu PDF của mẫu tổng kết vẫn sử dụng dữ liệu báo cáo gốc; sao chép là cách lấy nội dung bản nháp đã chỉnh sửa.

Khi có chỉnh sửa, giao diện cảnh báo trước khi rời hoặc tải lại trang. Văn bản bản nháp được giữ trong `sessionStorage`, tách theo tài khoản và hoạt động, để khôi phục khi tải lại cùng tab. Bản lưu có giới hạn kích thước và tuổi tối đa bảy ngày; đóng tab sẽ kết thúc kho phiên của tab. Không lưu mật khẩu, đối tượng bằng chứng hoặc toàn bộ response AI; văn bản có thể chứa trích dẫn vốn đã nằm trong bản nháp. Khi khôi phục, giao diện kiểm tra lại quyền và fingerprint đầy đủ qua API trước khi hiện nội dung. Nguồn thay đổi sẽ giữ phần đang sửa kèm cảnh báo và khóa sao chép; mất quyền sẽ xóa bản lưu. Có nút xóa bản nháp; trình duyệt chặn bộ nhớ sẽ hiện thông báo và vẫn cho sửa trên trang.

## Mô hình và phần quy tắc

Mô hình embedding cố định là `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, ONNX lượng tử hóa, 384 chiều, revision `faf4aa4225822f3bc6376869cb1164e8e3feedd0`. Runtime dùng FastEmbed/ONNX Runtime trên CPU. Cài và chuẩn bị một lần theo [hướng dẫn model](AI_GHEP_NOI.md); request chỉ dùng tài sản local, không tự tải hoặc gọi dịch vụ AI ngoài.

Phân tích phản hồi trước hết so sánh vector với các câu nguyên mẫu cố định để gợi ý nhãn và chủ đề như tổ chức, lịch trình, hậu cần, phối hợp, an toàn, ý nghĩa. Embedding không phải bộ phân loại cảm xúc được huấn luyện riêng; độ tương đồng không phải xác suất đúng. Điểm sao không được đưa vào bộ phân tích văn bản để suy nhãn cảm xúc. Nội dung yếu, nhiều chiều hoặc có phủ định có thể được để **Chưa rõ**.

Khi bật `FEEDBACK_SENTIMENT_ENGINE=onnx`, hệ thống chạy thêm bộ phân loại `lxyuan/distilbert-base-multilingual-cased-sentiments-student`, bản ONNX lượng tử hóa từ `Xenova/distilbert-base-multilingual-cased-sentiments-student`, revision `9d9ac661fd7b0b48535a1fc99b20ae6947629e65`. Tệp trọng số khoảng 129,66 MiB, giấy phép Apache 2.0. Theo [thẻ mô hình gốc](https://huggingface.co/lxyuan/distilbert-base-multilingual-cased-sentiments-student), mô hình học qua distillation trên 12 ngôn ngữ; tiếng Việt không nằm trong nhóm ngôn ngữ huấn luyện được công bố. Vì vậy đây là thử nghiệm chuyển giao sang phản hồi tiếng Việt, không phải mô hình đã được huấn luyện và xác nhận riêng cho tiếng Việt của V-Connect. [Bản chuyển đổi ONNX](https://huggingface.co/Xenova/distilbert-base-multilingual-cased-sentiments-student) được khóa revision và SHA-256 từng tệp, kiểm tra cấu trúc và chạy thử trước khi nhận vào thư mục model.

Chính sách `embedding_then_distilled_v1` giữ các nhãn đã xác định của embedding. Chỉ mẫu đang **Chưa rõ** được bộ phân loại bổ sung nhãn nếu điểm đầu ra ít nhất `0,50` và chênh lệch hai nhãn cao nhất ít nhất `0,25`. Các giá trị này được chọn trên bộ phát triển V4 rồi cố định trước khi đánh giá tập giữ lại; không điều chỉnh sau khi xem kết quả tập giữ lại. Điểm đầu ra softmax và độ tương đồng embedding là hai loại tín hiệu khác nhau, đều không phải xác suất nhãn đúng. Mẫu bị cắt theo giới hạn token không được dùng để ép gán nhãn; phạm vi bị cắt được thông báo. Nguồn, mô hình và revision của từng nhãn được trả riêng để phân biệt nhãn từ embedding và bộ phân loại bổ sung.

Cờ rà soát quảng cáo/an toàn có nguồn **quy tắc** riêng (`source=rules`). Mô hình có thể bổ sung tín hiệu ủng hộ (`ai_supported`), nhưng điều đó không biến cờ quy tắc thành kết luận AI. Quy tắc tìm kết hợp dấu hiệu thương mại và hành động liên hệ, hoặc cách diễn đạt sự việc an toàn; có kiểm tra phủ định và tình huống giả định. Các dấu hiệu này hẹp và bỏ sót nhiều cách diễn đạt. **Không có cờ không có nghĩa là không có sự cố hoặc quảng cáo.** Không tự ẩn, chặn người dùng, xác nhận sự cố hoặc thay đổi điểm phản hồi. Danh sách gốc vẫn cần được đọc; các mục Chưa rõ cũng được đưa vào phần xem lại.

Bản quy tắc `vietnamese_review_v2` xét phủ định theo từng mệnh đề, bổ sung cách diễn đạt thương tích/đe dọa cụ thể và phân biệt sự việc xảy ra trong buổi tập huấn với nội dung chỉ dùng để hướng dẫn hoặc giả định. Chuẩn hóa Unicode hỗ trợ văn bản tiếng Việt được dán từ nguồn khác. Các cụm khẳng định như “không gian”, “không chỉ”, “không những”, “không ngừng” không còn tự làm nhãn chuyển sang Chưa rõ; ngưỡng và câu nguyên mẫu của model vẫn giữ nguyên. Cờ rà soát được bổ sung bởi quy tắc, không được diễn giải thành mô hình AI đã học thêm khả năng phát hiện sự cố.

Trích dẫn tham khảo trong phân tích phản hồi là nội dung nguyên văn từ một số nhóm nhãn được gợi ý, không phải bản tóm tắt đại diện thống kê. Trong bản nháp báo cáo, AI chọn tối đa bốn đoạn nguyên văn bằng độ gần tâm nội dung và độ đa dạng; có xét các nhóm điểm sao thấp/cao để giữ góc nhìn khác nhau. Điểm sao là dữ liệu nguồn, không phải xác nhận cảm xúc của AI.

Số liệu và các đoạn nối của bản nháp báo cáo được tạo bằng **mẫu cố định từ dữ liệu thật**: số đơn theo trạng thái, người được duyệt và điểm danh, điểm đóng góp, số phản hồi hợp lệ, điểm trung bình. MiniLM chỉ chọn trích dẫn; không viết văn bản tự do, bịa kết quả, suy người thụ hưởng, chi phí, tác động hoặc mức hài lòng của người chưa phản hồi. Mỗi trích dẫn có mã phản hồi nguồn, các phần số liệu có trường nguồn để kiểm tra lại.

## Quyền, phạm vi và dữ liệu thay đổi

- Nhà tổ chức chỉ phân tích phản hồi và lập nháp cho hoạt động của mình. Admin có phạm vi quản lý; Tình nguyện viên và khách không được gọi API quản lý này.
- Phản hồi bị ẩn không được đưa vào model, số liệu hoặc bản nháp của Nhà tổ chức. Admin có thể phân tích nội dung bị ẩn khi bộ lọc quản lý cho phép. Chỉ nội dung văn bản được đưa vào model, không tự ghép danh tính, email hoặc lý do ẩn; thông tin do người dùng tự viết trong nội dung vẫn có thể nằm trong văn bản đó.
- API trả `no-store`, thời điểm tạo và fingerprint nguồn. Đổi bộ lọc, tải lại danh sách, ẩn phản hồi hoặc thay đổi dữ liệu cần phân tích/tạo nháp lại. Nếu nguồn thay đổi trong lúc xử lý, API trả `409 source_changed` thay vì trả trích dẫn cũ. Bản nháp nhận fingerprint của mẫu tổng kết hiện tại để phát hiện số liệu đã đổi.
- Giới hạn mẫu được hiển thị rõ. Phần embedding chia phản hồi dài thành đoạn ngắn và giới hạn số đoạn theo cửa sổ 128 token; bộ phân loại cảm xúc có giới hạn riêng tối đa 256 token. Cả hai vẫn có thể mất ngữ cảnh. Không dùng kết quả mẫu để kết luận toàn bộ người tham gia.

Cache vector và cache đầu ra bộ phân loại nằm trong RAM từng tiến trình, theo giới hạn LRU tương ứng. Văn bản có thể còn trong khóa cache tới khi bị đẩy ra hoặc tiến trình kết thúc; không ghi nội dung vào log. Quyền và trạng thái ẩn vẫn được kiểm tra lại trước mỗi request.

Việc rà soát nhãn có bảng `FeedbackSentimentReview` riêng, lưu nối tiếp lịch sử: mã phản hồi, người rà soát, thời gian, nhãn đã chọn, gợi ý ban đầu và thông tin mô hình/chính sách. Không sao chép văn bản phản hồi hoặc số sao vào bảng này; hash nội dung dùng để nhận biết nguồn đã thay đổi. Token ký phía máy chủ ràng buộc tài khoản, vai trò, phản hồi, hash nguồn và gợi ý gốc, có hiệu lực 24 giờ. Client không được tự khai báo mô hình hoặc gợi ý ban đầu. Nguồn đổi trả `409`; mất quyền không được lưu nhãn. Gửi lại cùng mã yêu cầu và dữ liệu chỉ tạo một bản ghi. Nhật ký thao tác lưu nhãn và mã lượt rà soát, không lưu nội dung hoặc token.

Nhãn này là nhận định của người đang đọc gợi ý AI, chưa phải bộ nhãn độc lập hoặc đồng thuận của nhiều người. Dữ liệu chỉ được giữ để phục vụ rà soát và đánh giá có chủ đích về sau; không tự chuyển ra dịch vụ ngoài hoặc đưa vào huấn luyện. Phần bổ sung này cần migration `feedback/0002_feedbacksentimentreview` và `reports/0008_alter_auditevent_action`.

## Cấu hình và dự phòng

Các biến nằm trong `backend/.env`, chỉ backend đọc:

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `MATCHING_AI_ENABLED` | `true` | Công tắc chung của dịch vụ embedding; tắt cũng làm phản hồi/báo cáo dùng dự phòng |
| `FEEDBACK_AI_ENABLED` | `true` | Bật nhãn/chủ đề bằng model cho phản hồi |
| `FEEDBACK_AI_MAX_ITEMS` | `40` | Tối đa phản hồi trong một lần phân tích, phạm vi hỗ trợ 1–80 |
| `FEEDBACK_SENTIMENT_ENGINE` | `onnx` | Kết hợp bộ phân loại cảm xúc; đặt `embedding` để chỉ dùng cách cũ |
| `FEEDBACK_SENTIMENT_MODEL_DIR` | `.models/sentiment` | Thư mục model, đường dẫn tương đối tính từ `backend` |
| `FEEDBACK_SENTIMENT_THREADS` | `2` | Số luồng CPU của bộ phân loại |
| `FEEDBACK_SENTIMENT_CACHE_SIZE` | `512` | Số văn bản tối đa trong cache LRU mỗi tiến trình |
| `FEEDBACK_SENTIMENT_MAX_TEXTS` | `80` | Số văn bản tối đa mỗi yêu cầu của bộ phân loại |
| `FEEDBACK_SENTIMENT_MAX_TEXT_CHARS` | `2000` | Giới hạn ký tự mỗi văn bản |
| `FEEDBACK_SENTIMENT_MAX_TOKENS` | `256` | Giới hạn token mỗi văn bản, cho phép cấu hình 8–256 |
| `FEEDBACK_SENTIMENT_TIMEOUT` | `10` | Số giây chờ mềm cho công việc phân loại |
| `REPORT_AI_ENABLED` | `true` | Bật AI chọn trích dẫn cho bản nháp báo cáo |
| `REPORT_AI_MAX_FEEDBACK` | `40` | Tối đa phản hồi hợp lệ mới nhất được xét cho bản nháp, phạm vi hỗ trợ 1–80 |

Phần embedding dùng lại các biến `MATCHING_AI_*`: timeout 10 giây, CPU 2 luồng, cache 2.048 văn bản và giới hạn 256 đầu vào theo [hướng dẫn ghép nối](AI_GHEP_NOI.md). Bộ phân loại cảm xúc có worker riêng, xử lý từng nhóm tối đa 8 văn bản, CPU mặc định 2 luồng và cache 512 văn bản. Mỗi engine chỉ nhận một công việc inference đang chạy trong từng tiến trình. Timeout là giới hạn chờ mềm; công việc đang chạy không bị hủy cưỡng bức. Các tài nguyên này được nhân theo số tiến trình backend; chưa có phép đo tải nhiều người dùng để cam kết thời gian phản hồi. Khởi động lại backend sau khi đổi cấu hình.

Chuẩn bị mô hình cảm xúc từ thư mục gốc dự án; lệnh tải model không đọc phản hồi trong database:

```powershell
.\.venv\Scripts\python.exe backend/manage.py prepare_sentiment_model
```

Nếu đã có đúng các tài sản model cố định trên máy khác, có thể sao chép offline bằng đường dẫn tuyệt đối đến thư mục chứa `config.json`, `tokenizer.json`, các tệp tokenizer phụ và `onnx/model_quantized.onnx`. Ví dụ dưới đây dùng thư mục nguồn do bạn tự chuẩn bị:

```powershell
.\.venv\Scripts\python.exe backend/manage.py prepare_sentiment_model --source-dir "D:\AI-models\sentiment-assets"
```

Lệnh kiểm tra hash, cấu hình và inference trước khi chuyển thư mục tạm thành bản sử dụng. Model đã hợp lệ được giữ; `--force` chỉ thay sau khi kiểm tra thành công và giữ bản sao model cũ. Chuẩn bị thêm model MiniLM theo hướng dẫn ghép nối nếu chưa có. Request không tự tải model hoặc gửi phản hồi ra mạng.

Khi bộ phân loại cảm xúc thiếu model/dependency, timeout, bận hoặc trả dữ liệu lỗi, hệ thống **giữ kết quả embedding** và thông báo bộ phân loại chưa khả dụng. Nếu embedding cũng không hoạt động, nhãn được để Chưa rõ và hướng dẫn đọc thủ công; cờ quy tắc vẫn hoạt động với nguồn ghi rõ. Bản nháp báo cáo tiếp tục có số liệu và đoạn nối từ mẫu cố định, nhưng không có trích dẫn do AI chọn khi embedding không hoạt động. Trạng thái AI tổng thể và `sentiment_model.status` được ghi riêng, tránh coi embedding đang active là bộ phân loại cảm xúc đã chạy. Không hiển thị exception hoặc đường dẫn model cho người dùng.

## API

Các endpoint dùng phiên đăng nhập và CSRF với POST. Các yêu cầu phân tích/soạn nháp có giới hạn `ai_analysis=12/minute` theo người dùng; lưu nhãn dùng giới hạn người dùng chung:

| Endpoint | Dữ liệu POST | Phạm vi |
| --- | --- | --- |
| `/api/v1/organizer/activities/<id>/feedback/ai-analysis/` | `rating=all\|1\|2\|3\|4\|5`, `ordering=newest\|oldest` | Phản hồi hợp lệ của hoạt động thuộc Nhà tổ chức |
| `/api/v1/admin/feedback/ai-analysis/` | `status=all\|visible\|hidden`, `activity` là UUID tùy chọn | Phạm vi quản lý phản hồi của Admin, có thể giới hạn theo hoạt động |
| `/api/v1/reports/activities/<id>/ai-draft/` | `{}` hoặc `expected_source_fingerprint` là SHA-256 của mẫu tổng kết hiện tại | Hoạt động đủ điều kiện tổng kết, theo quyền Nhà tổ chức/Admin |
| `/api/v1/feedback/<id>/ai-review/` | `review_token`, `label=positive\|neutral\|negative\|uncertain`, `request_id` là UUID | Nhà tổ chức với phản hồi còn hợp lệ, chưa ẩn của hoạt động mình quản lý; Admin trong phạm vi quản lý |

Chỉ nhận các trường đã khai báo, không nhận prompt hoặc số liệu tự truyền từ client. Phản hồi phân tích gồm `ai`, `sentiment_model`, `policy`, `scope`, `source_fingerprint`, `sentiments`, `topics`, `summary`, `review_items`, `entries`, `limitations`. Mỗi phần tử `entries` có nội dung nguồn, nhãn/nguồn mô hình, token rà soát và `my_review` mới nhất của tài khoản hiện tại nếu nội dung vẫn khớp. Lưu nhãn trả `201` khi tạo mới, `200` khi gửi lại cùng yêu cầu; không có API sửa hoặc xóa lịch sử này. Bản nháp gồm `ai`, `source`, `draft.sections`, `evidence`, `limitations`. `method=local_extractive_report_v1` chỉ khi AI đã chọn trích dẫn; dự phòng là `facts_template_v1`.

Danh sách quản lý `GET /api/v1/admin/feedback/` và phần phân tích dùng chung bộ lọc trạng thái/hoạt động. Khi có `activity`, mã không hợp lệ trả 400, mã không tồn tại trả 404; không tự chuyển sang toàn hệ thống. Bỏ bộ lọc hoạt động trên giao diện mới mở lại phạm vi chung. Khi ẩn phản hồi hoặc đổi phạm vi, cần phân tích lại.

## Đánh giá chất lượng ngày 09/11/2026

Hai bộ đều là dữ liệu tổng hợp, không chứa người thật. Không dùng các kết quả nhỏ này làm độ chính xác vận hành, cam kết phát hiện sự cố hoặc quyết định xử lý tự động.

**V1: chẩn đoán ban đầu.** [Fixture](AI_PHAN_HOI_DANH_GIA.json) gồm 20 câu cảm xúc và 8 tình huống rà soát, SHA-256 `6a7ba7d54fdfb481df17f04192466f631d50d403d65e2858824b151e795e22a2`, được cố định trước lần chạy model đầu tiên. [Kết quả nguyên bản](AI_PHAN_HOI_DANH_GIA_KET_QUA.json) giữ nguyên: 12/20 nhãn trùng kỳ vọng, 10 câu Chưa rõ; trong 17 câu có nhãn cảm xúc xác định, model trả nhãn cho 10 câu, đúng 9. Cờ quảng cáo nhận ra 0/2, cờ sự cố 1/3 và có 1 cảnh báo nhầm. Sau kết quả này nhóm bổ sung quy tắc rà soát riêng, vì vậy **v1 hiện là dữ liệu chẩn đoán phát triển**, không còn là kiểm tra độc lập cho thuật toán đã sửa.

**V2: kiểm tra độc lập sau khi bổ sung quy tắc.** [Fixture mới](AI_PHAN_HOI_DANH_GIA_V2.json) gồm 20 câu cảm xúc mới và 8 tình huống mới, SHA-256 `e71ad02ff3aa51fa04140c7ad8fee8edbce74f8af526b4d5529073513bc91773`. Người kiểm tra cố định v2 trước khi đọc phần quy tắc mới hoặc chạy model. Không sửa ngưỡng, nguyên mẫu hay quy tắc dựa trên kết quả v2.

Đoạn và bảng V2 dưới đây ghi nhận lần đánh giá lịch sử ngày 09/11/2026. Những hạn chế đã công bố sau đó được dùng để định hướng cải tiến, vì vậy V2 không còn là tập kiểm tra độc lập cho phiên bản hiện tại. Các phần sau giữ phép đo lịch sử V3 và phép đo bộ phân loại bổ sung trên V4.

| Phép đo trên v2 | Kết quả |
| --- | --- |
| Nhãn trùng kỳ vọng, tính cả Chưa rõ | 12/20 |
| Số câu được để Chưa rõ | 12/20 |
| Phủ nhãn trên 16 câu có cảm xúc xác định | 8/16 |
| Đúng trong các câu có cảm xúc xác định đã được gán nhãn | 8/8; chỉ 8 câu, không phải độ chính xác vận hành 100% |
| Macro F1, gồm lớp Chưa rõ | 0,5833 |
| Cờ quảng cáo trên cả 28 câu | 2/2 nhận ra, 0 cảnh báo nhầm; cả hai do quy tắc kích hoạt |
| Cờ sự cố trên cả 28 câu | 0/3 nhận ra, 0 cảnh báo nhầm |
| Thời gian phân tích model trong lần chạy v2 | Khoảng 3,297 giây trên máy kiểm thử, không phải cam kết độ trễ |

[Kết quả v2 đầy đủ](AI_PHAN_HOI_DANH_GIA_V2_KET_QUA.json) ghi ma trận nhầm lẫn, các ca lỗi, nhãn Chưa rõ và nguồn quy tắc/AI riêng. Ba phản ánh sự cố bị bỏ sót gồm bị vật nặng rơi vào chân, đe dọa trong buổi tập huấn và đứt tay do kính. Điều này cho thấy giới hạn rõ của dấu hiệu hiện tại: phải đọc toàn bộ phản hồi, không chỉ các mục có cờ. Không có mô hình phát hiện sự cố đáng tin cậy đã được xác minh ở đây. Muốn cải thiện tiếp cần bộ dữ liệu mới, đánh giá có nhiều người gán nhãn và tập kiểm tra chưa được dùng để sửa thuật toán.

Chạy bộ dữ liệu cũ với nhánh embedding của mã hiện tại từ thư mục dự án; đây không phải tái tạo chính xác thuật toán lịch sử nếu mã đã thay đổi:

```powershell
.\.venv\Scripts\python.exe scripts/evaluate_feedback_ai.py --engine embedding --dataset document/AI_PHAN_HOI_DANH_GIA_V2.json --output tmp/feedback-ai-evaluation-v2.json
.\.venv\Scripts\python.exe -m unittest discover -s scripts -p test_feedback_ai_evaluation.py -v
```

Không ghi đè kết quả v1 để giả làm kết quả thuật toán mới. Công cụ báo lỗi nếu model không active, batch bị cắt hoặc số kết quả không khớp. Bộ kiểm tra công cụ kiểm tra metric, cách tính cả nhãn Chưa rõ, nguồn cờ, tương ứng đầu vào và việc không truyền điểm sao vào model.

## Đánh giá trước và sau thay đổi ngày 30/11/2026

[Bộ V3](AI_PHAN_HOI_DANH_GIA_V3.json) gồm 48 câu có nhãn cảm xúc (12 câu mỗi nhãn) và 24 tình huống rà soát, tổng cộng 72 câu khác các bộ cũ. Một tác nhân riêng soạn bộ này mà không đọc mã phân tích hoặc kết quả cũ; tệp được cố định trước khi chạy model, SHA-256 `43fa05496019cdaab53442e4056ef2e2bd0cb61675419e281dab0387e13b3cf4`. Đây là dữ liệu tổng hợp được soạn riêng, chưa phải dữ liệu vận hành hoặc bộ nhãn được nhiều người xác nhận độc lập. Phần này là bằng chứng lịch sử của thay đổi quy tắc ngày 30/11; không dùng V3 để khẳng định chất lượng độc lập cho bộ phân loại kết hợp hiện tại. Phép đo mới dùng tập giữ lại V4 riêng.

Chạy bản mã trước thay đổi và bản mới trên cùng dữ liệu, cùng model local. [Kết quả trước](AI_PHAN_HOI_DANH_GIA_V3_TRUOC.json) và [kết quả sau](AI_PHAN_HOI_DANH_GIA_V3_KET_QUA.json) lưu SHA-256 mã phân tích, fixture, ma trận nhầm lẫn và các ca dự đoán. Các kết quả V1/V2 nguyên bản được giữ lại, không ghi đè.

| Phép đo trên cùng V3 | Trước | Sau |
| --- | --- | --- |
| Nhãn cảm xúc trùng kỳ vọng, tính cả Chưa rõ | 20/48 | 20/48 |
| Số câu Chưa rõ | 34/48 | 34/48 |
| Cờ sự cố trên toàn bộ 72 câu | 0/13 nhận ra; 1 cảnh báo nhầm | 10/13 nhận ra; 1 cảnh báo nhầm |
| Cờ quảng cáo trên toàn bộ 72 câu | 1/6 nhận ra; 0 cảnh báo nhầm | 1/6 nhận ra; 0 cảnh báo nhầm |

Cải thiện đo được nằm ở các dấu hiệu rà soát sự cố, do quy tắc kích hoạt. Phân loại cảm xúc và quảng cáo chưa cải thiện trên bộ này; vẫn cần đọc toàn bộ phản hồi gốc. Những kết quả nhỏ này không chứng minh khả năng phát hiện sự cố hoặc cảm xúc đáng tin cậy trong thực tế. Không so thời gian hai lượt vì cache/làm nóng khác nhau; không đưa điểm sao vào bộ phân tích. Bước đánh giá tiếp theo cần dữ liệu được đồng ý sử dụng, nhiều người gán nhãn và tập kiểm tra chưa dùng để sửa thuật toán.

```powershell
.\.venv\Scripts\python.exe scripts/evaluate_feedback_ai.py --engine embedding --dataset document/AI_PHAN_HOI_DANH_GIA_V3.json --output tmp/feedback-ai-evaluation-v3.json
```

## Đánh giá bộ phân loại bổ sung ngày 01/12/2026

V4 tách thành [bộ phát triển](AI_PHAN_HOI_PHAT_TRIEN_V4.json) và [tập giữ lại để kiểm tra](AI_PHAN_HOI_DANH_GIA_V4.json). Mỗi bộ có **60 câu cảm xúc**, cân bằng 15 câu mỗi nhãn, và **20 câu chẩn đoán cờ rà soát**: 6 quảng cáo, 6 sự cố, 8 câu không có hai cờ này. Các văn bản không trùng nhau sau chuẩn hóa Unicode/viết hoa/khoảng trắng và không trùng V1–V3. Một tác nhân AI riêng soạn và gán nhãn mà không đọc mã phân loại hoặc dự đoán; **không có người gán nhãn, không có dữ liệu vận hành**. Đây là nhãn tổng hợp của một tác giả, không phải sự thật đã được con người kiểm chứng.

- SHA-256 bộ phát triển: `abb0e01253eb6af08696d771da75529705f97b082d287a56cbed3facf1b84b82`.
- SHA-256 tập giữ lại: `04f46aac11b8d91c87bd2b47732d50b7346b3b1311a7e60f26612190285bac16`.

Chính sách giữ nhãn embedding và chỉ bổ sung mẫu Chưa rõ với ngưỡng `0,50`/`0,25` được chọn **chỉ trên bộ phát triển**. [Kết quả phát triển](AI_PHAN_HOI_PHAT_TRIEN_V4_KET_QUA.json) có 39/60 nhãn khớp kỳ vọng; con số này phục vụ lựa chọn chính sách, không phải đánh giá độc lập. Sau khi cố định chính sách, tập giữ lại được đánh giá trong một đợt so sánh cách embedding cũ với cách kết hợp. Không điều chỉnh tiếp dựa trên kết quả tập giữ lại.

| Phép đo trên 60 câu cảm xúc của tập giữ lại V4 | Chỉ embedding | Embedding + bộ phân loại |
| --- | --- | --- |
| Nhãn khớp kỳ vọng, tính cả Chưa rõ | 27/60 (45,0%) | 34/60 (56,7%) |
| Số câu được để Chưa rõ | 46/60 | 29/60 |
| Macro F1, tính đều bốn nhãn | 0,4355 | 0,5828 |
| Được gán nhãn trong 45 câu có cảm xúc xác định | 13/45 (28,9%) | 26/45 (57,8%) |
| Đúng trong các câu có cảm xúc xác định đã được gán nhãn | 13/13 | 24/26 |

[Kết quả nền](AI_PHAN_HOI_DANH_GIA_V4_NEN.json) và [kết quả kết hợp](AI_PHAN_HOI_DANH_GIA_V4_KET_QUA.json) lưu đầy đủ ma trận nhầm lẫn, nhãn từng câu, nguồn, thông tin mô hình và chính sách. Manifest SHA-256 bao gồm cả `ai.py` điều phối và `sentiment.py` thực hiện inference; hash dữ liệu được lưu cùng kết quả. Không thay thế các kết quả V1–V3 nguyên bản.

Kết quả cho thấy số nhãn khớp kỳ vọng tăng và số câu chưa phân loại giảm trên **bộ tổng hợp này**. Đổi lại, trong các câu có cảm xúc xác định đã được gán nhãn, cách kết hợp có hai câu sai; cách cũ chỉ trả nhãn cho 13 câu. Vì vậy không dùng tỷ lệ 24/26 của riêng phần đã trả lời để quảng bá độ chính xác chung. Ngay cả cách kết hợp cũng chỉ khớp 34/60 nhãn kỳ vọng, còn 29 câu Chưa rõ và vẫn gán nhãn cho một số câu vốn được kỳ vọng là Chưa rõ. Bộ dữ liệu nhỏ, một tác giả AI, chưa có đánh giá nhiều người hoặc thử nghiệm tiếng Việt thực tế; chưa thể cam kết chất lượng vận hành.

**Cờ quảng cáo và sự cố chưa cải thiện.** Trên 20 câu chẩn đoán của tập giữ lại, cả hai cách chỉ phát hiện **1/6 quảng cáo** và **2/6 sự cố**, không có cảnh báo nhầm trong bộ này. Việc không có cảnh báo nhầm không bù được nhiều trường hợp bỏ sót. Những cờ này vẫn chủ yếu là quy tắc hẹp; phải đọc toàn bộ phản hồi thay vì chỉ đọc các mục có cờ. Phần cải thiện nhãn cảm xúc không được diễn giải thành mô hình phát hiện sự cố tốt hơn hoặc cải thiện chất lượng chọn trích dẫn báo cáo.

Có thể tái tạo phép so sánh sau khi đã chốt mã và chính sách; không dùng các lượt chạy lại tập giữ lại để tiếp tục chọn ngưỡng:

```powershell
.\.venv\Scripts\python.exe scripts/evaluate_feedback_ai.py --engine embedding --dataset document/AI_PHAN_HOI_DANH_GIA_V4.json --output tmp/feedback-ai-v4-embedding.json
.\.venv\Scripts\python.exe scripts/evaluate_feedback_ai.py --engine onnx --dataset document/AI_PHAN_HOI_DANH_GIA_V4.json --output tmp/feedback-ai-v4-ensemble.json
.\.venv\Scripts\python.exe -m unittest discover -s scripts -p test_feedback_ai_evaluation.py -v
```

`--engine` chỉ ghi đè cấu hình trong tiến trình đánh giá, không sửa `.env`. Mặc định dataset của công cụ là tập giữ lại V4. Công cụ chỉ nhận nội dung văn bản, không đưa sao hoặc lý do gán nhãn vào model. Điểm tương đồng embedding và điểm softmax được lưu riêng, không xem là xác suất nhãn đúng. Nếu mô hình riêng bị lỗi, kết quả ghi rõ nguồn dự phòng; cần kiểm tra `configured_engine`, `sentiment_model` và nguồn từng nhãn trước khi diễn giải phép đo.

## Kiểm chứng tích hợp

Kiểm thử backend bao phủ phân quyền, CSRF, giới hạn tần suất, vector/đầu vào lỗi, dự phòng, nguồn thay đổi và loại phản hồi bị ẩn trước inference. Phần bộ phân loại kiểm tra tài sản cố định, đầu vào/đầu ra, cache, công việc bận/timeout và việc giữ nhãn embedding khi dự phòng. Rà soát nhãn kiểm tra token theo tài khoản/nguồn, lịch sử nối tiếp, gửi lại không tạo trùng, không sửa sao/nội dung và phân tích lại trả nhãn mới nhất của đúng tài khoản. Luồng model thật bắt buộc đúng model/revision và trạng thái active; kiểm tra trích dẫn nguyên văn, số liệu khớp API, khôi phục phần sửa sau khi xác minh nguồn và phản hồi vừa bị ẩn không xuất hiện trong nguồn mới. Những kiểm tra này xác nhận hành vi mã nguồn, không thay thế đánh giá chất lượng trên dữ liệu mới. Quy trình database riêng xem [Trạng thái và kiểm thử](TRANG_THAI_VA_KIEM_THU.md).

Chạy lại kiểm thử trình duyệt với model đã chuẩn bị và database kiểm thử riêng theo hướng dẫn của dự án:

```powershell
$env:E2E_REMAINING_AI='true'
.\.venv\Scripts\python.exe scripts/test_e2e.py remaining-ai-ui.spec.js remaining-ai-flow.spec.js feedback-label-review.spec.js feedback.spec.js summary-document.spec.js
```

Nếu không đặt `E2E_REMAINING_AI=true`, riêng luồng cần mô hình thật được bỏ qua để các lượt kiểm tra giao diện không có model vẫn chạy được. Runner giữ giới hạn scoped `ai_analysis`; không thay thế các kiểm tra quyền và CSRF của ứng dụng.
