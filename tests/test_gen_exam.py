"""Tests cho module sinh đề thi Quiz & Tự luận (src/gen_exam.py)."""
import json
from pathlib import Path

from docx import Document

import src.rag
from src.gen_exam import (
    ExamPack,
    QuizQuestion,
    WrittenQuestion,
    detect_exam_style,
    generate_exam,
    plan_exam_slots,
    render_quiz_docx,
    render_written_docx,
)
from src.rag import Chunk, Retriever
from src.schema import (
    CLO,
    AssessmentComponent,
    Bi,
    BlueprintCell,
    Chapter,
    CourseInfo,
    Syllabus,
    Workload,
)


def _sample_syllabus() -> Syllabus:
    info = CourseInfo(
        title=Bi(vi="Xử lý tín hiệu", en="Signal Processing"),
        code="XX4172",
        credits=2.0,
        workload=Workload(lecture_periods=30, exercise_periods=15, lab_periods=0, self_study_periods=60),
        teaching_methods=[Bi(vi="Trực tiếp", en="Offline")],
        relation_to_curriculum=Bi(vi="Bắt buộc", en="Mandatory"),
        prerequisites=[],
        semester=3,
        lecturers=["GV A"],
    )
    clos = [
        CLO(code="CLO1", description=Bi(vi="Liệt kê khái niệm", en="List concepts"),
            linked_plos=["PLO 01"], level="I", knowledge_type="factual", bloom_level="remember"),
        CLO(code="CLO2", description=Bi(vi="Giải thích biến đổi Z", en="Explain Z-transform"),
            linked_plos=["PLO 01"], level="R", knowledge_type="conceptual", bloom_level="understand"),
        CLO(code="CLO3", description=Bi(vi="Áp dụng FFT", en="Apply FFT"),
            linked_plos=["PLO 02"], level="R", knowledge_type="procedural", bloom_level="apply"),
        CLO(code="CLO4", description=Bi(vi="Phân tích bộ lọc IIR", en="Analyze IIR filters"),
            linked_plos=["PLO 02"], level="M", knowledge_type="procedural", bloom_level="analyze"),
    ]
    assessments = [
        AssessmentComponent(name=Bi(vi="Giữa kỳ", en="Midterm"), weight=30.0, timing=Bi(vi="Tuần 8", en="Week 8")),
        AssessmentComponent(name=Bi(vi="Cuối kỳ", en="Final"), weight=70.0, timing=Bi(vi="Tuần 17", en="Week 17")),
    ]
    quiz_m = [Bi(vi="Trắc nghiệm", en="Quiz")]
    writ_m = [Bi(vi="Kiểm tra viết", en="Written test")]
    blueprint = [
        BlueprintCell(component="Giữa kỳ", clo_code="CLO1", methods=quiz_m),
        BlueprintCell(component="Giữa kỳ", clo_code="CLO2", methods=quiz_m),
        BlueprintCell(component="Cuối kỳ", clo_code="CLO2", methods=writ_m),
        BlueprintCell(component="Cuối kỳ", clo_code="CLO3", methods=writ_m),
        BlueprintCell(component="Cuối kỳ", clo_code="CLO4", methods=writ_m),
    ]
    chapters = [
        Chapter(number=1, title=Bi(vi="Tín hiệu rời rạc", en="Discrete Signals"),
                topics=[Bi(vi="Lấy mẫu", en="Sampling")], clo_codes=["CLO1", "CLO2"],
                activities=Bi(vi="Giảng bài", en="Lecture")),
        Chapter(number=2, title=Bi(vi="Biến đổi Z và FFT", en="Z-transform and FFT"),
                topics=[Bi(vi="Miền hội tụ", en="ROC")], clo_codes=["CLO2", "CLO3"],
                activities=Bi(vi="Bài tập", en="Exercises")),
        Chapter(number=3, title=Bi(vi="Bộ lọc FIR", en="FIR Filters"),
                topics=[Bi(vi="Cửa sổ", en="Window")], clo_codes=["CLO3"],
                activities=Bi(vi="Thực hành", en="Lab")),
        Chapter(number=4, title=Bi(vi="Bộ lọc IIR", en="IIR Filters"),
                topics=[Bi(vi="Độ ổn định", en="Stability")], clo_codes=["CLO4"],
                activities=Bi(vi="Phân tích", en="Analysis")),
    ]
    return Syllabus(
        info=info,
        description=Bi(vi="Mô tả", en="Desc"),
        clos=clos,
        assessments=assessments,
        blueprint=blueprint,
        chapters=chapters,
        required_readings=[],
        recommended_readings=[],
    )


