# Hệ Thống Sinh Đề Cương Học Phần & Ngân Hàng Đề Thi (LLM + Hybrid RAG + Bloom + Rubric)

Hệ thống tự động biên soạn **đề cương chi tiết học phần song ngữ (Việt – Anh)** theo chuẩn kiểm định (HUST / AUN-QA / ABET) từ giáo trình PDF của bộ môn, kiểm soát chất lượng bằng thang nhận thức Bloom + Rubric xác định + LLM-as-Judge, xuất thẳng sang Word (`.docx`), và sinh **ngân hàng câu hỏi Trắc nghiệm giữa kỳ & Kiểm tra viết cuối kỳ** bằng tiếng Việt.

---

## 1. Tính Năng Chính

- **Inference-time Hybrid RAG (không fine-tune):** Kết hợp BM25 (tách âm tiết + bigram tiếng Việt) và Dense Cosine Embedding (qua Ollama hoặc OpenAI-compatible API) bằng Reciprocal Rank Fusion ($k=60$). Tự động phân lập tài liệu theo mã học phần (`course`) và loại bỏ đề cương mẫu cùng mã môn để chống rò rỉ đáp án.
- **Kiểm soát Bloom & Rubric xác định:** Tự động suy ra `bloom_level` từ động từ CLO theo Anderson & Krathwohl (2001), kiểm tra 9 tiêu chí xác định (`S1–S5`, `B1–B3`, `G1`), và retry kèm phản hồi lỗi cụ thể nếu vi phạm.
- **Khóa cứng trường quản lý & ma trận đánh giá:** Các trường đào tạo (`code`, `credits`, `workload`, `plos`, `assessments[].name/weight/timing/methods`) được lấy trực tiếp từ `inputs/<MÃ>.json`, không để LLM tự suy diễn.
- **Không bịa tài liệu tham khảo:** Chỉ cho phép chọn `required_readings` / `recommended_readings` theo ID có thật trong `corpus/<MÃ>/ref/` (hoặc `_shared/`); nếu trống thì để `[]` và ghi cảnh báo vào `notes`.
- **LLM-as-Judge đối chiếu đề cương mẫu:** Hỗ trợ tách provider/model riêng cho Judge (`LLM_JUDGE_BASE_URL`, `LLM_JUDGE_MODEL`) và đối chiếu trực tiếp với đề cương mẫu `.docx` đặt ngoài `corpus/` tại `eval/samples/`.
- **Xuất Word tự động & Sinh đề thi theo ma trận:**
  - Xuất đề cương sang `.docx` từ `templates/syllabus_template.docx`.
  - Sinh **Quiz giữa kỳ** (giới hạn nửa đầu học phần, đảo đều đáp án A/B/C/D) và **Kiểm tra viết cuối kỳ** (phủ toàn bộ kỳ, dồn trọng số vào các chương trọng tâm), tự chọn phong cách câu vận dụng theo đặc thù môn (`math`, `code`, `design`) và xuất ra `.docx` tiếng Việt.

---

## 2. Kiến Trúc Hệ Thống

```
inputs/<MÃ>.json (+ tùy chọn --pdfs)
        │
        ▼  pdf_ingest.py ──▶ corpus/<MÃ>/books/ (gợi ý chương từ bookmark/tên file)
  rag.py (BM25 + Dense Cosine, RRF k=60, lọc theo mã học phần)
        │
        ▼  generate.py (4 giai đoạn + validator rubric.py + retry khi lỗi)
        ├─ A. Mô tả & CLO   ──▶ bloom.py gán bloom_level bằng code
        ├─ B. Các chương     ──▶ truy hồi theo chương + gắn sources
        ├─ C. Đánh giá       ──▶ khóa cứng name/weight/timing/methods + dựng blueprint
        └─ D. Tài liệu       ──▶ chỉ CHỌN ID từ corpus (kind=reference)
        │
        ├──▶ outputs/<MÃ>/<MÃ>.json
        │       ├──▶ render.py (+ templates/syllabus_template.docx) ──▶ <MÃ>.docx
        │       ├──▶ eval_with_sample.py (+ eval/samples/<MÃ>_mau.docx) ──▶ *.report.json
        │       └──▶ gen_exam.py (+ RAG) ──▶ <MÃ>_exam.json, <MÃ>_quiz.docx, <MÃ>_written.docx
```

---

## 3. Cài Đặt & Cấu Hình `.env`

### Cài đặt môi trường
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1   # Linux/macOS: source .venv/bin/activate
pip install pypdf python-docx docxtpl openai python-dotenv pydantic pytest
```

### Cấu hình biến môi trường (`.env`)
```env
# 1. Model sinh nội dung (Google AI Studio / Groq / OpenRouter / OpenAI-compatible)
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_API_KEY=your_generation_api_key
LLM_MODEL=gemini-2.5-flash
LLM_JSON_MODE=1          # tùy chọn: bật response_format=json_object nếu provider hỗ trợ
LLM_TIMEOUT=120

