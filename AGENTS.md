# Hướng Dẫn Kỹ Thuật Dành Cho AI Agents & Developers

Tài liệu này tổng hợp các nguyên tắc bất biến và danh mục các lệnh vận hành **tồn tại thực tế** trong mã nguồn của dự án `syllabus-gen`.

---

## 1. Nguyên Tắc Bất Biến

1. **Inference-time RAG, không fine-tune:**
   - Sử dụng mô hình LLM sẵn có kết hợp truy hồi ngữ cảnh tại thời điểm suy luận.
   - Tuyệt đối không thay thế BM25 + Cosine bằng FAISS hoặc các vector database ngoài scope.
2. **Không bịa tài liệu (No Reference Hallucination):**
   - Mọi tài liệu tham khảo trong đề cương (`required_readings`, `recommended_readings`) bắt buộc phải đối chiếu được về chunk `kind=reference` trong corpus cùng mã môn học (hoặc `_shared/`).
   - Nếu corpus không có tài liệu tham khảo phù hợp: trả về danh sách rỗng `[]` và ghi cảnh báo vào `syllabus.notes`. Tuyệt đối không in "TODO" ra file kết quả.
3. **Phân lập tài liệu giữa các môn:**
   - Bộ truy hồi luôn lọc theo mã môn học (`course`) hoặc loại trừ chính đề cương đang xét (`exclude_course`) khi đánh giá.
4. **Không để LLM tự sinh các trường quản lý đào tạo:**
   - Mã học phần, số tín chỉ, số tiết (LT/BT/TN), học kỳ, học phần tiên quyết, giảng viên phụ trách, danh mục PLO, tỉ trọng đánh giá và thời điểm đánh giá **bắt buộc lấy từ file cấu hình inputs/<MÃ>.json**.
   - Nếu thiếu thông tin: ghi vào `syllabus.notes` để người dùng bổ sung, không nhờ LLM suy diễn.
5. **Động từ Bloom:**
   - "Hiểu" (Understand) là động từ nhận thức mức 2 hoàn toàn hợp lệ.
   - Không đưa quy tắc cứng "năm học <-> mức nhận thức" vào code.
6. **Bảo mật:**
   - Không hardcode hoặc commit API key vào repository; sử dụng `.env`.
7. **Ràng buộc sửa đổi mã nguồn:**
   - Không tự ý sửa các file cốt lõi đã chạy ổn định (`src/schema.py`, `src/bloom.py`, `src/rubric.py`, `src/judge.py`, `src/evaluate.py`, `src/render.py`, `src/ingest_docx.py`).
   - `src/main.py` và `src/generate.py` chỉ móc nối tối đa ≤ 20 dòng.

---

## 2. Các Lệnh Tồn Tại Thực Tế

### Sinh đề cương từ file cấu hình
```bash
# Sinh đề cương cơ bản
python src/main.py inputs/it3011.json --corpus corpus

# Sinh đề cương kèm nạp PDF giáo trình vào corpus/<MÃ>/books/
python src/main.py inputs/it3011.json --pdfs data/pdfs/ --corpus corpus

# Sinh đề cương + chấm rubric xác định ngay sau khi sinh
python src/main.py inputs/it3011.json --corpus corpus --evaluate

# Sinh đề cương + chấm rubric xác định + chạy LLM-judge (tốn quota API)
python src/main.py inputs/it3011.json --corpus corpus --evaluate --judge
```

### Đánh giá đề cương bằng Rubric & LLM-judge
```bash
# Chấm đối chiếu trực tiếp với đề cương mẫu (.docx nằm ngoài corpus/)
python src/eval_with_sample.py outputs/IT4172/IT4172.json --sample eval/samples/IT4172_mau.docx --plos "PLO 01,PLO 02,PLO 03" --chapters 4 --corpus corpus

# Chấm một đề cương JSON đã sinh (ngữ cảnh từ corpus)
python src/evaluate.py outputs/IT4172/IT4172.json --plos "PLO 01,PLO 02,PLO 03" --chapters 4 --corpus corpus --judge

# Chấm đề cương mẫu .docx (baseline)
python src/evaluate.py eval/samples/IT4172_mau.docx --plos "PLO 01,PLO 02,PLO 03" --chapters 4
```

### Sinh ngân hàng câu hỏi Trắc nghiệm & Kiểm tra viết (.docx tiếng Việt)
```bash
python src/gen_exam.py outputs/IT4172/IT4172.json --corpus corpus --quiz 50 --written 10
```

### Xuất đề cương sang định dạng Word (.docx)
```bash
python src/render.py outputs/IT3011.json templates/syllabus_template.docx outputs/IT3011.docx
```

### Chạy kiểm thử tự động
```bash
python -m pytest -v
```
