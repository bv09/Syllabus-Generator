"""Tests cho eval_with_sample.py (LLM-judge đối chiếu đề cương mẫu)."""
import json

from src.eval_with_sample import evaluate_with_sample, format_sample_context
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
            "L1": {"evidence": "Bám sát chương chuẩn", "issue": "Không có", "score": 4},
            "L2": {"evidence": "CLO rõ ràng", "issue": "Không có", "score": 4},
            "L3": {"evidence": "Hợp lý", "issue": "Không có", "score": 3},
        })

    rep = evaluate_with_sample(gen, sample, plos=["PLO 01"], n_chapters=1, judge_llm=fake_judge)
    assert "Chương chuẩn từ đề cương trường" in captured["user"]
    assert not rep["partial"]
    assert any(c["id"] == "L1" and c["judge"]["score"] == 4 for c in rep["criteria"])
