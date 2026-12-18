"""Sinh ngân hàng câu hỏi Trắc nghiệm (Quiz) & Kiểm tra viết (Tự luận) theo ma trận đánh giá + RAG.

Chạy:
    python src/gen_exam.py outputs/IT4172/IT4172.json --corpus corpus --quiz 50 --written 10
"""
from __future__ import annotations

import argparse
import json
import logging
import random
import re
from collections import defaultdict
from pathlib import Path
from typing import Callable, Literal

from docx import Document
from pydantic import BaseModel, Field, ValidationError

import bloom
import rag
from generate import parse_model
from schema import Chapter, Syllabus

log = logging.getLogger("gen_exam")
LLM = Callable[[str, str], str]

QUIZ_KEYS = ("trắc nghiệm", "quiz", "mcq", "multiple choice")
WRITTEN_KEYS = ("kiểm tra viết", "written", "tự luận", "essay")
LOW_BLOOM = {"remember", "understand", "apply"}

STYLE_GUIDES = {
    "math": (
        "Dạng bài TÍNH TOÁN / THIẾT KẾ CÓ SỐ LIỆU CỤ THỂ: tự tạo số liệu đầu vào mới dựa trên "
        "công thức, định lý hoặc thuật toán trong ngữ cảnh giáo trình (ví dụ: cho dãy tín hiệu, hàm truyền, "
        "tham số cụ thể để tính kết quả, kiểm tra ổn định hoặc thiết kế tham số). Không chép nguyên ví dụ "
        "cũ nếu có thể thay số liệu; với tự luận phải trình bày lời giải chi tiết từng bước."
    ),
    "code": (
        "Dạng bài ĐỌC CODE & TRUY VẾT THUẬT TOÁN: đưa đoạn mã ngắn (C/C++/Python hoặc mã giả chuẩn), "
        "cấu trúc dữ liệu hoặc trạng thái mảng/cây/đồ thị cụ thể; yêu cầu xác định output, tìm lỗi (bug), "
        "mô phỏng từng bước thực hiện thuật toán, đánh giá độ phức tạp O(.) của đoạn mã, hoặc viết hàm/thuật toán."
    ),
    "design": (
        "Dạng bài TÌNH HUỐNG & THIẾT KẾ HỆ THỐNG: đưa kịch bản thực tế hoặc lược đồ/topo/yêu cầu cụ thể; "
        "yêu cầu viết truy vấn SQL/chuẩn hóa dữ liệu, chia mạng con, chọn kiến trúc/mẫu thiết kế phù hợp "
        "và giải thích lý do kỹ thuật."
    ),
    "general": (
        "Dạng bài VẬN DỤNG CỤ THỂ: đặt tình huống, dữ liệu hoặc bài toán ứng dụng thực tế bám sát phương pháp "
        "trong giáo trình để người học tính toán, xử lý hoặc giải quyết vấn đề cụ thể (tránh hỏi định nghĩa chung chung)."
    ),
}

_CODE_KWS = (
    "thuật toán", "giải thuật", "cấu trúc dữ liệu", "lập trình", "c++", "stl", "python", "java",
    "trình biên dịch", "compiler", "hệ điều hành", "quy hoạch động", "tham lam", "quay lui",
    "nhánh cận", "nhánh và cận", "đồ thị", "cây phân đoạn", "segment tree", "độ phức tạp",
    "np-đầy đủ", "algorithm", "algorithms", "data structure", "programming",
)
_MATH_KWS = (
    "xử lý tín hiệu", "signal processing", "tín hiệu rời rạc", "toán học", "toán rời rạc",
    "toán cao cấp", "xác suất", "thống kê", "giải tích", "biến đổi z", "biến đổi fourier",
    "fourier", "dft", "fft", "laplace", "bộ lọc", "fir", "iir", "tích chập", "đại số",
    "tối ưu hóa", "phương trình sai phân",
)
_DESIGN_KWS = (
    "cơ sở dữ liệu", "database", "sql", "công nghệ phần mềm", "software engineering",
    "mạng máy tính", "network", "kiến trúc phần mềm", "hệ thống thông tin", "thiết kế hệ thống",
    "uml", "erd", "giao thức", "chuẩn hóa dữ liệu",
)

BLOOM_DIFFICULTY_GUIDE = {
    "remember": "Mức DỄ (Nhận biết): hỏi định nghĩa, thuật ngữ, khái niệm trực tiếp 1 bước.",
    "understand": "Mức TRUNG BÌNH (Thông hiểu): giải thích bản chất, ý nghĩa công thức hoặc so sánh 2 khái niệm.",
    "apply": "Mức KHÁ (Vận dụng — BẮT BUỘC câu `applied`): cho dữ liệu/đoạn mã/tham số cụ thể, đòi hỏi ≥ 2 bước tính toán hoặc truy vết để ra kết quả.",
    "analyze": "Mức KHÓ (Phân tích — BẮT BUỘC câu `applied`): cho tình huống/đoạn mã có bẫy hoặc điều kiện biên, yêu cầu tìm lỗi, đánh giá độ phức tạp hoặc phân tích đánh đổi.",
    "evaluate": "Mức RẤT KHÓ (Đánh giá — BẮT BUỘC câu `applied`): phản biện lựa chọn kiến trúc/thuật toán và lập luận điều kiện tối ưu.",
    "create": "Mức RẤT KHÓ (Sáng tạo/Thiết kế — BẮT BUỘC câu `applied`): thiết kế thuật toán, hàm truyền/bộ lọc hoặc giải pháp tổng hợp đáp ứng nhiều ràng buộc kỹ thuật.",
}

