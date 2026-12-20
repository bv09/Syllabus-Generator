# Hệ Thống Sinh Đề Cương Học Phần & Ngân Hàng Đề Thi (Syllabus-Gen Studio)

Hệ thống tự động biên soạn **đề cương chi tiết học phần song ngữ (Việt – Anh)** theo chuẩn mẫu ĐHBK Hà Nội (HUST) từ giáo trình PDF của bộ môn, kiểm định chất lượng bằng thang nhận thức Bloom + Rubric 40/60 + LLM-as-Judge (kèm Checklist đối chiếu mẫu `C1`), xuất thẳng sang Word (`.docx`), sinh **ngân hàng câu hỏi Trắc nghiệm giữa kỳ & Tự luận cuối kỳ**, và đóng gói sang **Moodle 5.0 XML** thông qua giao diện Web Studio (FastAPI).

---

## 1. Tính Năng Chính

- **Inference-time Hybrid RAG (không fine-tune):** Kết hợp Okapi BM25 (tách từ Unicode NFC + Unigram/Bigram tiếng Việt, `k1=1.5, b=0.75`) và Dense Cosine Embedding (`bge-m3` qua Ollama hoặc OpenAI-compatible API) bằng Reciprocal Rank Fusion ($k=60$). Bộ truy hồi (`load_corpus()` / `build_retriever()`) lọc phân lập theo mã học phần (`course`) ngay từ bước đọc đĩa (chỉ nạp `corpus/<MÃ>/` + `corpus/_shared/`), giảm gần một nửa chi phí đọc PDF và embedding khi kho chứa nhiều môn, đồng thời loại bỏ đề cương cũ cùng mã môn để chống rò rỉ đáp án.
- **Pipeline sinh 4 giai đoạn & Tự sửa lỗi:** Sinh tuần tự **A (Mô tả & CLO) → B (Các chương) → C (Đánh giá & Blueprint) → D (Tài liệu tham khảo)** kèm tự động gán bậc Bloom theo Anderson & Krathwohl (2001), tự sửa ký tự backslash LaTeX khi parse JSON và retry tối đa 3 lần khi vi phạm ràng buộc.
- **Khóa cứng trường đào tạo & 0% bịa tài liệu tham khảo:** Các trường quản lý (`code`, `credits`, `workload`, `plos`, `assessments[].name/weight/timing/methods`) lấy trực tiếp từ `inputs/<MÃ>.json`. Tài liệu tham khảo chỉ chọn ID có thật trong `corpus/<MÃ>/ref/`; nếu trống trả về `[]` và ghi chú nhắc giảng viên bổ sung.
- **Kiểm định kép 40/60 & Đối chiếu mẫu (`C1`):**
  - **40% Cấu trúc (Code):** 9 tiêu chí xác định (`S1–S5`, `B1–B3`, `G1`) với **6 cổng chặn cứng**.
  - **60% Chất lượng nội dung (LLM-as-Judge):** Chấm trừ điểm thang `0–10` cho `L1–L3` (ép nêu bằng chứng và từng mức trừ điểm), hỗ trợ tách riêng provider/model chấm (`LLM_JUDGE_*`), kết hợp **Checklist độ phủ từng tiểu mục `C1`** khi đối chiếu đề cương mẫu ngoài `corpus/` tại `eval/samples/`.
- **Sinh ngân hàng đề thi & Xuất Word tự động:**
  - Xuất đề cương `.docx` từ `templates/syllabus_template.docx`.
  - Sinh **Quiz giữa kỳ** (giới hạn nửa đầu học phần, cân bằng đáp án A/B/C/D, phân hóa độ khó CLO) và **Kiểm tra viết cuối kỳ** (phủ đủ toàn kỳ kèm đáp án và barem chấm điểm thang 10), tự nhận diện phong cách câu hỏi theo mô tả môn (`--style auto`: `math`, `code`, `design`).