# 2. Model chấm điểm LLM-Judge (nên KHÁC họ model sinh; bỏ trống URL/KEY nếu dùng chung provider)
LLM_JUDGE_BASE_URL=https://api.groq.com/openai/v1
LLM_JUDGE_API_KEY=your_judge_api_key
LLM_JUDGE_MODEL=openai/gpt-oss-120b

# 3. Embedding cho Hybrid RAG (tùy chọn; bỏ trống nếu chỉ dùng BM25)
LLM_EMBED_BASE_URL=http://localhost:11434/v1
LLM_EMBED_MODEL=bge-m3
# LLM_EMBED_API_KEY=ollama
```

Kiểm tra nhanh kết nối API và danh sách model khả dụng:
```powershell
python check_models.py
```

---

## 4. Hướng Dẫn Sử Dụng

### Bước 1: Chuẩn bị cấu hình môn học
Copy file mẫu [`inputs/template_input.json`](inputs/template_input.json) thành `inputs/<MÃ>.json` và điền thông tin học phần, danh mục `plos`, số chương `num_chapters`, và cơ cấu `assessments` (có thể khóa sẵn `"methods"` như `Trắc nghiệm / Quiz` và `Kiểm tra viết / Written test`).

Đặt giáo trình PDF vào `corpus/<MÃ>/books/` (hoặc truyền `--pdfs` khi chạy) và danh mục tài liệu tham khảo (mỗi dòng 1 tài liệu) vào `corpus/<MÃ>/ref/`.

### Bước 2: Sinh đề cương + xuất Word + chấm điểm
```powershell
# Sinh đề cương, tự xuất .docx, chấm Rubric + LLM-judge đối chiếu file mẫu
python src/main.py inputs/IT4172.json --corpus corpus --evaluate --judge --sample eval/samples/IT4172_mau.docx

# Hoặc kèm nạp PDF từ thư mục ngoài vào corpus/<MÃ>/books/
python src/main.py inputs/IT3170.json --pdfs path/to/pdfs/ --corpus corpus --evaluate
```
Kết quả được lưu tại `outputs/<MÃ>/` gồm `<MÃ>.json`, `<MÃ>.docx` và `<MÃ>.report.json`.

### Bước 3: Chấm điểm lại đề cương có sẵn (không sinh lại)
```powershell
# Chấm Rubric + LLM-judge đối chiếu đề cương mẫu ngoài corpus
python src/eval_with_sample.py outputs/IT4172/IT4172.json --sample eval/samples/IT4172_mau.docx --plos "PLO 01,PLO 02,PLO 03" --chapters 4 --corpus corpus

# Chấm không dùng file mẫu (chỉ Rubric hoặc kèm --judge dùng corpus)
python src/evaluate.py outputs/IT4172/IT4172.json --plos "PLO 01,PLO 02,PLO 03" --chapters 4 --corpus corpus --judge
```

### Bước 4: Sinh bộ câu hỏi Trắc nghiệm (Quiz) & Tự luận cuối kỳ (tiếng Việt, `.docx`)
```powershell
# Mặc định: 50 câu Quiz giữa kỳ (nửa đầu chương), 10 câu Tự luận cuối kỳ (phủ cả kỳ, dồn chương trọng tâm)
python src/gen_exam.py outputs/IT4172/IT4172.json --corpus corpus --quiz 50 --written 10

# Tùy chỉnh kích thước batch (khuyên dùng 8-10 nếu chạy free tier Groq), phong cách hoặc tắt dense
python src/gen_exam.py outputs/IT3170/IT3170.json --corpus corpus --batch-size 10 --style code --focus "ưu tiên đọc hiểu code C++ và đánh giá độ phức tạp"
```
Các cờ chính của `src/gen_exam.py`:
- `--quiz` *(mặc định `50`)*, `--written` *(mặc định `10`)*, `--batch-size` *(mặc định `15`)*
- `--style {auto,math,code,design}` *(mặc định `auto` tự nhận diện theo môn)*
- `--focus "..."`: hướng dẫn trọng tâm bổ sung từ giảng viên
- `--quiz-applied-ratio` *(mặc định `0.5`)*, `--written-applied-ratio` *(mặc định `0.8`)*: tỉ lệ khuyến nghị câu vận dụng
- `--no-dense`: chỉ dùng BM25, không gọi model embedding

Kết quả lưu tại `outputs/<MÃ>/`: `<MÃ>_exam.json`, `<MÃ>_quiz.docx`, `<MÃ>_written.docx`.

### Bước 5: Xuất lại Word thủ công & Chạy kiểm thử
```powershell
# Render lại .docx từ JSON đề cương
python src/render.py outputs/IT4172/IT4172.json templates/syllabus_template.docx outputs/IT4172/IT4172.docx

