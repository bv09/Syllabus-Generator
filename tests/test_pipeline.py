"""Chạy pipeline bằng LLM giả: lần đầu CỐ TÌNH vi phạm luật, kiểm tra phản hồi được gửi ngược lại."""
import json
import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
SRC = str(Path(__file__).resolve().parents[1] / "src")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import src.schema
sys.modules["schema"] = src.schema

import src.generate as generate
import src.rag as rag
from src.rag import Chunk, Retriever
from src.schema import CourseInfo, Workload, Bi

INFO = CourseInfo(title=Bi(vi="Cấu trúc dữ liệu", en="Data Structures"), code="XX101", credits=2,
                  workload=Workload(lecture_periods=30, exercise_periods=15, lab_periods=0, self_study_periods=60),
                  teaching_methods=[Bi(vi="Trực tiếp", en="Offline")],
                  relation_to_curriculum=Bi(vi="Bắt buộc", en="Mandatory"), prerequisites=[],
                  semester=2, lecturers=["A"])
PLOS = ["PLO 01", "PLO 02"]


def clo(i, vi, en, kt="conceptual"):
    return {"code": f"CLO{i}", "description": {"vi": vi, "en": en}, "linked_plos": ["PLO 02"],
            "level": "R", "knowledge_type": kt, "bloom_level": None}


GOOD_CLO = {"description": {"vi": "Mô tả", "en": "Desc"}, "clos": [
    clo(1, "Giải thích khái niệm cấu trúc dữ liệu", "Explain data structure concepts"),
    clo(2, "Cài đặt ngăn xếp và hàng đợi", "Implement stacks and queues", "procedural"),
    clo(3, "Phân tích độ phức tạp thuật toán", "Analyze algorithm complexity"),
    clo(4, "Đề xuất cấu trúc dữ liệu phù hợp bài toán", "Propose suitable data structures"),
]}
BAD_CLO = json.loads(json.dumps(GOOD_CLO))
BAD_CLO["clos"][0]["linked_plos"] = ["PLO 99"]           # sai PLO
BAD_CLO["clos"][1]["description"] = {"vi": "Cấu trúc ngăn xếp", "en": "Stack structure"}  # không có động từ ở cả hai ngôn ngữ

CH = {"chapters": [{"number": i, "title": {"vi": f"Chương {i}", "en": f"Chapter {i}"},
                    "topics": [{"vi": "mục", "en": "item"}], "clo_codes": [f"CLO{(i % 4) + 1}"],
                    "activities": {"vi": "Giảng bài", "en": "Lecture"}, "sources": []} for i in (1, 2, 3, 4)]}
M = lambda v, e: [{"vi": v, "en": e}]
AS_BAD = {"assessments": [  # tổng 90 và CLO4 (Create) chỉ đo bằng trắc nghiệm
    {"name": {"vi": "Cuối kỳ", "en": "Final"}, "weight": 60, "timing": {"vi": "tuần 17", "en": "week 17"},
     "coverage": [{"clo_code": c, "methods": M("Trắc nghiệm", "Quiz")} for c in ("CLO1", "CLO2", "CLO3", "CLO4")]},
    {"name": {"vi": "Quá trình", "en": "Process"}, "weight": 30, "timing": {"vi": "tuần 1-15", "en": "weeks 1-15"},
     "coverage": [{"clo_code": "CLO1", "methods": M("Trắc nghiệm", "Quiz")}]}]}
AS_OK = json.loads(json.dumps(AS_BAD))
AS_OK["assessments"][1]["weight"] = 40
for i in (2, 3):  # CLO3 (Analyze) và CLO4 (Create) cần phương pháp có trần cao hơn trắc nghiệm
    AS_OK["assessments"][0]["coverage"][i]["methods"] = M("Kiểm tra viết", "Written test")


class Fake:
    def __init__(self, replies):
        self.replies, self.prompts = list(replies), []

    def __call__(self, system, user):
        self.prompts.append(user)
        return json.dumps(self.replies.pop(0), ensure_ascii=False)


