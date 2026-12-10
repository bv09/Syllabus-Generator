# Đánh Giá Đề Cương Học Phần

Tài liệu này mô tả chi tiết hệ thống đánh giá chất lượng đề cương của dự án `syllabus-gen`: **Truy xuất nguồn gốc tài liệu (Citation Traceability)**, **Rubric xác định (Deterministic Rubric)**, và **LLM-as-Judge đối chiếu đề cương mẫu / corpus**.

---

## 1. Truy Xuất Nguồn Gốc Tài Liệu (Citation Traceability - G1)

### Vấn đề
LLM thường có xu hướng "bịa" (hallucinate) tên sách, tác giả, nhà xuất bản hoặc năm phát hành nếu không được kiểm soát chặt chẽ.

### Cơ chế kiểm soát
- Hệ thống chỉ cho phép mục **Tài liệu tham khảo** (`required_readings`, `recommended_readings`) được chọn từ các chunk có `kind = reference` trong `corpus/<MÃ>/ref/` (hoặc `_shared/`).
- Nếu một tài liệu không đối chiếu được về tập `reference` trong corpus, tiêu chí **G1** kích hoạt lỗi cổng chặn `ref_not_in_corpus` và đề cương không đạt tự động.

---

## 2. Rubric Xác Định (Deterministic Rubric)

Gồm 9 tiêu chí tính toán 100% bằng code trong [`src/rubric.py`](../src/rubric.py):
- **S1 (Cổng chặn, 10đ):** Tổng tỉ trọng đánh giá = 100%, các tỉ trọng > 0, không trùng tên thành phần.
- **S2 (Cổng chặn, 10đ):** Ma trận đánh giá (`blueprint`) phủ đầy đủ mọi CLO, không có ô trống phương pháp.
- **S3 (Cổng chặn, 10đ):** Số chương liên tục từ `1..N`, mỗi chương có mục con và gắn ít nhất một CLO; cảnh báo nếu `> 50%` chương gắn toàn bộ CLO.
- **S4 (Cổng chặn, 5đ):** Mọi liên kết PLO nằm trong danh mục PLO được duyệt của CTĐT.
- **S5 (5đ):** Đầy đủ thông tin song ngữ Việt – Anh, không để trống hoặc chép nguyên văn tiếng Việt sang tiếng Anh.
- **B1 (Cổng chặn, 10đ):** Mọi CLO bắt đầu bằng động từ hành động đo lường được theo Bloom A&K 2001, hai ngôn ngữ đồng mức nhận thức.
- **B2 (5đ):** Tiến triển nhận thức giữa các CLO (có ít nhất một CLO đạt mức Vận dụng trở lên, không phẳng lì cùng một mức).
- **B3 (10đ):** Phương pháp đánh giá có trần nhận thức đủ bao quát mức Bloom của CLO (ví dụ: CLO Sáng tạo không thể chỉ đo bằng trắc nghiệm).
- **G1 (Cổng chặn, 10đ):** 100% tài liệu tham khảo có nguồn gốc từ corpus.

---

## 3. Đánh Giá Bằng LLM (LLM-as-Judge: L1 – L3)

Dành cho các khía cạnh sư phạm không thể kiểm tra bằng regex/code (`25` điểm, trong [`src/judge.py`](../src/judge.py)):
- **L1 (10đ — Nội dung chương):** Tính đầy đủ, đúng đắn, bám sát ngữ cảnh tài liệu và mô tả học phần.
- **L2 (10đ — Chất lượng CLO):** Tính cụ thể, khả năng đo lường, mức độ phù hợp với số tín chỉ.
- **L3 (5đ — Mạch sư phạm):** Thứ tự bố trí các chương, tính khả thi trong quỹ thời gian (LT/BT/TN).

### Chế độ đối chiếu đề cương mẫu (`src/eval_with_sample.py`)
- Đề cương mẫu `.docx` của trường được đặt **ngoài `corpus/`** (tại `eval/samples/<MÃ>_mau.docx`) để tuyệt đối không rò rỉ vào ngữ cảnh lúc sinh đề cương.
- Khi đánh giá (`--sample eval/samples/<MÃ>_mau.docx`), `eval_with_sample.py` parse file mẫu làm ngữ cảnh tham chiếu cho LLM-Judge đối chiếu trực tiếp phần mô tả, CLO và cấu trúc chương.
- Nếu không dùng `--sample`, `src/evaluate.py` truy hồi ngữ cảnh từ `corpus/` với `exclude_course` để tránh rò rỉ.

### Các hạn chế đã biết của LLM-as-Judge
1. **Thiên vị tự ưu tiên (Self-enhancement bias):** Nếu dùng cùng một họ mô hình để vừa sinh vừa chấm, điểm số thường bị thổi phồng. Khắc phục: đặt `LLM_JUDGE_MODEL` (và `LLM_JUDGE_BASE_URL` nếu cần) khác họ với `LLM_MODEL`.
2. **Thiên vị độ dài và văn phong:** Mô hình có xu hướng cho điểm cao đối với các phản hồi dài, hoa mỹ. Khắc phục: Rubric yêu cầu LLM trích xuất `evidence` cụ thể trước khi chấm điểm 1–4 theo neo chuẩn (`anchors`).
3. **Biến thiên ngẫu nhiên (Variance):** Cần đặt `temperature = 0.0`. Kết quả vẫn nên được đối chiếu với đánh giá của giảng viên con người trước khi chốt dùng làm thước đo chính thức.