- **Web Studio (FastAPI) & Tích hợp Moodle 5.0 (Pure Moodle XML):**
  - Giao diện web 1 trang 4 khối cùng **17 REST API** (`/api/*`, Swagger `/docs`), hỗ trợ kéo-thả nạp PDF nhanh qua threadpool (lấy mẫu 20 trang kiểm tra scan), chỉnh sửa tài liệu dùng chung `corpus/_shared/` qua nút **`Tài liệu chung (_shared)`**.
  - Xuất 1 file `<MÃ>_moodle_questions.xml` sạch (2 danh mục: *Giữa kỳ - Trắc nghiệm* & *Cuối kỳ - Tự luận*), **không cần cài plugin PHP hay cấu hình API token phía máy chủ**, tự chuẩn hóa MathJax `\(...\)`/`\[...\]`, `<pre><code>` và chặn lỗi bộ lọc emoticon trên Moodle 5.0 (như `x(n)`, `O(n)`).

---

## 2. Kiến Trúc Hệ Thống

```
inputs/<MÃ>.json (+ PDF giáo trình)
        │
        ▼  pdf_ingest.py ──▶ corpus/<MÃ>/books/ (trích xuất văn bản & phát hiện scan)
  rag.py (Okapi BM25 + bge-m3 Cosine, RRF k=60, nạp đĩa phân lập theo mã học phần)
        │
        ▼  generate.py (4 giai đoạn + validator rubric.py + retry khi lỗi)
        ├─ A. Mô tả & CLO   ──▶ bloom.py gán bloom_level bằng code
        ├─ B. Các chương     ──▶ truy hồi k=12 theo chương + gắn sources
        ├─ C. Đánh giá       ──▶ khóa cứng name/weight/timing/methods + dựng blueprint
        └─ D. Tài liệu       ──▶ chỉ CHỌN ID từ corpus (kind=reference)
        │
        ├──▶ outputs/<MÃ>/<MÃ>.json
        │       ├──▶ render.py (+ templates/syllabus_template.docx) ──▶ <MÃ>.docx
        │       ├──▶ eval_with_sample.py (+ eval/samples/<MÃ>_mau.docx) ──▶ *.report.json (40/60 + C1)
        │       └──▶ gen_exam.py (+ RAG k=8) ──▶ <MÃ>_exam.json, <MÃ>_quiz.docx, <MÃ>_written.docx
        │                                          └──▶ moodle_export.py ──▶ <MÃ>_moodle_questions.xml
        ▲
        └── web_app.py / web_service.py (FastAPI Web Studio — 17 REST endpoints + modal _shared)
```

---

## 3. Cài Đặt & Cấu Hình `.env`

### Cài đặt môi trường
```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1  # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

### Cấu hình biến môi trường (`.env`)
```env
# 1. Model sinh nội dung (Google AI Studio / Groq / OpenRouter / OpenAI-compatible)
LLM_API_KEY=your_api_key_here
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_MODEL=gemini-3.5-flash-lite

# 2. Model chấm điểm LLM-Judge (nên KHÁC họ model sinh; bỏ trống URL/KEY nếu dùng chung provider)
LLM_JUDGE_API_KEY=your_judge_api_key_here
LLM_JUDGE_BASE_URL=https://api.groq.com/openai/v1 # Groq hoặc OpenRouter (OpenAI-compatible)
LLM_JUDGE_MODEL=openai/gpt-oss-120b

# 3. Embedding cho Hybrid RAG (tùy chọn; bỏ trống nếu chỉ dùng BM25)
LLM_EMBED_MODEL=bge-m3
LLM_EMBED_BASE_URL=http://localhost:11434/v1
# Lưu ý: bật Ollama và chạy "ollama pull bge-m3" trước khi dùng Dense RAG
LLM_TIMEOUT=120
```

---

## 4. Chạy Web Studio & Tích Hợp Moodle LMS

### Khởi động Web Studio (FastAPI)
```powershell
python src/web_app.py
```
- Giao diện Web Studio: `http://127.0.0.1:8000/` (chọn/tạo học phần, chỉnh `inputs/<MÃ>.json`, kéo-thả PDF, chỉnh `Tài liệu chung (_shared)`, sinh 3 file `.docx`, xem Rubric 40/60 + `C1`, xuất Moodle XML).
- Tài liệu Swagger REST API: `http://127.0.0.1:8000/docs` (gồm cả `GET/POST /api/corpus/shared`).