def test_full_pipeline_with_retry_feedback_and_provenance():
    r = Retriever([Chunk("ref:0", "Cormen. Introduction to Algorithms. MIT Press, 2022.", rag.REFERENCE, "ref"),
                   Chunk("toc:0", "Cấu trúc dữ liệu: ngăn xếp, hàng đợi, cây", "toc", "toc")])
    fake = Fake([BAD_CLO, GOOD_CLO, CH, AS_BAD, AS_OK, {"required_ids": ["ref:0"], "recommended_ids": []}])
    s = generate.generate_syllabus(INFO, PLOS, 4, "cấu trúc dữ liệu", retriever=r, llm=fake)
    # phản hồi cụ thể đã được gửi ngược lại ở lần retry
    assert "PLO 99" in fake.prompts[1] and "động từ Bloom" in fake.prompts[1]
    assert "Tổng tỉ trọng = 90" in fake.prompts[4]
    # bloom_level do code gán; blueprint dựng bằng code
    assert [c.bloom_level for c in s.clos] == ["understand", "apply", "analyze", "create"]
    assert len(s.blueprint) == 5
    assert s.required_readings[0].source_id == "ref:0"
    assert not [n for n in s.notes if "Corpus" in n]


def test_no_corpus_gives_empty_refs_and_note():
    fake = Fake([GOOD_CLO, CH, AS_OK])
    s = generate.generate_syllabus(INFO, PLOS, 4, "x", retriever=None, llm=fake)
    assert s.required_readings == [] and any("giảng viên cần bổ sung" in n for n in s.notes)


def test_generate_uses_own_course_books_and_excludes_own_syllabus_and_other_course():
    r = Retriever([
        Chunk("book:0", "Cấu trúc dữ liệu ngăn xếp hàng đợi", rag.GENERAL, "book.pdf", course="XX101"),
        Chunk("syl_xx:0", "Cấu trúc dữ liệu đề cương cũ", rag.SYLLABUS, "old.docx", course="XX101"),
        Chunk("other_book:0", "Cấu trúc dữ liệu môn khác", rag.GENERAL, "other.pdf", course="OTHER"),
        Chunk("ref_xx:0", "Cormen. Introduction to Algorithms. MIT Press, 2022.", rag.REFERENCE, "ref.txt", course="XX101"),
        Chunk("ref_other:0", "Tanenbaum. Computer Networks. Pearson.", rag.REFERENCE, "ref.txt", course="OTHER"),
    ])
    fake = Fake([GOOD_CLO, CH, AS_OK, {"required_ids": ["ref_xx:0"], "recommended_ids": []}])
    s = generate.generate_syllabus(INFO, PLOS, 4, "cấu trúc dữ liệu", retriever=r, llm=fake)
    assert "[book:0]" in fake.prompts[0] and "[book:0]" in fake.prompts[1]
    assert "[syl_xx:0]" not in fake.prompts[0] and "[syl_xx:0]" not in fake.prompts[1]
    assert "[other_book:0]" not in fake.prompts[0] and "[other_book:0]" not in fake.prompts[1]
    assert "[ref_xx:0]" in fake.prompts[3] and "[ref_other:0]" not in fake.prompts[3]
    assert s.required_readings[0].source_id == "ref_xx:0"