EXAM_SYSTEM = """Bạn là giảng viên đại học giàu kinh nghiệm ra đề thi kiểm định (AUN-QA / ABET).
Chỉ trả về MỘT đối tượng JSON hợp lệ theo đúng schema yêu cầu. Không giải thích, không markdown.
Toàn bộ câu hỏi, lựa chọn, đáp án và hướng dẫn chấm viết hoàn toàn bằng tiếng Việt chuẩn mực.
Bám sát NGỮ CẢNH GIÁO TRÌNH được cung cấp; chỉ ghi vào sources các id đoạn ngữ cảnh thực sự đã dùng."""


class QuizQuestion(BaseModel):
    number: int = 0
    chapter: int
    clo_code: str
    bloom_level: str
    question_type: Literal["theory", "applied"] = "theory"
    question: str
    options: list[str]
    answer: Literal["A", "B", "C", "D"]
    explanation: str
    sources: list[str] = Field(default_factory=list)


class WrittenQuestion(BaseModel):
    number: int = 0
    chapter: int
    clo_code: str
    bloom_level: str
    question_type: Literal["theory", "applied"] = "theory"
    points: float = 1.0
    question: str
    sample_answer: str
    rubric_points: list[str]
    sources: list[str] = Field(default_factory=list)


class QuizBatch(BaseModel):
    questions: list[QuizQuestion]


class WrittenBatch(BaseModel):
    questions: list[WrittenQuestion]


class ExamPack(BaseModel):
    course_code: str
    course_title: str
    quiz_component: str | None = None
    written_component: str | None = None
    quiz: list[QuizQuestion] = Field(default_factory=list)
    written: list[WrittenQuestion] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def _strip_opt_prefix(text: str) -> str:
    return re.sub(r"^[A-Da-d]\s*[.):\-]\s*", "", text.strip()).strip()


