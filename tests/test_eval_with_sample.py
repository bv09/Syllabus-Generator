"""Tests cho eval_with_sample.py (LLM-judge đối chiếu đề cương mẫu)."""
import json

import src.evaluate as evaluate
import src.rag as rag
import src.rubric as rubric
from src.eval_with_sample import evaluate_with_sample, extract_sample_topics, format_sample_context
from src.rag import Chunk, Retriever
from src.schema import Bi, Chapter, CLO, AssessmentComponent, BlueprintCell, CourseInfo, Syllabus, Workload


def _make_syllabus(code: str, ch_title: str) -> Syllabus:
    return Syllabus(
        info=CourseInfo(
            title=Bi(vi="Xử lý tín hiệu", en="Signal Processing"),
            code=code,
            credits=3.0,
            workload=Workload(lecture_periods=30, exercise_periods=15, lab_periods=0, self_study_periods=90),
            teaching_methods=[Bi(vi="Trực tiếp", en="Offline")],
            relation_to_curriculum=Bi(vi="Bắt buộc", en="Required"),
            prerequisites=[],
            language_of_instruction="Tiếng Việt",
            semester=5,
            lecturers=["GV A"],
            max_group_size=60,
        ),
        description=Bi(vi="Mô tả môn học", en="Course description"),
        clos=[
            CLO(
                code="CLO1",
                description=Bi(vi="Giải thích các khái niệm cơ bản", en="Explain basic concepts"),
                linked_plos=["PLO 01"],
                level="I",
                knowledge_type="conceptual",
                bloom_level="understand",
            )
        ],
        assessments=[
            AssessmentComponent(name=Bi(vi="Quá trình", en="Process"), weight=30.0, timing=Bi(vi="Tuần 8", en="Week 8")),
            AssessmentComponent(name=Bi(vi="Cuối kỳ", en="Final"), weight=70.0, timing=Bi(vi="Tuần 17", en="Week 17")),
        ],
        blueprint=[
            BlueprintCell(component="Quá trình", clo_code="CLO1", methods=[Bi(vi="Trắc nghiệm", en="Quiz")]),
            BlueprintCell(component="Cuối kỳ", clo_code="CLO1", methods=[Bi(vi="Kiểm tra viết", en="Written exam")]),
        ],
        chapters=[
            Chapter(
                number=1,
                title=Bi(vi=ch_title, en="Chapter 1"),
                topics=[Bi(vi="Tín hiệu rời rạc", en="Discrete signals")],
                clo_codes=["CLO1"],
                activities=Bi(vi="Giảng bài", en="Lecture"),
            )
        ],
        required_readings=[],
        recommended_readings=[],
    )


def test_format_sample_context_contains_sample_details():
    sample = _make_syllabus("IT4172", "Biến đổi Z mẫu của trường")
    ctx = format_sample_context(sample)
    assert "ĐỀ CƯƠNG MẪU CỦA TRƯỜNG: IT4172" in ctx
    assert "Biến đổi Z mẫu của trường" in ctx
    assert "CLO1: Giải thích các khái niệm cơ bản" in ctx


def test_evaluate_with_sample_passes_sample_ctx_to_judge():
    gen = _make_syllabus("IT4172", "Chương sinh tự động")
    sample = _make_syllabus("IT4172", "Chương chuẩn từ đề cương trường")
    captured = {}

    def fake_judge(system: str, user: str) -> str:
        captured["user"] = user
        return json.dumps({
            "L1": {"evidence": "Bám sát chương chuẩn", "issue": "Thiếu 1 mục phụ", "deductions": ["-2.0: Thiếu mục phụ"], "score": 8.0},
            "L2": {"evidence": "CLO rõ ràng", "issue": "Trùng nhẹ", "deductions": ["-2.0: Trùng nhẹ"], "score": 8.0},
            "L3": {"evidence": "Hợp lý", "issue": "Cần chỉnh giờ BT", "deductions": ["-3.0: Giờ BT"], "score": 7.0},
        })

    rep = evaluate_with_sample(gen, sample, plos=["PLO 01"], n_chapters=1, judge_llm=fake_judge)
    assert "Chương chuẩn từ đề cương trường" in captured["user"]
    assert not rep["partial"]
    assert rep["quality_score"] == 78.0
    assert rep["total"] == round(0.4 * rep["structure_score"] + 0.6 * rep["quality_score"], 1)
    assert any(c["id"] == "L1" and c["judge"]["score"] == 8.0 and c["judge"]["scale"] == 10 for c in rep["criteria"])