### Đưa Đề cương & Bộ đề lên Moodle 5.0 (Pure Moodle XML)
```powershell
# 1. (Tùy chọn) Khởi động Moodle local bằng Docker Compose (localhost:8080)
docker compose -f docker/moodle/docker-compose.yml up -d

# 2. Xuất file Moodle XML bằng CLI (thay <MÃ> bằng mã học phần của bạn, hoặc bấm nút trên Web Studio)
python src/moodle_export.py outputs/<MÃ>/<MÃ>_exam.json
```
Sau đó mở khóa học trên Moodle:
1. **Kéo thả** file `<MÃ>.docx` vào khóa học để đăng đề cương.
2. Vào **Ngân hàng câu hỏi (Question bank) → Nhập (Import) → chọn `Moodle XML format`**, rồi kéo thả file `<MÃ>_moodle_questions.xml`.

---

## 5. Hướng Dẫn Sử Dụng (CLI) & Kiểm Thử

### Bước 1: Chuẩn bị cấu hình và tài liệu cho học phần mới
Repository mặc định chỉ đi kèm file cấu hình mẫu [`inputs/template_input.json`](inputs/template_input.json) và tài liệu dùng chung tại `corpus/_shared/` (không kèm sẵn file cấu hình JSON, giáo trình PDF hay đề cương mẫu của môn học cụ thể).

Copy file mẫu sang `inputs/<MÃ>.json` (thay `<MÃ>` bằng mã học phần của bạn, ví dụ `IT3011`) rồi điền thông tin học phần, danh mục `plos`, số chương `num_chapters` và cơ cấu `assessments`:
```powershell
Copy-Item inputs/template_input.json inputs/<MÃ>.json
# Linux/macOS: cp inputs/template_input.json inputs/<MÃ>.json
```

Đặt giáo trình PDF vào `corpus/<MÃ>/books/` (hoặc truyền `--pdfs` khi chạy) và danh mục tài liệu tham khảo (tùy chọn, mỗi dòng 1 tài liệu) vào `corpus/<MÃ>/ref/`. Tài liệu dùng chung đặt tại `corpus/_shared/plo/` và `corpus/_shared/reg/`. Nếu muốn chấm đối chiếu với đề cương mẫu, đặt thêm file `.docx` mẫu vào `eval/samples/<MÃ>_mau.docx`.

### Bước 2: Sinh đề cương + xuất Word + chấm điểm
```powershell
# Sinh đề cương, tự xuất .docx và chấm Rubric + LLM-judge dùng ngữ cảnh corpus
python src/main.py inputs/<MÃ>.json --corpus corpus --evaluate --judge

# Kèm nạp PDF giáo trình từ thư mục ngoài vào corpus/<MÃ>/books/
python src/main.py inputs/<MÃ>.json --pdfs path/to/pdfs/ --corpus corpus --evaluate

# (Tùy chọn) Đối chiếu thêm với đề cương mẫu đặt tại eval/samples/<MÃ>_mau.docx
python src/main.py inputs/<MÃ>.json --corpus corpus --evaluate --judge --sample eval/samples/<MÃ>_mau.docx
```
Kết quả lưu tại `outputs/<MÃ>/` gồm `<MÃ>.json`, `<MÃ>.docx` và báo cáo `.report.json`.

### Bước 3: Chấm điểm lại đề cương có sẵn (không sinh lại)
```powershell
# Chấm Rubric 40/60 dùng ngữ cảnh corpus (không cần file mẫu)
python src/evaluate.py outputs/<MÃ>/<MÃ>.json --plos "PLO 01,PLO 02,PLO 03" --chapters 4 --corpus corpus --judge

# (Tùy chọn) Chấm Rubric 40/60 + Checklist C1 đối chiếu đề cương mẫu ngoài corpus
python src/eval_with_sample.py outputs/<MÃ>/<MÃ>.json --sample eval/samples/<MÃ>_mau.docx --plos "PLO 01,PLO 02,PLO 03" --chapters 4 --corpus corpus
```