def test_fixed_assessments_locks_methods():
    fixed = [
        {"name": {"vi": "Giữa kỳ", "en": "Midterm"}, "weight": 30.0,
         "timing": {"vi": "Tuần 8-10", "en": "Weeks 8-10"},
         "methods": [{"vi": "Trắc nghiệm", "en": "Quiz"}]},
        {"name": {"vi": "Cuối kỳ", "en": "Final"}, "weight": 70.0,
         "timing": {"vi": "Tuần 17-19", "en": "Weeks 17-19"},
         "methods": [{"vi": "Kiểm tra viết", "en": "Written test"}]},
    ]
    llm_as = {"assessments": [
        {"name": {"vi": "A", "en": "A"}, "weight": 40, "timing": {"vi": "t1", "en": "w1"},
         "coverage": [{"clo_code": "CLO1", "methods": M("Bài tập", "Assignment")},
                      {"clo_code": "CLO2", "methods": M("Kiểm tra giữa kỳ", "Midterm test")}]},
        {"name": {"vi": "B", "en": "B"}, "weight": 60, "timing": {"vi": "t2", "en": "w2"},
         "coverage": [{"clo_code": "CLO3", "methods": M("Vấn đáp", "Oral")},
                      {"clo_code": "CLO4", "methods": M("Đồ án", "Project")}]},
    ]}
    fake = Fake([GOOD_CLO, CH, llm_as])
    s = generate.generate_syllabus(INFO, PLOS, 4, "cấu trúc dữ liệu", retriever=None, llm=fake,
                                   fixed_assessments=fixed)
    mid_cells = [c for c in s.blueprint if c.component == "Giữa kỳ"]
    fin_cells = [c for c in s.blueprint if c.component == "Cuối kỳ"]
    assert all(c.methods == [Bi(vi="Trắc nghiệm", en="Quiz")] for c in mid_cells)
    assert all(c.methods == [Bi(vi="Kiểm tra viết", en="Written test")] for c in fin_cells)


def test_stage_refs_normalizes_short_ids_and_rejects_unknown():
    cands = [
        rag.Hit(Chunk("book:0", "Oppenheim. Discrete-Time Signal Processing.", rag.REFERENCE, "book.txt", course="XX101"), 1.0),
        rag.Hit(Chunk("book:1", "Proakis. Digital Signal Processing.", rag.REFERENCE, "book.txt", course="XX101"), 0.9),
    ]
    fake = Fake([
        {"required_ids": ["99"], "recommended_ids": []},
        {"required_ids": ["0"], "recommended_ids": ["[book:1]"]},
    ])
    req, rec, notes = generate.stage_refs(INFO, "tín hiệu", cands, fake, max_retry=3)
    assert "['book:0', 'book:1']" in fake.prompts[1]
    assert req[0].source_id == "book:0"
    assert rec[0].source_id == "book:1"
    assert notes == []


def test_generate_prioritizes_own_toc_and_uses_prompt_chapters():
    r = Retriever([
        Chunk("toc_xx:0", "Mục lục đầy đủ: Tham lam, Chia để trị, Quy hoạch động", "toc", "toc.txt", course="XX101"),
        Chunk("toc_other:0", "Mục lục môn khác: Mạng TCP/IP", "toc", "toc.txt", course="OTHER"),
        Chunk("book_xx:0", "Nội dung chi tiết ngăn xếp hàng đợi", rag.GENERAL, "book.pdf", course="XX101"),
    ])
    fake = Fake([GOOD_CLO, CH, AS_OK])
    generate.generate_syllabus(INFO, PLOS, 4, "thuật toán", retriever=r, llm=fake)
    assert "[toc_xx:0]" in fake.prompts[0] and "[toc_xx:0]" in fake.prompts[1]
    assert "[toc_other:0]" not in fake.prompts[0] and "[toc_other:0]" not in fake.prompts[1]
    assert "5-7 mục" in fake.prompts[1]


def test_parse_model_handles_latex_invalid_escapes_and_stray_braces():
    raw = (
        'Ghi chú {nháp} trước JSON:\n'
        '{"chapters": [{"number": 1, "title": {"vi": "Biến đổi \\omega", "en": "Transform \\omega"}, '
        '"topics": [{"vi": "Tổng \\sum_{n} x[n] và \\pi", "en": "Sum \\sum x[n] and \\"quoted\\""}], '
        '"clo_codes": ["CLO1"], "activities": {"vi": "Giảng\\nbài", "en": "Lecture"}, "sources": []}]}'
        '\nKết thúc {extra}'
    )
    parsed = generate.parse_model(raw, generate.StageChapters)
    assert len(parsed.chapters) == 1
    assert "\\omega" in parsed.chapters[0].title.vi
    assert "\\sum" in parsed.chapters[0].topics[0].vi
    assert '"quoted"' in parsed.chapters[0].topics[0].en
    assert "\n" in parsed.chapters[0].activities.vi


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-v"]))