def test_evaluate_with_sample_checklist_computes_coverage_and_c1():
    gen = _make_syllabus("IT4172", "Chương sinh tự động")
    sample = _make_syllabus("IT4172", "Chương chuẩn")
    sample.chapters[0].topics = [
        Bi(vi="Tín hiệu rời rạc", en="Discrete signals"),
        Bi(vi="Biến đổi Z", en="Z transform"),
        Bi(vi="Biến đổi Laplace", en="Laplace transform"),
    ]
    prompts = []

    def fake_llm(system: str, user: str) -> str:
        prompts.append(user)
        if "DANH SÁCH CHỦ ĐỀ CỐT LÕI" in user:
            return json.dumps({
                "items": [
                    {"id": "T1", "status": "covered", "note": "Đủ"},
                    {"id": "T2", "status": "partial", "note": "Mới nêu sơ lược"},
                    {"id": "T3", "status": "missing", "note": "Không có"},
                ],
                "extra_off_topic": ["Chủ đề ngoài môn học"],
            })
        return json.dumps({
            "L1": {"evidence": "Thiếu T3", "issue": "Thiếu Laplace", "deductions": ["-3.0: Thiếu Laplace"], "score": 7.0},
            "L2": {"evidence": "CLO đạt", "issue": "Không có", "deductions": [], "score": 9.0},
            "L3": {"evidence": "Hợp lý", "issue": "Không có", "deductions": [], "score": 8.0},
        })

    rep = evaluate_with_sample(gen, sample, plos=["PLO 01"], n_chapters=1, judge_llm=fake_llm)
    chk = rep["sample_checklist"]
    assert chk["coverage_pct"] == 50.0
    assert chk["covered_count"] == 1
    assert chk["partial_count"] == 1
    assert chk["missing_count"] == 1
    assert chk["score"] == 0.47

    c1 = next(c for c in rep["criteria"] if c["id"] == "C1")
    assert c1["kind"] == "checklist"
    assert c1["score"] == 0.47
    assert "Biến đổi Laplace" in prompts[-1]
    assert rep["quality_score"] < 80.0
    assert rep["total"] == round(0.4 * rep["structure_score"] + 0.6 * rep["quality_score"], 1)


def test_rubric_aggregate_backward_compat_scale_4():
    s = _make_syllabus("IT4172", "Chương 1")
    det = rubric.run_deterministic(s, allowed_plos=["PLO 01"], n_chapters=1)
    verdicts = {
        "L1": {"evidence": "ok", "issue": "nhỏ", "score": 4, "scale": 4},
        "L2": {"evidence": "ok", "issue": "nhỏ", "score": 1, "scale": 4},
        "L3": {"evidence": "ok", "issue": "nhỏ", "score": 4, "scale": 4},
    }
    rep = rubric.aggregate(det, verdicts)
    # L1(10)*1.0 + L2(10)*0.0 + L3(5)*1.0 = 15/25 = 60.0
    assert rep["quality_score"] == 60.0
    assert rep["total"] == round(0.4 * rep["structure_score"] + 0.6 * 60.0, 1)


def test_extract_sample_topics_preserves_all_chapters_when_long():
    sample = _make_syllabus("IT4172", "Chương 1")
    sample.chapters = []
    for ch_num in range(1, 5):
        topics = [Bi(vi=f"{ch_num}.{j} Mục chính {j}", en=f"{ch_num}.{j} Main {j}") for j in range(1, 5)]
        topics += [Bi(vi=f"{ch_num}.1.{k} Tiểu mục con {k}", en=f"{ch_num}.1.{k} Sub {k}") for k in range(1, 8)]
        sample.chapters.append(
            Chapter(
                number=ch_num,
                title=Bi(vi=f"Chương {ch_num}", en=f"Chapter {ch_num}"),
                topics=topics,
                clo_codes=["CLO1"],
                activities=Bi(vi="Giảng bài", en="Lecture"),
            )
        )
    extracted = extract_sample_topics(sample, max_items=32)
    chapters_present = {t["chapter"] for t in extracted}
    assert chapters_present == {1, 2, 3, 4}
    assert all(not t["topic"].startswith(("1.1.", "2.1.", "3.1.", "4.1.")) for t in extracted)


def test_evaluate_isolates_course_and_excludes_other_courses():
    s = _make_syllabus("IT4172", "Tín hiệu và hệ thống rời rạc")
    r = Retriever([
        Chunk("sig:0", "Xử lý tín hiệu rời rạc, biến đổi Z và DFT FFT.", rag.GENERAL, "sig.pdf", course="IT4172"),
        Chunk("algo:0", "Thuật toán tham lam, chia để trị và quy hoạch động.", rag.GENERAL, "algo.pdf", course="IT3170"),
        Chunk("syl_self:0", "Đề cương cũ của IT4172", rag.SYLLABUS, "IT4172_old.docx", course="IT4172"),
    ])
    captured = {}

    def fake_judge(system: str, user: str) -> str:
        captured["user"] = user
        return json.dumps({
            "L1": {"evidence": "ok", "issue": "không", "deductions": [], "score": 9.0},
            "L2": {"evidence": "ok", "issue": "không", "deductions": [], "score": 9.0},
            "L3": {"evidence": "ok", "issue": "không", "deductions": [], "score": 9.0},
        })

    evaluate.evaluate(s, plos=["PLO 01"], n_chapters=1, retriever=r, judge_llm=fake_judge)
    assert "biến đổi Z" in captured["user"]
    assert "Thuật toán tham lam" not in captured["user"]
    assert "Đề cương cũ của IT4172" not in captured["user"]