def test_plan_exam_slots_distributes_50_quiz_and_10_written():
    s = _sample_syllabus()
    plan = plan_exam_slots(s, n_quiz=50, n_written=10, max_quiz_batch=15)

    assert plan["quiz_component"] == "Giữa kỳ"
    assert plan["written_component"] == "Cuối kỳ"
    assert sum(cnt for _, _, cnt in plan["quiz_slots"]) == 50
    assert sum(cnt for _, _, cnt in plan["written_slots"]) == 10
    assert all(1 <= cnt <= 15 for _, _, cnt in plan["quiz_slots"])
    for _, clos, _ in plan["quiz_slots"]:
        assert set(clos) <= {"CLO1", "CLO2"}
    for _, clos, _ in plan["written_slots"]:
        assert set(clos) <= {"CLO2", "CLO3", "CLO4"}


class FakeExamLLM:
    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts: list[str] = []

    def __call__(self, system: str, user: str) -> str:
        self.prompts.append(user)
        return json.dumps(self.replies.pop(0), ensure_ascii=False)


def _quiz_item(idx: int, ch: int, clo: str, sources=None, bad_opt_prefix: bool = False,
               qtype: str = "applied", bloom_level: str = "understand"):
    opts = [
        f"{'A. ' if bad_opt_prefix else ''}Đáp án đúng {idx}",
        f"{'B. ' if bad_opt_prefix else ''}Phương án nhiễu 1 ({idx})",
        f"{'C. ' if bad_opt_prefix else ''}Phương án nhiễu 2 ({idx})",
        f"{'D. ' if bad_opt_prefix else ''}Phương án nhiễu 3 ({idx})",
    ]
    return {
        "chapter": ch,
        "clo_code": clo,
        "bloom_level": bloom_level,
        "question_type": qtype,
        "question": f"Câu hỏi trắc nghiệm chương {ch} số {idx}?",
        "options": opts,
        "answer": "A",
        "explanation": f"Giải thích ngắn cho câu {idx}.",
        "sources": sources or [],
    }


def _written_item(idx: int, ch: int, clo: str, sources=None, qtype: str = "applied"):
    return {
        "chapter": ch,
        "clo_code": clo,
        "bloom_level": "analyze",
        "question_type": qtype,
        "question": f"Hãy phân tích vấn đề tự luận chương {ch} câu {idx}?",
        "sample_answer": f"Đáp án mẫu cho câu {idx}.",
        "rubric_points": ["Nêu đúng khái niệm (50%)", "Phân tích và kết luận chính xác (50%)"],
        "sources": sources or [],
    }