# Chạy toàn bộ unit tests
python -m pytest -v
```

---

## 5. Cấu Trúc Thư Mục

```
syllabus-gen/
├── corpus/                         # Kho tài liệu RAG
│   ├── _shared/                    # Tài liệu dùng chung (plo/, reg/)
│   └── <MÃ_MÔN>/                   # Tài liệu riêng từng môn (IT4172/, IT3170/...)
│       ├── books/                  # PDF giáo trình / slide bài giảng
│       ├── ref/                    # Danh mục tài liệu tham khảo (mỗi dòng 1 cuốn)
│       └── toc/                    # Mục lục giáo trình (tùy chọn)
├── docs/
│   ├── BLOOM.md                    # Bảng động từ Bloom & hướng dẫn viết CLO
│   └── EVALUATION.md               # Chi tiết Rubric xác định & LLM-as-Judge
├── eval/
│   └── samples/                    # Đề cương mẫu .docx để Judge đối chiếu (nằm ngoài corpus)
├── inputs/                         # Cấu hình đầu vào theo môn (IT4172.json, IT3170.json, template_input.json)
├── outputs/<MÃ_MÔN>/               # Đề cương JSON/DOCX, báo cáo chấm điểm, bộ đề thi Quiz/Tự luận
├── templates/
│   └── syllabus_template.docx      # Template Word để docxtpl điền đề cương
├── src/
│   ├── main.py                     # CLI điều phối nạp PDF -> sinh đề cương -> xuất Word -> chấm điểm
│   ├── generate.py                 # Pipeline sinh đề cương 4 giai đoạn kèm validator & retry
│   ├── gen_exam.py                 # Sinh bộ câu hỏi Trắc nghiệm & Tự luận theo ma trận + RAG -> .docx
│   ├── prompts.py                  # Prompt 4 giai đoạn sinh đề cương
│   ├── rag.py                      # Hybrid Retriever (BM25 + Dense Cosine RRF) & phân lập theo môn
│   ├── pdf_ingest.py               # Nạp PDF vào corpus, phát hiện scan & bookmark chương
│   ├── bloom.py                    # Từ điển động từ Bloom A&K 2001 & trần phương pháp đánh giá
│   ├── rubric.py                   # 9 tiêu chí xác định (S1-S5, B1-B3, G1) & tổng hợp điểm
│   ├── judge.py                    # LLM-as-Judge chấm L1-L3 theo anchors
│   ├── evaluate.py                 # CLI chấm đề cương bằng Rubric + LLM-judge (ngữ cảnh corpus)
│   ├── eval_with_sample.py         # CLI chấm đề cương bằng Rubric + LLM-judge đối chiếu đề cương mẫu
│   ├── ingest_docx.py              # Parse đề cương mẫu .docx -> Syllabus object
│   ├── render.py                   # Render Syllabus JSON -> Word (.docx)
│   ├── llm.py                      # Wrapper OpenAI-compatible (tách client sinh / judge / embedding)
│   └── schema.py                   # Schema Pydantic song ngữ
├── tests/                          # Bộ kiểm thử tự động pytest
├── check_models.py                 # Script kiểm tra kết nối API & model trong .env
├── AGENTS.md                       # Nguyên tắc bất biến & lệnh vận hành cho AI agents
└── README.md
```

---

## 6. Tóm Tắt Rubric Đánh Giá

- **9 tiêu chí xác định (75 điểm, tính 100% bằng code — xem [`docs/EVALUATION.md`](docs/EVALUATION.md)):**
  - **Cấu trúc:** `S1` (cổng chặn) tổng tỉ trọng = 100%; `S2` (cổng chặn) ma trận phủ đủ CLO; `S3` (cổng chặn) đánh số & ánh xạ chương–CLO hợp lệ; `S4` (cổng chặn) liên kết PLO hợp lệ; `S5` đủ song ngữ Việt – Anh.
  - **Bloom:** `B1` (cổng chặn) động từ Bloom đo được & nhất quán Việt – Anh; `B2` tiến triển nhận thức giữa các CLO; `B3` trần phương pháp đánh giá đủ cao cho mức CLO.
  - **Nguồn gốc:** `G1` (cổng chặn) 100% tài liệu tham khảo truy xuất được từ `corpus/`.
- **3 tiêu chí định tính LLM-as-Judge (25 điểm):** `L1` nội dung chương; `L2` chất lượng CLO; `L3` mạch sư phạm & khối lượng.