### Bước 4: Sinh bộ câu hỏi Trắc nghiệm (Quiz) & Tự luận cuối kỳ (`.docx`)
```powershell
# Mặc định: 50 câu Quiz giữa kỳ (nửa đầu chương), 10 câu Tự luận cuối kỳ (phủ cả kỳ, dồn chương trọng tâm)
python src/gen_exam.py outputs/<MÃ>/<MÃ>.json --corpus corpus --quiz 50 --written 10

# Tùy chỉnh kích thước batch, phong cách câu hỏi hoặc chỉ dùng BM25 (không gọi embedding)
python src/gen_exam.py outputs/<MÃ>/<MÃ>.json --corpus corpus --batch-size 10 --style code --no-dense
```
Các cờ chính của `src/gen_exam.py`:
- `--quiz` *(mặc định `50`)*, `--written` *(mặc định `10`)*, `--batch-size` *(mặc định `15`)*
- `--style {auto,math,code,design}` *(mặc định `auto` tự nhận diện từ mô tả môn; fallback `general` khi không thuộc ba nhóm trên)*
- `--quiz-applied-ratio` *(mặc định `0.5`)*, `--written-applied-ratio` *(mặc định `0.8`)*
- `--no-dense`: chỉ dùng BM25, không gọi model embedding

Kết quả lưu tại `outputs/<MÃ>/`: `<MÃ>_exam.json`, `<MÃ>_quiz.docx`, `<MÃ>_written.docx`.

### Bước 5: Xuất lại Word thủ công & Chạy kiểm thử tự động
```powershell
# Render lại .docx từ JSON đề cương
python src/render.py outputs/<MÃ>/<MÃ>.json templates/syllabus_template.docx outputs/<MÃ>/<MÃ>.docx

# Chạy toàn bộ unit tests & API tests
python -m pytest -v
```

---

## 6. Cấu Trúc Thư Mục

```
syllabus-gen/
├── corpus/                         # Kho tài liệu RAG
│   ├── _shared/                    # Tài liệu dùng chung mặc định trên Git (plo/, reg/)
│   └── <MÃ_MÔN>/                   # Tài liệu riêng do người dùng nạp (bị bỏ qua trên Git)
│       ├── books/                  # PDF giáo trình / slide bài giảng
│       └── ref/                    # Danh mục tài liệu tham khảo (mỗi dòng 1 cuốn)
├── docker/
│   └── moodle/
│       └── docker-compose.yml      # Moodle 5.0 + MariaDB local để kiểm thử import XML
├── docs/
│   ├── BLOOM.md                    # Bảng động từ Bloom & hướng dẫn viết CLO
│   └── EVALUATION.md               # Chi tiết Rubric xác định & LLM-as-Judge
├── eval/
│   └── samples/                    # Trống mặc định trên Git; tự đặt .docx mẫu nếu muốn đối chiếu
├── inputs/                         # Mặc định chỉ gồm template_input.json (<MÃ>.json riêng bị bỏ qua trên Git)
├── outputs/<MÃ_MÔN>/               # Tự sinh khi chạy (JSON/DOCX, báo cáo chấm, đề thi & XML; bỏ qua trên Git)
├── templates/
│   └── syllabus_template.docx      # Template Word chuẩn HUST để docxtpl điền đề cương (bảng ma trận đánh giá tự co giãn theo số CLO)
├── src/
│   ├── web/                        # Frontend tĩnh 1 trang cho Web Studio (index.html, app.js, styles.css)
│   ├── web_app.py                  # FastAPI REST API (17 endpoints + Swagger /docs)
│   ├── web_service.py              # Lớp nghiệp vụ nền, quản lý job & phân tích PDF qua threadpool
│   ├── moodle_export.py            # Xuất Pure Moodle XML chuẩn MathJax, code & chống lỗi emoticon
│   ├── main.py                     # CLI điều phối nạp PDF -> sinh đề cương -> xuất Word -> chấm điểm
│   ├── generate.py                 # Pipeline sinh đề cương 4 giai đoạn kèm validator & retry
│   ├── gen_exam.py                 # Sinh bộ câu hỏi Trắc nghiệm & Tự luận theo ma trận + RAG -> .docx
│   ├── prompts.py                  # Prompt cho 4 giai đoạn sinh đề cương & Judge
│   ├── rag.py                      # Hybrid Retriever (Okapi BM25 + Dense Cosine RRF k=60) & nạp đĩa phân lập theo môn
│   ├── pdf_ingest.py               # Nạp PDF vào corpus, trích xuất văn bản & cảnh báo bản scan
│   ├── bloom.py                    # Quy tắc kiểm tra CLO theo thang Bloom sửa đổi (A&K, 2001) & trần phương pháp đánh giá
│   ├── rubric.py                   # 9 tiêu chí xác định & tổng hợp điểm 40/60
│   ├── judge.py                    # LLM-as-Judge chấm trừ điểm thang 0-10 cho L1-L3
│   ├── evaluate.py                 # CLI chấm đề cương bằng Rubric + LLM-judge (ngữ cảnh corpus)
│   ├── eval_with_sample.py         # CLI chấm đối chiếu mẫu + Checklist độ phủ C1
│   ├── ingest_docx.py              # Parse đề cương mẫu .docx -> Syllabus object
│   ├── render.py                   # Render Syllabus JSON -> Word (.docx)
│   ├── llm.py                      # Wrapper OpenAI-compatible (tách client sinh / judge / embedding)
│   └── schema.py                   # Schema Pydantic song ngữ
├── tests/                          # Bộ kiểm thử tự động pytest
├── requirements.txt                # Danh sách thư viện Python cần cài đặt
└── README.md
```