def _norm_q(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _count_kw_hits(text: str, kws: tuple[str, ...]) -> int:
    norm_txt = bloom.norm(text)
    return sum(
        1 for kw in kws
        if re.search(rf"(?<!\w){re.escape(bloom.norm(kw))}(?!\w)", norm_txt)
    )


def detect_exam_style(s: Syllabus) -> str:
    """Tự nhận diện phong cách bài tập vận dụng, lấy mô tả môn học làm trọng tâm."""
    cats = (("math", _MATH_KWS), ("code", _CODE_KWS), ("design", _DESIGN_KWS))
    desc_txt = f"{s.description.vi} {s.description.en}"
    title_txt = f"{s.info.title.vi} {s.info.title.en}"
    clos_txt = " ".join(f"{c.description.vi} {c.description.en}" for c in s.clos)

    desc_hits = {name: _count_kw_hits(desc_txt, kws) for name, kws in cats}
    title_hits = {name: _count_kw_hits(title_txt, kws) for name, kws in cats}
    clo_hits = {name: _count_kw_hits(clos_txt, kws) for name, kws in cats}

    scores = {
        name: 4 * desc_hits[name] + 3 * title_hits[name] + clo_hits[name]
        for name, _ in cats
    }
    best = max(scores, key=lambda n: (scores[n], desc_hits[n], title_hits[n]))
    if scores[best] > 0:
        return best

    chap_txt = " ".join(
        f"{ch.title.vi} {ch.title.en} " + " ".join(f"{t.vi} {t.en}" for t in ch.topics)
        for ch in s.chapters
    )
    chap_hits = {name: _count_kw_hits(chap_txt, kws) for name, kws in cats}
    best_chap = max(chap_hits, key=lambda n: chap_hits[n])
    return best_chap if chap_hits[best_chap] > 0 else "general"


def _calc_min_applied(count: int, ratio: float) -> int:
    if ratio <= 0 or count <= 0:
        return 0
    n = min(count, round(count * ratio))
    if ratio >= 0.5 and n == 0:
        n = 1
    return n


def _match_keys(cell, keys: tuple[str, ...]) -> bool:
    for m in cell.methods:
        for txt in (m.vi, m.en):
            n = bloom.norm(txt)
            if any(k in n for k in keys):
                return True
    return False


def _is_final_component(s: Syllabus, comp_names: list[str]) -> bool:
    """Kiểm tra thành phần đánh giá khớp có phải là thi cuối kỳ không."""
    by_name = {a.name.vi: a for a in s.assessments}
    for name in comp_names:
        a = by_name.get(name)
        texts = [name] + ([a.name.en, a.timing.vi, a.timing.en] if a else [])
        joined = bloom.norm(" ".join(texts))
        if any(k in joined for k in ("cuối kỳ", "final")):
            return True
    return False


_BLOOM_RANK = {
    "remember": 1, "understand": 2, "apply": 3, "analyze": 4, "evaluate": 5, "create": 6,
}


def _bloom_rank(level: str | None) -> int:
    return _BLOOM_RANK.get((level or "").lower(), 2)


def _distribute_weighted(total_n: int, weights: list[float], min_each: int = 0) -> list[int]:
    """Phân bổ total_n theo trọng số (largest remainder), đảm bảo min_each nếu đủ tổng câu."""
    if total_n <= 0 or not weights:
        return []
    n = len(weights)
    if min_each > 0 and total_n >= min_each * n:
        counts = [min_each] * n
        rem = total_n - min_each * n
    else:
        counts = [0] * n
        rem = total_n
    if rem <= 0:
        return counts
    eff = weights if sum(weights) > 0 else [1.0] * n
    tot_w = sum(eff)
    exact = [rem * w / tot_w for w in eff]
    adds = [int(x) for x in exact]
    counts = [c + a for c, a in zip(counts, adds)]
    leftover = rem - sum(adds)
    if leftover > 0:
        order = sorted(range(n), key=lambda i: (exact[i] - adds[i], eff[i], i), reverse=True)
        for i in order[:leftover]:
            counts[i] += 1
    return counts


def _plan_kind_slots(
    s: Syllabus,
    total_n: int,
    keys: tuple[str, ...],
    kind_label: str,
    max_batch: int,
    prefer_low_bloom: bool,
    auto_midterm_cap: bool = False,
    cover_all_chapters: bool = False,
) -> tuple[str | None, list[tuple[Chapter, list[str], int]], list[str]]:
    if total_n <= 0:
        return None, [], []
    notes: list[str] = []
    matched = [c for c in s.blueprint if _match_keys(c, keys)]
    comp_names: list[str] = []
    clo_set: set[str] = set()
    for c in matched:
        if c.component not in comp_names:
            comp_names.append(c.component)
        clo_set.add(c.clo_code)

    target_clos = [c.code for c in s.clos if c.code in clo_set]
    if not target_clos:
        if prefer_low_bloom:
            target_clos = [c.code for c in s.clos if (c.bloom_level or "").lower() in LOW_BLOOM]
        if not target_clos:
            target_clos = [c.code for c in s.clos]
        notes.append(f"Ma trận đánh giá chưa khai báo rõ thành phần {kind_label}; tự động phân bổ theo CLO phù hợp.")

    candidate_chapters = list(s.chapters)
    if auto_midterm_cap and len(candidate_chapters) >= 2 and not _is_final_component(s, comp_names):
        max_ch = (len(candidate_chapters) + 1) // 2
        capped = [ch for ch in candidate_chapters if ch.number <= max_ch]
        if capped:
            candidate_chapters = capped
            notes.append(f"Quiz giữa kỳ tự động giới hạn trong nửa đầu học phần (Chương 1–{max_ch}).")

    clo_map = {c.code: c for c in s.clos}
    eligible: list[tuple[Chapter, list[str]]] = []
    weights: list[float] = []

    if cover_all_chapters:
        for ch in candidate_chapters:
            overlap = [code for code in ch.clo_codes if code in target_clos]
            clos = overlap if overlap else (list(ch.clo_codes) or list(target_clos))
            max_b = max((_bloom_rank(clo_map[c].bloom_level) for c in clos if c in clo_map), default=2)
            eligible.append((ch, clos))
            if overlap:
                weights.append(float(max_b + len(overlap)))
            else:
                weights.append(0.0 if total_n >= len(candidate_chapters) else 0.5)
    else:
        for ch in candidate_chapters:
            overlap = [code for code in ch.clo_codes if code in target_clos]
            if overlap:
                max_b = max((_bloom_rank(clo_map[c].bloom_level) for c in overlap if c in clo_map), default=2)
                eligible.append((ch, overlap))
                weights.append(float(max_b) + 0.5 * len(overlap))
        if not eligible:
            eligible = [(ch, list(target_clos)) for ch in candidate_chapters]
            weights = [1.0] * len(eligible)

    min_each = 1 if total_n >= len(eligible) else 0
    counts = _distribute_weighted(total_n, weights, min_each=min_each)

    slots: list[tuple[Chapter, list[str], int]] = []
    for (ch, clos), cnt in zip(eligible, counts):
        while cnt > 0:
            step = min(cnt, max_batch)
            slots.append((ch, clos, step))
            cnt -= step

    return (", ".join(comp_names) if comp_names else None), slots, notes


def plan_exam_slots(s: Syllabus, n_quiz: int, n_written: int, max_quiz_batch: int = 15) -> dict:
    """Lập kế hoạch phân bổ câu hỏi Quiz & Tự luận theo ma trận đánh giá và các chương."""
    q_comp, q_slots, q_notes = _plan_kind_slots(
        s, n_quiz, QUIZ_KEYS, "Trắc nghiệm (Quiz)", max_quiz_batch,
        prefer_low_bloom=True, auto_midterm_cap=True, cover_all_chapters=False,
    )
    w_comp, w_slots, w_notes = _plan_kind_slots(
        s, n_written, WRITTEN_KEYS, "Kiểm tra viết", max(10, n_written),
        prefer_low_bloom=False, auto_midterm_cap=False, cover_all_chapters=True,
    )
    return {
        "quiz_component": q_comp,
        "written_component": w_comp,
        "quiz_slots": q_slots,
        "written_slots": w_slots,
        "notes": q_notes + w_notes,
    }


def retrieve_chapter_context(
    retriever: rag.Retriever | None, s: Syllabus, ch: Chapter, k: int = 8
) -> list[rag.Hit]:
    """Truy hồi các đoạn giáo trình của đúng học phần phù hợp với từng chương."""
    if retriever is None:
        return []
    q = f"{s.info.title.vi} {ch.title.vi} " + " ".join(t.vi for t in ch.topics)
    return retriever.search(
        q, k=k, kinds={rag.GENERAL, "toc"}, course=s.info.code, exclude_syllabus_course=s.info.code
    )


def _format_ctx(hits: list[rag.Hit], limit: int = 750) -> str:
    if not hits:
        return "(trống: không có đoạn giáo trình trong corpus; bám sát chủ đề chương và ghi sources=[])"
    return "\n".join(f"[{h.chunk.id}] {h.chunk.text[:limit]}" for h in hits)


def _clo_lines(s: Syllabus, allowed_clos: list[str]) -> str:
    by_code = {c.code: c for c in s.clos}
    lines = []
    for code in allowed_clos:
        c = by_code.get(code)
        if c:
            lv = (c.bloom_level or "understand").lower()
            guide = BLOOM_DIFFICULTY_GUIDE.get(lv, "")
            lines.append(f"- {c.code} [Bloom: {lv}]: {c.description.vi}" + (f"\n  → Yêu cầu độ khó: {guide}" if guide else ""))
    return "\n".join(lines)


def _schema(cls) -> str:
    return json.dumps(cls.model_json_schema(), ensure_ascii=False)


def _build_quiz_prompt(
    s: Syllabus, ch: Chapter, allowed_clos: list[str], count: int,
    hits: list[rag.Hit], prior_stems: list[str],
    min_applied: int = 0, style_guide: str = "", focus: str = "",
) -> str:
    topics_txt = "; ".join(t.vi for t in ch.topics)
    avoid_txt = (
        "\nKhông trùng ý với các câu đã sinh trước đó trong chương này:\n- "
        + "\n- ".join(prior_stems[-20:])
        if prior_stems else ""
    )
    focus_txt = f"\nTrọng tâm bổ sung từ giảng viên: {focus}" if focus else ""
    applied_rule = (
        f'- BẮT BUỘC có ít nhất {min_applied}/{count} câu đặt `"question_type": "applied"` theo hướng sau:\n'
        f'  {style_guide}\n'
        f'  Các câu còn lại đặt `"question_type": "theory"` (lý thuyết, khái niệm, so sánh).'
        if min_applied > 0 else '- Phân loại `"question_type"` là `"theory"` hoặc `"applied"` phù hợp.'
    )
    return f"""Học phần: {s.info.title.vi} ({s.info.code})
Chương {ch.number}: {ch.title.vi}
Các mục nội dung: {topics_txt}{focus_txt}

CLO cần đo:
{_clo_lines(s, allowed_clos)}

NGỮ CẢNH GIÁO TRÌNH:
{_format_ctx(hits)}

Hãy sinh ĐÚNG {count} câu hỏi TRẮC NGHIỆM (4 lựa chọn A, B, C, D) bằng tiếng Việt.
Quy tắc bắt buộc:
- Toàn bộ nội dung viết bằng tiếng Việt.
- Mỗi câu gắn đúng `chapter`: {ch.number}, `clo_code` thuộc {allowed_clos}, và `bloom_level` phù hợp mức của CLO (phân bổ cân đối các CLO trong {allowed_clos}, không dồn hết vào CLO1 dễ).
- PHÂN HÓA RÕ ĐỘ KHÓ THEO CLO:
  + Câu gắn CLO mức `remember`/`understand` (CLO1, CLO2): hỏi khái niệm, giải thích bản chất hoặc so sánh (hạn chế tối đa `remember` ≤ 25% số câu).
  + Câu gắn CLO mức `apply` trở lên (thường là CLO3, CLO4...): **BẮT BUỘC** đặt `"question_type": "applied"`, đưa dữ liệu/tham số/đoạn mã cụ thể đòi hỏi ≥ 2–3 bước tính toán, truy vết hoặc phân tích bẫy/điều kiện biên (`bloom_level: "apply"` hoặc `"analyze"`), tuyệt đối KHÔNG hỏi định nghĩa đơn giản cho CLO3+.
  + Các phương án nhiễu phải hợp lý (phản ánh lỗi sai phổ biến của sinh viên), tránh đáp án nhiễu lộ liễu.
{applied_rule}
- `options` có ĐÚNG 4 phương án khác nhau rõ rệt, KHÔNG tự thêm tiền tố "A. ", "B. ", "C. ", "D. " vào đầu phương án; KHÔNG dùng các câu phụ thuộc vị trí như "Cả A và B", "Tất cả đáp án trên".
- `answer` chỉ là một ký tự trong ["A", "B", "C", "D"]; `explanation` giải thích ngắn gọn (nếu là câu `applied`, ghi rõ phép tính/truy vết ngắn gọn).
- `sources`: danh sách id trong NGỮ CẢNH GIÁO TRÌNH đã dùng (để [] nếu không dùng đoạn nào).{avoid_txt}

Schema JSON:
{_schema(QuizBatch)}"""


def _build_written_prompt(
    s: Syllabus, ch: Chapter, allowed_clos: list[str], count: int,
    hits: list[rag.Hit], prior_stems: list[str],
    min_applied: int = 0, style_guide: str = "", focus: str = "",
) -> str:
    topics_txt = "; ".join(t.vi for t in ch.topics)
    avoid_txt = (
        "\nKhông trùng ý với các câu đã sinh trước đó trong chương này:\n- "
        + "\n- ".join(prior_stems[-10:])
        if prior_stems else ""
    )
    focus_txt = f"\nTrọng tâm bổ sung từ giảng viên: {focus}" if focus else ""
    applied_rule = (
        f'- BẮT BUỘC có ít nhất {min_applied}/{count} câu đặt `"question_type": "applied"` theo hướng sau:\n'
        f'  {style_guide}\n'
        f'  Không chỉ hỏi "Trình bày khái niệm..."; với câu `applied`, `sample_answer` PHẢI giải chi tiết từng bước để ra đáp số/kết quả cuối cùng.'
        if min_applied > 0 else '- Phân loại `"question_type"` là `"theory"` hoặc `"applied"` phù hợp.'
    )
    return f"""Học phần: {s.info.title.vi} ({s.info.code})
Chương {ch.number}: {ch.title.vi}
Các mục nội dung: {topics_txt}{focus_txt}

CLO cần đo:
{_clo_lines(s, allowed_clos)}

NGỮ CẢNH GIÁO TRÌNH:
{_format_ctx(hits)}

Hãy sinh ĐÚNG {count} câu hỏi TỰ LUẬN (KIỂM TRA VIẾT) bằng tiếng Việt.
Quy tắc bắt buộc:
- Toàn bộ nội dung viết bằng tiếng Việt.
- Mỗi câu gắn đúng `chapter`: {ch.number}, `clo_code` thuộc {allowed_clos}, và `bloom_level` khớp mức của CLO (phân bổ cân đối các CLO trong {allowed_clos}).
- PHÂN HÓA RÕ ĐỘ KHÓ ĐỀ THI CUỐI KỲ: hạn chế tối đa câu hỏi tái hiện lý thuyết đơn thuần (`remember`/`understand`); câu gắn CLO3, CLO4... (`apply`/`analyze`/`evaluate`/`create`) **BẮT BUỘC** phải là bài toán/tình huống vận dụng tổng hợp nhiều bước, có số liệu/đoạn mã/yêu cầu thiết kế cụ thể (`question_type: "applied"`).
{applied_rule}
- Có `sample_answer` (đáp án mẫu chi tiết từng bước) và `rubric_points` (2-4 ý chấm điểm rõ ràng kèm % hoặc điểm thành phần).
- `sources`: danh sách id trong NGỮ CẢNH GIÁO TRÌNH đã dùng (để [] nếu không dùng đoạn nào).{avoid_txt}

Schema JSON:
{_schema(WrittenBatch)}"""


def _validate_batch(
    obj, count: int, allowed_clos: list[str], seen_questions: set[str],
    is_quiz: bool, min_applied: int = 0, allow_mostly_remember: bool = True,
    clo_bloom_map: dict[str, str] | None = None,
) -> tuple[list[str], list[str]]:
    errs: list[str] = []
    warns: list[str] = []
    qs = obj.questions
    if len(qs) != count:
        errs.append(f"Yêu cầu ĐÚNG {count} câu, nhưng nhận được {len(qs)} câu.")
    n_applied = sum(q.question_type == "applied" for q in qs)
    if n_applied < min_applied:
        warns.append(
            f"Số câu bài tập vận dụng (`question_type: 'applied'`) hơi thấp ({n_applied}/{count}, "
            f"khuyến nghị ≥ {min_applied})."
        )
    if not allow_mostly_remember and count >= 3:
        max_rem = max(1, round(count * 0.25))
        n_rem = sum((q.bloom_level or "").lower() == "remember" for q in qs)
        if n_rem > max_rem:
            warns.append(
                f"Hơi nhiều câu mức 'remember' ({n_rem}/{count}, khuyến nghị ≤ {max_rem}): "
                f"nên nâng lên mức understand/apply/analyze gắn với các CLO bậc cao trong {allowed_clos}."
            )
    local_seen: set[str] = set()
    for idx, q in enumerate(qs, 1):
        norm = _norm_q(q.question)
        if not norm:
            errs.append(f"Câu {idx}: nội dung câu hỏi trống.")
        elif norm in seen_questions or norm in local_seen:
            errs.append(f"Câu {idx}: bị trùng lặp câu hỏi đã có.")
        local_seen.add(norm)
        if q.clo_code not in allowed_clos:
            errs.append(f"Câu {idx}: clo_code '{q.clo_code}' không thuộc {allowed_clos}.")
        elif clo_bloom_map and q.clo_code in clo_bloom_map:
            target_b = (clo_bloom_map[q.clo_code] or "").lower()
            q_b = (q.bloom_level or "").lower()
            if target_b in {"apply", "analyze", "evaluate", "create"} and (
                q.question_type != "applied" or q_b == "remember"
            ):
                warns.append(
                    f"Câu {idx} gắn {q.clo_code} (mức {target_b}) nhưng đang quá dễ "
                    f"(question_type='{q.question_type}', bloom='{q_b}'): phải viết thành bài vận dụng thực thụ (`applied`)."
                )
            elif target_b in {"analyze", "evaluate", "create"} and q_b in {"remember", "understand"}:
                warns.append(
                    f"Câu {idx} gắn {q.clo_code} (CLO bậc cao '{target_b}') nhưng bloom_level chỉ ở mức '{q_b}': "
                    f"cần nâng lên mức apply/analyze/{target_b}."
                )
        if is_quiz:
            opts = [_strip_opt_prefix(o) for o in q.options]
            if len(opts) != 4 or any(not o for o in opts):
                errs.append(f"Câu {idx}: options phải có đúng 4 phương án không rỗng.")
            elif len({o.lower() for o in opts}) < 4:
                errs.append(f"Câu {idx}: 4 phương án trong options bị trùng nhau.")
            if not q.explanation.strip():
                errs.append(f"Câu {idx}: thiếu explanation.")
        else:
            if not q.sample_answer.strip():
                errs.append(f"Câu {idx}: thiếu sample_answer.")
            if not q.rubric_points or any(not p.strip() for p in q.rubric_points):
                errs.append(f"Câu {idx}: rubric_points phải có ít nhất 1 ý chấm điểm không rỗng.")
    return errs, warns


def _run_batch(
    label: str, prompt: str, cls, count: int, ch_num: int,
    allowed_clos: list[str], valid_ids: set[str], seen_questions: set[str],
    llm: LLM, max_retry: int, is_quiz: bool, min_applied: int = 0,
    allow_mostly_remember: bool = True,
    clo_bloom_map: dict[str, str] | None = None,
) -> tuple[list, list[str]]:
    feedback = ""
    best_obj, best_key, best_errs, best_warns = None, None, [], []
    soft_retries = 0
    for attempt in range(1, max_retry + 1):
        user = prompt if not feedback else (
            prompt + f"\n\nLần trước có góp ý/lỗi:\n{feedback}\nHãy sửa các điểm trên và trả lại toàn bộ JSON hợp lệ."
        )
        print(f"  -> Sinh {label} (lần {attempt})...", flush=True)
        raw = llm(EXAM_SYSTEM, user)
        try:
            obj = parse_model(raw, cls)
        except (ValidationError, ValueError) as e:
            feedback = f"JSON không hợp lệ hoặc sai schema: {str(e)[:600]}"
            log.warning("[%s] lần %d: %s", label, attempt, feedback[:120])
            continue
        errs, warns = _validate_batch(
            obj, count, allowed_clos, seen_questions, is_quiz,
            min_applied=min_applied, allow_mostly_remember=allow_mostly_remember,
            clo_bloom_map=clo_bloom_map,
        )
        key = (len(errs), len(warns))
        if best_obj is None or key < best_key:
            best_obj, best_key, best_errs, best_warns = obj, key, errs, warns
        if key == (0, 0):
            break
        if not errs:
            soft_retries += 1
            if soft_retries > 1:
                break
        issues = errs + warns
        feedback = "\n".join(f"- {e}" for e in issues)[:1500]
        log.warning("[%s] lần %d: %d lỗi, %d lưu ý", label, attempt, len(errs), len(warns))

    if best_obj is None or best_errs:
        err_msg = "\n".join(f"- {e}" for e in best_errs) if best_errs else feedback
        raise RuntimeError(f"Sinh '{label}' thất bại sau {max_retry} lần:\n{err_msg}")

    for q in best_obj.questions:
        q.chapter = ch_num
        q.sources = [src for src in q.sources if src in valid_ids]
        if is_quiz:
            q.options = [_strip_opt_prefix(o) for o in q.options]
        seen_questions.add(_norm_q(q.question))
    return best_obj.questions, [f"[{label}] {w}" for w in best_warns]


def _shuffle_quiz_options(quiz_items: list[QuizQuestion], course_code: str) -> None:
    """Xáo trộn vị trí đáp án A/B/C/D để phân bố đều, tránh dồn hết về A."""
    if not quiz_items:
        return
    rng = random.Random(sum(ord(c) for c in course_code) + len(quiz_items))
    targets = (["A", "B", "C", "D"] * (len(quiz_items) // 4 + 1))[:len(quiz_items)]
    rng.shuffle(targets)
    for q, target in zip(quiz_items, targets):
        cur_idx = ord(q.answer) - ord("A")
        correct_text = q.options[cur_idx]
        distractors = [opt for i, opt in enumerate(q.options) if i != cur_idx]
        rng.shuffle(distractors)
        new_idx = ord(target) - ord("A")
        distractors.insert(new_idx, correct_text)
        q.options = distractors
        q.answer = target


def generate_exam(
    s: Syllabus,
    retriever: rag.Retriever | None = None,
    n_quiz: int = 50,
    n_written: int = 10,
    llm: LLM | None = None,
    max_quiz_batch: int = 15,
    max_retry: int = 3,
    k_rag: int = 8,
    style: str = "auto",
    focus: str = "",
    quiz_applied_ratio: float = 0.5,
    written_applied_ratio: float = 0.8,
) -> ExamPack:
    """Sinh bộ câu hỏi Trắc nghiệm và Kiểm tra viết bám sát ma trận đánh giá + RAG."""
    if llm is None:
        from llm import chat
        llm = lambda sys_p, usr_p: chat(sys_p, usr_p, temperature=0.3)  # noqa: E731

    resolved_style = detect_exam_style(s) if style == "auto" else style
    style_guide = STYLE_GUIDES.get(resolved_style, STYLE_GUIDES["general"])
    clo_map = {c.code: c for c in s.clos}
    clo_bloom_map = {c.code: (c.bloom_level or "").lower() for c in s.clos}

    plan = plan_exam_slots(s, n_quiz, n_written, max_quiz_batch=max_quiz_batch)
    notes = list(plan["notes"])
    if retriever is None:
        notes.append("Không có corpus RAG: câu hỏi được sinh từ chủ đề chương trong đề cương.")

    ctx_cache: dict[int, list[rag.Hit]] = {}
    for ch in s.chapters:
        ctx_cache[ch.number] = retrieve_chapter_context(retriever, s, ch, k=k_rag)

    quiz_items: list[QuizQuestion] = []
    seen_quiz: set[str] = set()
    stems_by_ch: dict[int, list[str]] = defaultdict(list)

    for idx, (ch, clos, cnt) in enumerate(plan["quiz_slots"], 1):
        hits = ctx_cache.get(ch.number, [])
        valid_ids = {h.chunk.id for h in hits}
        min_app = _calc_min_applied(cnt, quiz_applied_ratio)
        allow_rem = not any(_bloom_rank(clo_map[c].bloom_level) >= 2 for c in clos if c in clo_map)
        prompt = _build_quiz_prompt(
            s, ch, clos, cnt, hits, stems_by_ch[ch.number],
            min_applied=min_app, style_guide=style_guide, focus=focus,
        )
        batch, b_warns = _run_batch(
            f"Quiz ch.{ch.number} (#{idx}, {cnt} câu)", prompt, QuizBatch, cnt, ch.number,
            clos, valid_ids, seen_quiz, llm, max_retry, is_quiz=True,
            min_applied=min_app, allow_mostly_remember=allow_rem,
            clo_bloom_map=clo_bloom_map,
        )
        notes.extend(b_warns)
        for q in batch:
            stems_by_ch[ch.number].append(q.question)
        quiz_items.extend(batch)

    written_items: list[WrittenQuestion] = []
    seen_written: set[str] = set()
    w_stems_by_ch: dict[int, list[str]] = defaultdict(list)

    for idx, (ch, clos, cnt) in enumerate(plan["written_slots"], 1):
        hits = ctx_cache.get(ch.number, [])
        valid_ids = {h.chunk.id for h in hits}
        min_app = _calc_min_applied(cnt, written_applied_ratio)
        allow_rem = not any(_bloom_rank(clo_map[c].bloom_level) >= 2 for c in clos if c in clo_map)
        prompt = _build_written_prompt(
            s, ch, clos, cnt, hits, w_stems_by_ch[ch.number],
            min_applied=min_app, style_guide=style_guide, focus=focus,
        )
        batch, b_warns = _run_batch(
            f"Tự luận ch.{ch.number} (#{idx}, {cnt} câu)", prompt, WrittenBatch, cnt, ch.number,
            clos, valid_ids, seen_written, llm, max_retry, is_quiz=False,
            min_applied=min_app, allow_mostly_remember=allow_rem,
            clo_bloom_map=clo_bloom_map,
        )
        notes.extend(b_warns)
        for q in batch:
            w_stems_by_ch[ch.number].append(q.question)
        written_items.extend(batch)

    for i, q in enumerate(quiz_items, 1):
        q.number = i
    _shuffle_quiz_options(quiz_items, s.info.code)

    for i, q in enumerate(written_items, 1):
        q.number = i
    if written_items:
        m = len(written_items)
        base = round(10.0 / m, 2)
        for q in written_items[:-1]:
            q.points = base
        written_items[-1].points = round(10.0 - base * (m - 1), 2)

    return ExamPack(
        course_code=s.info.code,
        course_title=s.info.title.vi,
        quiz_component=plan["quiz_component"],
        written_component=plan["written_component"],
        quiz=quiz_items,
        written=written_items,
        notes=notes,
    )


_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _xml_safe(text: str) -> str:
    """Làm sạch ký tự điều khiển không hợp lệ trong XML (ví dụ \\frac bị JSON decode thành \\x0c)."""
    text = re.sub(r"\x0c(?=[A-Za-z])", r"\\f", text)
    text = re.sub(r"\x08(?=[A-Za-z])", r"\\b", text)
    return _XML_CTRL_RE.sub("", text)


def _add_table(doc: Document, headers: list[str], rows: list[list[str]]) -> None:
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.style = "Table Grid"
    for j, h in enumerate(headers):
        tbl.rows[0].cells[j].text = _xml_safe(h)
    for i, r in enumerate(rows, 1):
        for j, val in enumerate(r):
            tbl.rows[i].cells[j].text = _xml_safe(val)


def _qtype_label(qtype: str) -> str:
    return "Vận dụng" if qtype == "applied" else "Lý thuyết"


def render_quiz_docx(pack: ExamPack, out_path: Path) -> None:
    """Xuất bộ đề Trắc nghiệm và Đáp án ra file .docx tiếng Việt."""
    doc = Document()
    doc.add_heading(_xml_safe(f"NGÂN HÀNG CÂU HỎI TRẮC NGHIỆM — {pack.course_code}"), level=0)
    doc.add_paragraph(_xml_safe(f"Học phần: {pack.course_title} ({pack.course_code})"))
    if pack.quiz_component:
        doc.add_paragraph(_xml_safe(f"Thành phần đánh giá: {pack.quiz_component}"))
    n_app = sum(q.question_type == "applied" for q in pack.quiz)
    doc.add_paragraph(
        f"Tổng số câu: {len(pack.quiz)} câu (Vận dụng: {n_app} | Lý thuyết: {len(pack.quiz) - n_app})"
    )

    doc.add_heading("PHẦN 1: ĐỀ TRẮC NGHIỆM", level=1)
    labels = ("A", "B", "C", "D")
    for q in pack.quiz:
        p = doc.add_paragraph()
        run = p.add_run(
            f"Câu {q.number} [Chương {q.chapter} | {_qtype_label(q.question_type)}]: "
        )
        run.bold = True
        p.add_run(_xml_safe(q.question))
        for lbl, opt in zip(labels, q.options):
            doc.add_paragraph(_xml_safe(f"    {lbl}. {opt}"))

    doc.add_page_break()
    doc.add_heading("PHẦN 2: ĐÁP ÁN VÀ GIẢI THÍCH", level=1)
    key_rows = [[str(q.number), q.answer, q.clo_code, f"Chương {q.chapter}"] for q in pack.quiz]
    _add_table(doc, ["Câu", "Đáp án", "CLO", "Chương"], key_rows)

    doc.add_heading("Giải thích chi tiết", level=2)
    for q in pack.quiz:
        src = f" (Nguồn: {', '.join(q.sources)})" if q.sources else ""
        p = doc.add_paragraph()
        r = p.add_run(f"Câu {q.number} — Đáp án {q.answer}: ")
        r.bold = True
        p.add_run(_xml_safe(f"{q.explanation}{src}"))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))


def render_written_docx(pack: ExamPack, out_path: Path) -> None:
    """Xuất bộ đề Kiểm tra viết (tự luận) và Barem chấm điểm ra file .docx tiếng Việt."""
    doc = Document()
    doc.add_heading(_xml_safe(f"ĐỀ KIỂM TRA VIẾT (TỰ LUẬN) — {pack.course_code}"), level=0)
    doc.add_paragraph(_xml_safe(f"Học phần: {pack.course_title} ({pack.course_code})"))
    if pack.written_component:
        doc.add_paragraph(_xml_safe(f"Thành phần đánh giá: {pack.written_component}"))
    total_pts = round(sum(q.points for q in pack.written), 2)
    n_app = sum(q.question_type == "applied" for q in pack.written)
    doc.add_paragraph(
        f"Tổng số câu: {len(pack.written)} câu (Vận dụng: {n_app} | Lý thuyết: {len(pack.written) - n_app}) "
        f"| Thang điểm: {total_pts:g}"
    )

    doc.add_heading("PHẦN 1: ĐỀ THI TỰ LUẬN", level=1)
    for q in pack.written:
        p = doc.add_paragraph()
        r = p.add_run(
            f"Câu {q.number} ({q.points:g} điểm) [Chương {q.chapter} | {_qtype_label(q.question_type)}]: "
        )
        r.bold = True
        p.add_run(_xml_safe(q.question))

    doc.add_page_break()
    doc.add_heading("PHẦN 2: ĐÁP ÁN MẪU VÀ BAREM CHẤM ĐIỂM", level=1)
    for q in pack.written:
        p = doc.add_paragraph()
        r = p.add_run(f"Câu {q.number} ({q.points:g} điểm — Chương {q.chapter}):")
        r.bold = True
        doc.add_paragraph(_xml_safe(f"Đáp án mẫu: {q.sample_answer}"))
        doc.add_paragraph("Barem chấm điểm:")
        for pt in q.rubric_points:
            doc.add_paragraph(_xml_safe(f"  - {pt}"))
        if q.sources:
            doc.add_paragraph(_xml_safe(f"Nguồn giáo trình: {', '.join(q.sources)}"))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser(description="Sinh bộ câu hỏi Quiz & Tự luận từ đề cương JSON + RAG.")
    ap.add_argument("syllabus_path", help="Đường dẫn file đề cương JSON (vd: outputs/IT4172/IT4172.json)")
    ap.add_argument("--corpus", default="corpus", help="Thư mục corpus RAG (truyền '' để tắt RAG)")
    ap.add_argument("--quiz", type=int, default=50, help="Số câu trắc nghiệm (mặc định 50)")
    ap.add_argument("--written", type=int, default=10, help="Số câu kiểm tra viết (mặc định 10)")
    ap.add_argument("--batch-size", type=int, default=15, help="Số câu tối đa mỗi lần gọi LLM cho Quiz")
    ap.add_argument("--out-dir", default=None, help="Thư mục lưu đầu ra (mặc định cùng thư mục với syllabus)")
    ap.add_argument("--no-dense", action="store_true", help="Chỉ dùng BM25, tắt dense embedding")
    ap.add_argument("--style", choices=["auto", "math", "code", "design"], default="auto",
                    help="Phong cách câu vận dụng: auto (tự đoán theo môn), math, code, design")
    ap.add_argument("--focus", default="", help="Hướng dẫn trọng tâm thêm cho giảng viên (vd: 'ưu tiên đọc code C++')")
    ap.add_argument("--quiz-applied-ratio", type=float, default=0.5,
                    help="Tỉ lệ tối thiểu câu vận dụng trong Quiz (mặc định 0.5)")
    ap.add_argument("--written-applied-ratio", type=float, default=0.8,
                    help="Tỉ lệ tối thiểu câu vận dụng trong Tự luận (mặc định 0.8)")
    args = ap.parse_args()

    syl_path = Path(args.syllabus_path)
    s = Syllabus.model_validate(json.loads(syl_path.read_text(encoding="utf-8")))
    retr = rag.build_retriever(args.corpus, use_dense=not args.no_dense, course=s.info.code) if args.corpus else None
    mode = "Hybrid: BM25 + Dense" if (retr and retr.embed_fn) else ("BM25-only" if retr else "không có RAG")
    resolved_style = detect_exam_style(s) if args.style == "auto" else args.style
    print(f"[RAG] Đã sẵn sàng ({mode}) cho {s.info.code} [style={resolved_style}] — sinh {args.quiz} câu Quiz, {args.written} câu Tự luận...",
          flush=True)

    pack = generate_exam(
        s, retriever=retr, n_quiz=args.quiz, n_written=args.written,
        max_quiz_batch=args.batch_size, style=args.style, focus=args.focus,
        quiz_applied_ratio=args.quiz_applied_ratio,
        written_applied_ratio=args.written_applied_ratio,
    )

    out_dir = Path(args.out_dir) if args.out_dir else syl_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    json_out = out_dir / f"{s.info.code}_exam.json"
    json_out.write_text(pack.model_dump_json(indent=2), encoding="utf-8")
    print("Đã ghi:", json_out, flush=True)

    if pack.quiz:
        q_docx = out_dir / f"{s.info.code}_quiz.docx"
        render_quiz_docx(pack, q_docx)
        print("Đã ghi:", q_docx, flush=True)

    if pack.written:
        w_docx = out_dir / f"{s.info.code}_written.docx"
        render_written_docx(pack, w_docx)
        print("Đã ghi:", w_docx, flush=True)

    for n in pack.notes:
        print("  ! lưu ý:", n, flush=True)


if __name__ == "__main__":
    main()