def test_generate_exam_with_rag_retry_and_docx_export(tmp_path: Path):
    s = _sample_syllabus()
    # Giữ 3 chương: Ch.1-2 cho Quiz (nửa đầu), Ch.1-3 cho Tự luận (Ch.1=1, Ch.2=1, Ch.3=2)
    s.chapters = s.chapters[:3]
    s.chapters[0].clo_codes = ["CLO1"]
    s.chapters[1].clo_codes = ["CLO2"]
    s.chapters[2].clo_codes = ["CLO3", "CLO4"]
    r = Retriever([
        Chunk("book:0", "Tín hiệu rời rạc lấy mẫu và biến đổi Z trong miền hội tụ", src.rag.GENERAL, "book.pdf", course="XX4172"),
        Chunk("syl:0", "Tín hiệu rời rạc đề cương mẫu cũ", src.rag.SYLLABUS, "mau.docx", course="XX4172"),
        Chunk("other:0", "Tín hiệu rời rạc của môn khác", src.rag.GENERAL, "other.pdf", course="OTHER"),
    ])

    bad_quiz_batch = {"questions": [_quiz_item(1, 1, "CLO99")]}  # sai cả số lượng lẫn clo_code
    q_batch_1 = {"questions": [
        _quiz_item(1, 1, "CLO1", sources=["book:0", "fake_id"], bad_opt_prefix=True),
        _quiz_item(2, 1, "CLO1", sources=["book:0"]),
    ]}
    q_batch_2 = {"questions": [
        _quiz_item(3, 2, "CLO2", sources=["book:0"]),
        _quiz_item(4, 2, "CLO2"),
        _quiz_item(5, 2, "CLO2"),
        _quiz_item(6, 2, "CLO2"),
    ]}
    w_batch_1 = {"questions": [
        _written_item(1, 1, "CLO1", sources=["book:0"]),
    ]}
    w_batch_2 = {"questions": [
        _written_item(2, 2, "CLO2", sources=["book:0"]),
    ]}
    w_batch_3 = {"questions": [
        _written_item(3, 3, "CLO3", sources=["book:0", "nonexistent:9"]),
        _written_item(4, 3, "CLO4"),
    ]}

    fake = FakeExamLLM([bad_quiz_batch, q_batch_1, q_batch_2, w_batch_1, w_batch_2, w_batch_3])
    pack = generate_exam(s, retriever=r, n_quiz=6, n_written=4, llm=fake, max_quiz_batch=4)

    # Kiểm tra retry feedback & RAG isolation
    assert "CLO99" in fake.prompts[1]
    assert "[book:0]" in fake.prompts[0]
    assert "[syl:0]" not in fake.prompts[0]
    assert "[other:0]" not in fake.prompts[0]

    # Kiểm tra kết quả chuẩn hóa
    assert len(pack.quiz) == 6
    assert [q.number for q in pack.quiz] == [1, 2, 3, 4, 5, 6]
    assert pack.quiz[0].sources == ["book:0"]  # fake_id bị loại
    assert pack.quiz[0].options[ord(pack.quiz[0].answer) - ord("A")] == "Đáp án đúng 1"  # bỏ tiền tố "A. " và giữ đúng đáp án sau khi đảo

    assert len(pack.written) == 4
    assert [q.number for q in pack.written] == [1, 2, 3, 4]
    assert round(sum(q.points for q in pack.written), 2) == 10.0
    assert pack.written[2].sources == ["book:0"]

    # Kiểm tra xuất .docx
    quiz_docx = tmp_path / "XX4172_quiz.docx"
    written_docx = tmp_path / "XX4172_written.docx"
    render_quiz_docx(pack, quiz_docx)
    render_written_docx(pack, written_docx)

    assert quiz_docx.exists() and written_docx.exists()
    q_doc = Document(str(quiz_docx))
    w_doc = Document(str(written_docx))
    q_txt = "\n".join(p.text for p in q_doc.paragraphs)
    w_txt = "\n".join(p.text for p in w_doc.paragraphs)
    assert "PHẦN 1: ĐỀ TRẮC NGHIỆM" in q_txt and "PHẦN 2: ĐÁP ÁN VÀ GIẢI THÍCH" in q_txt
    assert "Bảng phân bổ theo chương và CLO" not in q_txt
    assert "Câu 1 [Chương 1 | Vận dụng]:" in q_txt
    assert "| CLO1 |" not in q_txt and "| understand |" not in q_txt
    assert f"{pack.quiz[0].answer}. Đáp án đúng 1" in q_txt
    assert "PHẦN 1: ĐỀ THI TỰ LUẬN" in w_txt and "PHẦN 2: ĐÁP ÁN MẪU VÀ BAREM CHẤM ĐIỂM" in w_txt
    assert "Bảng phân bổ theo chương và CLO" not in w_txt
    assert "Câu 1 (2.5 điểm) [Chương 1 | Vận dụng]:" in w_txt
    assert "| CLO1 |" not in w_txt and "| analyze |" not in w_txt