---

## 7. Tóm Tắt Rubric Đánh Giá (40% Cấu Trúc / 60% Chất Lượng)

Tổng điểm $= 0.40 \times \text{Điểm Cấu Trúc} + 0.60 \times \text{Điểm Chất Lượng}$ (chỉ **ĐẠT** khi vượt qua đủ **6/6 cổng chặn**). Xem chi tiết tại [`docs/EVALUATION.md`](docs/EVALUATION.md):

- **Phần Cấu trúc — 40% (9 tiêu chí xác định tính 100% bằng code):**
  - **Cấu trúc:** `S1` *(cổng chặn)* tổng tỉ trọng = 100%; `S2` *(cổng chặn)* ma trận phủ đủ CLO; `S3` *(cổng chặn)* đánh số & ánh xạ chương–CLO hợp lệ; `S4` *(cổng chặn)* liên kết PLO hợp lệ; `S5` đủ song ngữ Việt – Anh.
  - **Bloom:** `B1` *(cổng chặn)* động từ Bloom đo được & nhất quán Việt – Anh; `B2` tiến triển nhận thức giữa các CLO; `B3` trần phương pháp đánh giá đủ cao cho mức CLO (`METHOD_RULES`).
  - **Nguồn gốc:** `G1` *(cổng chặn)* 100% tài liệu tham khảo truy vết được từ `corpus/`.
- **Phần Chất lượng — 60% (LLM-as-Judge trừ điểm `0–10` + Checklist `C1`):**
  - `L1`: Nội dung chương đúng, đủ, bám ngữ cảnh/mô tả.
  - `L2`: CLO cụ thể, đo được, phù hợp học phần.
  - `L3`: Mạch sư phạm, liên kết và phân bổ khối lượng hợp lý.
  - `C1` *(khi đối chiếu đề cương mẫu)*: Checklist kiểm đếm độ phủ từng tiểu mục mẫu (`covered` / `partial` / `missing` / `off-topic`).

---

## 8. Giới Hạn Hiện Tại

- Hệ thống mới đánh giá thử nghiệm trên một số học phần ngành CNTT, chưa kiểm thực rộng rãi trên nhiều học phần ngoài khối IT.
- Bộ sinh đề thi hiện hỗ trợ **Trắc nghiệm (Quiz)** và **Kiểm tra viết (Written)**; chưa sinh bài thực hành **Lab** hoặc đề tài **Project**.
- Giáo trình PDF bản scan ảnh thuần (không có lớp text) hiện mới dừng ở cảnh báo `SCAN`, chưa tích hợp OCR tự động.
- Với giáo trình PDF dạng một tệp gộp dày không tách chương, độ ổn định phân bổ chương phụ thuộc đáng kể vào từ khóa gợi ý `hint` hơn so với bộ slide tách theo từng tuần/chương.
- Phụ thuộc giới hạn lưu lượng (*rate limit*) của API mô hình bên thứ ba; khi dùng mô hình nhẹ để tối ưu chi phí và tốc độ, đầu ra JSON tiếng Việt dài thỉnh thoảng xuất hiện lỗi trượt token hoặc ký tự mã hóa bất thường (quan sát rải rác 2/6 lượt chạy thực nghiệm), nên luôn cần giảng viên rà soát cuối cùng (*Human-in-the-loop*) trước khi ban hành đề cương hoặc tổ chức thi chính thức.