def test_detect_exam_style():
    s_math = _sample_syllabus()
    s_math.clos[2].description = Bi(vi="Cài đặt giải thuật FFT và bộ lọc số", en="Implement FFT algorithm and digital filters")
    assert detect_exam_style(s_math) == "math"

    # "Thuật toán ứng dụng" không được nhầm chữ "toán" sang math
    s_algo = _sample_syllabus()
    s_algo.info.title = Bi(vi="Thuật toán ứng dụng", en="Applied Algorithms")
    s_algo.description = Bi(
        vi="Trang bị cấu trúc dữ liệu, tham lam, chia để trị và quy hoạch động.",
        en="Covers data structures, greedy, divide and conquer, dynamic programming.",
    )
    assert detect_exam_style(s_algo) == "code"

    # Tên môn chung chung -> ưu tiên đọc mô tả môn học
    s_desc = _sample_syllabus()
    s_desc.info.title = Bi(vi="Chuyên đề công nghệ thông tin", en="IT Special Topics")
    s_desc.description = Bi(
        vi="Thiết kế cơ sở dữ liệu quan hệ, chuẩn hóa dữ liệu và tối ưu truy vấn SQL.",
        en="Relational database design, normalization and SQL optimization.",
    )
    assert detect_exam_style(s_desc) == "design"


def test_applied_ratio_triggers_retry_and_shuffles_answers():
    s = _sample_syllabus()
    all_theory = {"questions": [_quiz_item(i, 1, "CLO1", qtype="theory") for i in range(1, 5)]}
    good_q1 = {"questions": [_quiz_item(i, 1, "CLO1", qtype="applied" if i <= 2 else "theory") for i in range(1, 5)]}
    good_q2 = {"questions": [_quiz_item(i, 2, "CLO2", qtype="applied" if i <= 6 else "theory") for i in range(5, 9)]}
    fake = FakeExamLLM([all_theory, good_q1, good_q2])

    pack = generate_exam(s, retriever=None, n_quiz=8, n_written=0, llm=fake, max_quiz_batch=4, quiz_applied_ratio=0.5)
    assert "applied" in fake.prompts[1]
    assert len(pack.quiz) == 8
    answers = [q.answer for q in pack.quiz]
    assert set(answers) == {"A", "B", "C", "D"}
    for q in pack.quiz:
        idx = ord(q.answer) - ord("A")
        assert q.options[idx].startswith("Đáp án đúng ")


def test_midterm_quiz_caps_to_first_half_chapters():
    s = _sample_syllabus()
    s.chapters[2].clo_codes = ["CLO1", "CLO2", "CLO3"]
    s.chapters[3].clo_codes = ["CLO1", "CLO2", "CLO4"]

    plan = plan_exam_slots(s, n_quiz=50, n_written=10)
    quiz_chapters = {ch.number for ch, _, _ in plan["quiz_slots"]}
    written_chapters = {ch.number for ch, _, _ in plan["written_slots"]}
    assert quiz_chapters <= {1, 2}
    assert {3, 4} <= written_chapters
    assert any("Chương 1–2" in n for n in plan["notes"])


def test_written_covers_all_chapters_and_weights_core_chapters():
    s = _sample_syllabus()
    # Chương 1 chỉ gắn CLO1 (không nằm trong written_clos = {CLO2, CLO3, CLO4})
    s.chapters[0].clo_codes = ["CLO1"]

    plan = plan_exam_slots(s, n_quiz=50, n_written=10)
    by_ch = {ch.number: cnt for ch, _, cnt in plan["written_slots"]}
    assert set(by_ch) == {1, 2, 3, 4}
    assert by_ch[1] == 1
    assert sum(by_ch[c] for c in (2, 3, 4)) == 9
    assert by_ch[4] >= by_ch[2]


def test_remember_heavy_batch_triggers_retry():
    s = _sample_syllabus()
    all_rem = {"questions": [_quiz_item(i, 1, "CLO2", qtype="applied", bloom_level="remember") for i in range(1, 5)]}
    good_q1 = {"questions": [_quiz_item(i, 1, "CLO2", qtype="applied", bloom_level="apply") for i in range(1, 5)]}
    good_q2 = {"questions": [_quiz_item(i, 2, "CLO2", qtype="applied", bloom_level="apply") for i in range(5, 9)]}
    fake = FakeExamLLM([all_rem, good_q1, good_q2])

    pack = generate_exam(s, retriever=None, n_quiz=8, n_written=0, llm=fake, max_quiz_batch=4)
    assert "remember" in fake.prompts[1]
    assert len(pack.quiz) == 8


def test_high_clo_easy_question_triggers_retry():
    s = _sample_syllabus()
    # Ch.1-2 đều gắn CLO3 (apply) hoặc CLO4 (analyze)
    s.chapters[0].clo_codes = ["CLO3"]
    s.chapters[1].clo_codes = ["CLO4"]
    s.blueprint[0].clo_code = "CLO3"
    s.blueprint[1].clo_code = "CLO4"
    s.chapters[1].clo_codes = ["CLO4"]
    # Batch 1 gắn CLO4 (analyze) nhưng lại sinh câu dễ (theory + understand)
    too_easy = {"questions": [_quiz_item(i, 2, "CLO4", qtype="theory", bloom_level="understand") for i in range(1, 3)]}
    hard_q4 = {"questions": [_quiz_item(i, 2, "CLO4", qtype="applied", bloom_level="analyze") for i in range(1, 3)]}
    hard_q3 = {"questions": [_quiz_item(i, 1, "CLO3", qtype="applied", bloom_level="apply") for i in range(3, 5)]}
    fake = FakeExamLLM([hard_q3, too_easy, hard_q4])

    pack = generate_exam(s, retriever=None, n_quiz=4, n_written=0, llm=fake, max_quiz_batch=4)
    assert any("CLO4" in p and "quá dễ" in p for p in fake.prompts)
    assert len(pack.quiz) == 4


def test_soft_applied_warning_accepts_best_batch_without_crashing():
    s = _sample_syllabus()
    low_q1_try1 = {"questions": [_quiz_item(i, 1, "CLO1", qtype="applied" if i == 1 else "theory") for i in range(1, 5)]}
    low_q1_try2 = {"questions": [_quiz_item(i, 1, "CLO1", qtype="applied" if i == 1 else "theory") for i in range(1, 5)]}
    good_q2 = {"questions": [_quiz_item(i, 2, "CLO2", qtype="applied" if i <= 6 else "theory") for i in range(5, 9)]}
    fake = FakeExamLLM([low_q1_try1, low_q1_try2, good_q2])

    pack = generate_exam(s, retriever=None, n_quiz=8, n_written=0, llm=fake, max_quiz_batch=4, quiz_applied_ratio=0.5)
    assert len(pack.quiz) == 8
    assert any("applied" in n for n in pack.notes)


def test_render_docx_handles_xml_control_chars(tmp_path: Path):
    pack = ExamPack(
        course_code="IT4172",
        course_title="Xử lý tín hiệu",
        quiz=[QuizQuestion(
            number=1, chapter=1, clo_code="CLO1", bloom_level="apply", question_type="applied",
            question="Tính giá trị \x0crac{1}{2} + \x08eta\x00?",
            options=["1", "2", "3", "4"], answer="A", explanation="Kết quả \x0crac{1}{2}.",
        )],
        written=[WrittenQuestion(
            number=1, chapter=2, clo_code="CLO2", bloom_level="analyze", question_type="applied",
            points=10.0, question="Tính H(z) = \x0crac{1}{1 - z^{-1}}\x00",
            sample_answer="Ta có H(z) = \x0crac{z}{z-1} và \x08eta = 1",
            rubric_points=["Biến đổi \x0crac{1}{1-z^{-1}} (100%)"],
        )],
    )
    q_path = tmp_path / "q.docx"
    w_path = tmp_path / "w.docx"
    render_quiz_docx(pack, q_path)
    render_written_docx(pack, w_path)
    q_txt = "\n".join(p.text for p in Document(str(q_path)).paragraphs)
    w_txt = "\n".join(p.text for p in Document(str(w_path)).paragraphs)
    assert "\\frac{1}{2}" in q_txt
    assert "\\frac{z}{z-1}" in w_txt and "\\beta" in w_txt
