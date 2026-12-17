"""Kiểm thử REST API (FastAPI) và lớp dịch vụ cho Syllabus-Gen Studio."""
from __future__ import annotations

import io
import json
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

import src.gen_exam as gen_exam
import src.web_app as web_app
import src.web_service as web_service
from src.schema import (
    AssessmentComponent,
    Bi,
    BlueprintCell,
    Chapter,
    CLO,
    CourseInfo,
    Reference,
    Syllabus,
)
from src.web_service import SyllabusWebService

ROOT = Path(__file__).resolve().parents[1]


def _make_blank_pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _sample_config(code: str = "CS101") -> dict:
    return {
        "info": {
            "title": {"vi": "Nhập môn Khoa học máy tính", "en": "Intro to Computer Science"},
            "code": code,
            "credits": 3.0,
            "ects": 4.5,
            "workload": {
                "lecture_periods": 30,
                "exercise_periods": 15,
                "lab_periods": 0,
                "self_study_periods": 90,
            },
            "teaching_methods": [{"vi": "Giảng dạy trực tiếp", "en": "Offline"}],
            "relation_to_curriculum": {"vi": "Bắt buộc", "en": "Mandatory course"},
            "prerequisites": [],
            "language_of_instruction": "Tiếng Việt",
            "semester": 1,
            "lecturers": ["Nguyễn Văn A"],
            "max_group_size": 60,
        },
        "plos": ["PLO 01", "PLO 02"],
        "num_chapters": 2,
        "hint": "Cơ bản về lập trình và thuật toán",
        "assessments": [
            {
                "name": {"vi": "Giữa kỳ", "en": "Midterm"},
                "weight": 40.0,
                "timing": {"vi": "Tuần 8", "en": "Week 8"},
                "methods": [{"vi": "Trắc nghiệm", "en": "Quiz"}],
            },
            {
                "name": {"vi": "Cuối kỳ", "en": "Final"},
                "weight": 60.0,
                "timing": {"vi": "Tuần 17", "en": "Week 17"},
                "methods": [{"vi": "Kiểm tra viết", "en": "Written test"}],
            },
        ],
        "constraints": {
            "clo_min": 2,
            "clo_max": 4,
            "top_level_min": 3,
            "max_all_clo_chapter_ratio": 0.5,
        },
    }


def _sample_syllabus(code: str = "CS101") -> Syllabus:
    cfg = _sample_config(code)
    info = CourseInfo(**cfg["info"])
    return Syllabus(
        info=info,
        description=Bi(vi="Mô tả môn học", en="Course description"),
        clos=[
            CLO(
                code="CLO1",
                description=Bi(vi="Giải thích các khái niệm cơ bản", en="Explain basic concepts"),
                linked_plos=["PLO 01"],
                level="I",
                knowledge_type="conceptual",
                bloom_level="understand",
            ),
            CLO(
                code="CLO2",
                description=Bi(vi="Phân tích thuật toán cơ bản", en="Analyze basic algorithms"),
                linked_plos=["PLO 02"],
                level="R",
                knowledge_type="procedural",
                bloom_level="analyze",
            ),
        ],
        assessments=[
            AssessmentComponent(
                name=Bi(vi="Giữa kỳ", en="Midterm"),
                weight=40.0,
                timing=Bi(vi="Tuần 8", en="Week 8"),
            ),
            AssessmentComponent(
                name=Bi(vi="Cuối kỳ", en="Final"),
                weight=60.0,
                timing=Bi(vi="Tuần 17", en="Week 17"),
            ),
        ],
        blueprint=[
            BlueprintCell(
                component="Giữa kỳ",
                clo_code="CLO1",
                methods=[Bi(vi="Trắc nghiệm", en="Quiz")],
            ),
            BlueprintCell(
                component="Cuối kỳ",
                clo_code="CLO2",
                methods=[Bi(vi="Kiểm tra viết", en="Written test")],
            ),
        ],
        chapters=[
            Chapter(
                number=1,
                title=Bi(vi="Giới thiệu", en="Introduction"),
                topics=[Bi(vi="Khái niệm", en="Concepts")],
                clo_codes=["CLO1"],
                activities=Bi(vi="Giảng bài", en="Lecture"),
                sources=[],
            ),
            Chapter(
                number=2,
                title=Bi(vi="Thuật toán", en="Algorithms"),
                topics=[Bi(vi="Độ phức tạp", en="Complexity")],
                clo_codes=["CLO2"],
                activities=Bi(vi="Bài tập", en="Exercise"),
                sources=[],
            ),
        ],
        required_readings=[
            Reference(citation="Cormen, Introduction to Algorithms, MIT Press, 2022.", source_id="references:0")
        ],
        recommended_readings=[],
        notes=[],
    )


def _sample_exam(code: str = "CS101") -> gen_exam.ExamPack:
    return gen_exam.ExamPack(
        course_code=code,
        course_title="Nhập môn Khoa học máy tính",
        quiz_component="Giữa kỳ",
        written_component="Cuối kỳ",
        quiz=[
            gen_exam.QuizQuestion(
                number=1,
                chapter=1,
                clo_code="CLO1",
                bloom_level="understand",
                question_type="theory",
                question="Độ phức tạp của tìm kiếm nhị phân trên std::vector<int> đã sắp xếp?",
                options=["O(1)", "O(log n)", "O(n)", "O(n^2)"],
                answer="B",
                explanation="Tìm kiếm nhị phân chia đôi mảng ở mỗi bước.",
                sources=[],
            )
        ],
        written=[
            gen_exam.WrittenQuestion(
                number=1,
                chapter=2,
                clo_code="CLO2",
                bloom_level="analyze",
                question_type="applied",
                points=5.0,
                question="Phân tích thuật toán sắp xếp chọn.",
                sample_answer="Hai vòng lặp lồng nhau cho độ phức tạp O(n^2).",
                rubric_points=["Nêu đúng ý tưởng (2đ)", "Đánh giá đúng O(n^2) (3đ)"],
                sources=[],
            )
        ],
    )


@pytest.fixture()
def web_env(tmp_path: Path):
    (tmp_path / "inputs").mkdir()
    (tmp_path / "corpus").mkdir()
    (tmp_path / "outputs").mkdir()
    (tmp_path / "eval" / "samples").mkdir(parents=True)
    (tmp_path / "templates").mkdir()
    shutil.copy2(ROOT / "inputs" / "template_input.json", tmp_path / "inputs" / "template_input.json")
    tpl_docx = ROOT / "templates" / "syllabus_template.docx"
    if tpl_docx.is_file():
        shutil.copy2(tpl_docx, tmp_path / "templates" / "syllabus_template.docx")

    service = SyllabusWebService(tmp_path)
    app = web_app.create_app(service)
    client = TestClient(app)
    yield client, tmp_path, service


def _wait_job(client: TestClient, job_id: str, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = client.get(f"/api/jobs/{job_id}")
        assert resp.status_code == 200
        job = resp.json()
        if job["status"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError(f"Job {job_id} timed out")


def test_index_docs_status_and_template(web_env, monkeypatch):
    client, _, _ = web_env
    monkeypatch.setenv("LLM_API_KEY", "super-secret-value-123")
    monkeypatch.setenv("LLM_MODEL", "gemini-test")

    r_html = client.get("/")
    assert r_html.status_code == 200
    assert "Syllabus-Gen Studio" in r_html.text

    r_docs = client.get("/docs")
    assert r_docs.status_code == 200
    r_openapi = client.get("/openapi.json")
    assert r_openapi.status_code == 200
    paths = r_openapi.json()["paths"]
    assert "/api/courses/{code}/generate" in paths
    assert "/api/courses/{code}/exam" in paths

    r_status = client.get("/api/status")
    assert r_status.status_code == 200
    data = r_status.json()
    assert data["has_llm_key"] is True
    assert data["llm_model"] == "gemini-test"
    assert "super-secret-value-123" not in r_status.text

    r_tpl = client.get("/api/courses/template")
    assert r_tpl.status_code == 200
    tpl = r_tpl.json()
    assert "info" in tpl and "assessments" in tpl


def test_config_validation_and_corpus_upload(web_env):
    client, root, _ = web_env

    # Invalid course code
    r_bad_code = client.post("/api/courses/bad$code/config", json=_sample_config("CS101"))
    assert r_bad_code.status_code == 400

    # Invalid weights sum != 100
    bad_cfg = _sample_config("CS101")
    bad_cfg["assessments"][0]["weight"] = 10.0
    r_bad_w = client.post("/api/courses/CS101/config", json=bad_cfg)
    assert r_bad_w.status_code == 400
    assert "100%" in r_bad_w.json()["error"]

    # Valid config save
    r_ok = client.post("/api/courses/CS101/config", json=_sample_config("CS101"))
    assert r_ok.status_code == 200
    assert (root / "inputs" / "CS101.json").is_file()

    # Non-PDF upload rejected
    r_bad_file = client.post(
        "/api/courses/CS101/corpus/pdf",
        files={"file": ("notes.txt", b"not a pdf", "text/plain")},
    )
    assert r_bad_file.status_code == 400

    # Valid PDF upload
    pdf_bytes = _make_blank_pdf_bytes()
    r_pdf = client.post(
        "/api/courses/CS101/corpus/pdf",
        files={"file": ("Bai giang (ch1).pdf", pdf_bytes, "application/pdf")},
    )
    assert r_pdf.status_code == 200
    assert r_pdf.headers.get("cache-control") == "no-store"
    pdf_payload = r_pdf.json()
    assert pdf_payload["report"]["num_pages"] == 1
    assert [b["filename"] for b in pdf_payload["books"]] == ["Bai giang (ch1).pdf"]
    assert (root / "corpus" / "CS101" / "books" / "Bai giang (ch1).pdf").is_file()

    # Save references
    r_refs = client.post(
        "/api/courses/CS101/corpus/refs",
        json={"text": "Cormen, Introduction to Algorithms, MIT Press, 2022."},
    )
    assert r_refs.status_code == 200
    assert r_refs.json()["ref_count"] == 1

    # Bundle reflects uploaded PDF and refs
    r_bundle = client.get("/api/courses/CS101")
    assert r_bundle.status_code == 200
    assert r_bundle.headers.get("cache-control") == "no-store"
    bundle = r_bundle.json()
    assert len(bundle["corpus"]["books"]) == 1
    assert bundle["corpus"]["ref_count"] == 1

    # Delete PDF
    r_del = client.delete("/api/courses/CS101/corpus/pdf/Bai%20giang%20(ch1).pdf")
    assert r_del.status_code == 200
    assert r_del.json()["books"] == []
    assert not (root / "corpus" / "CS101" / "books" / "Bai giang (ch1).pdf").exists()


def test_generate_evaluate_exam_and_download_jobs(web_env, monkeypatch):
    client, root, _ = web_env

    assert client.post("/api/courses/CS101/config", json=_sample_config("CS101")).status_code == 200
    assert client.post(
        "/api/courses/CS101/corpus/refs",
        json={"text": "Cormen, Introduction to Algorithms, MIT Press, 2022."},
    ).status_code == 200

    monkeypatch.setattr(web_service.generate, "generate_syllabus", lambda *a, **kw: _sample_syllabus("CS101"))
    monkeypatch.setattr(web_service.gen_exam, "generate_exam", lambda *a, **kw: _sample_exam("CS101"))

    # 1. Generate syllabus + docx + rubric
    r_gen = client.post(
        "/api/courses/CS101/generate",
        json={"no_dense": True, "run_evaluate": True, "use_judge": False},
    )
    assert r_gen.status_code == 202
    job = _wait_job(client, r_gen.json()["job"]["id"])
    assert job["status"] == "done", job
    assert not any("Render Word lỗi" in m for m in job["logs"]), job["logs"]
    assert (root / "outputs" / "CS101" / "CS101.json").is_file()
    assert (root / "outputs" / "CS101" / "CS101.docx").is_file()
    assert (root / "outputs" / "CS101" / "CS101.report.json").is_file()

    # 2. Re-evaluate deterministic
    r_eval = client.post("/api/courses/CS101/evaluate", json={"use_judge": False})
    assert r_eval.status_code == 202
    eval_job = _wait_job(client, r_eval.json()["job"]["id"])
    assert eval_job["status"] == "done", eval_job
    assert eval_job["result"]["report"]["passed"] is True

    # 3. Generate exam
    r_exam = client.post(
        "/api/courses/CS101/exam",
        json={"n_quiz": 1, "n_written": 1, "no_dense": True},
    )
    assert r_exam.status_code == 202
    exam_job = _wait_job(client, r_exam.json()["job"]["id"])
    assert exam_job["status"] == "done", exam_job
    assert (root / "outputs" / "CS101" / "CS101_exam.json").is_file()
    assert (root / "outputs" / "CS101" / "CS101_quiz.docx").is_file()
    assert (root / "outputs" / "CS101" / "CS101_written.docx").is_file()

    # 4. Downloads work & path traversal is blocked
    r_dl = client.get("/api/courses/CS101/download/CS101_quiz.docx")
    assert r_dl.status_code == 200
    assert len(r_dl.content) > 100
    assert "attachment;" in r_dl.headers.get("content-disposition", "").lower()
    assert r_dl.headers.get("cache-control") == "no-store"

    r_bundle_after = client.get("/api/courses/CS101")
    assert r_bundle_after.status_code == 200
    b_data = r_bundle_after.json()
    assert "latest_report_kind" in b_data
    assert all("mtime" in d for d in b_data["downloads"])

    r_bad_dl = client.get("/api/courses/CS101/download/..%2F..%2F.env")
    assert r_bad_dl.status_code in (400, 404)


def test_prepare_retriever_falls_back_to_bm25_on_embed_connection_error(tmp_path: Path, monkeypatch):
    (tmp_path / "corpus" / "CS101" / "ref").mkdir(parents=True)
    (tmp_path / "corpus" / "CS101" / "ref" / "book.txt").write_text("Intro Algorithms", encoding="utf-8")
    svc = SyllabusWebService(tmp_path)

    def _broken_embed(_texts):
        raise ConnectionError("Connection error.")

    fake_retr = web_service.rag.Retriever(
        web_service.rag.load_corpus(tmp_path / "corpus"),
        embed_fn=_broken_embed,
    )
    monkeypatch.setattr(web_service.rag, "build_retriever", lambda *a, **kw: fake_retr)
    monkeypatch.setenv("LLM_EMBED_BASE_URL", "http://localhost:11434/v1")

    logs: list[str] = []
    retr = svc._prepare_retriever(use_dense=True, emit=logs.append)
    assert retr is not None
    assert retr.embed_fn is None
    assert len(retr.chunks) == 1
    assert any("BM25-only" in m and "11434" in m for m in logs)


def test_format_exception_includes_url_and_hint():
    class _Req:
        url = "http://localhost:11434/v1/embeddings"

    class _FakeApiConnErr(Exception):
        def __init__(self) -> None:
            super().__init__("Connection error.")
            self.request = _Req()

    err = _FakeApiConnErr()
    err.__cause__ = OSError("ConnectError: WinError 10061")
    formatted = web_service._format_exception(err)
    assert "http://localhost:11434/v1/embeddings" in formatted
    assert "WinError 10061" in formatted
    assert "Ollama" in formatted


def test_evaluate_with_mismatched_sample_adds_warning(web_env):
    client, root, _ = web_env
    assert client.post("/api/courses/CS101/config", json=_sample_config("CS101")).status_code == 200

    out_dir = root / "outputs" / "CS101"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "CS101.json").write_text(_sample_syllabus("CS101").model_dump_json(indent=2), encoding="utf-8")

    sample_other = _sample_syllabus("OTHER999")
    (root / "eval" / "samples" / "OTHER999_mau.json").write_text(
        sample_other.model_dump_json(indent=2), encoding="utf-8"
    )

    r_eval = client.post(
        "/api/courses/CS101/evaluate",
        json={"use_judge": False, "sample_name": "OTHER999_mau.json"},
    )
    assert r_eval.status_code == 202
    job = _wait_job(client, r_eval.json()["job"]["id"])
    assert job["status"] == "done", job
    rep = job["result"]["report"]
    assert "OTHER999" in rep["sample_warning"]
    assert "CS101" in rep["sample_warning"]
    assert any("[Cảnh báo]" in m and "OTHER999" in m for m in job["logs"])


def test_moodle_xml_export_and_download_endpoint(web_env):
    client, root, _ = web_env
    assert client.post("/api/courses/CS101/config", json=_sample_config("CS101")).status_code == 200

    out_dir = root / "outputs" / "CS101"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "CS101.json").write_text(_sample_syllabus("CS101").model_dump_json(indent=2), encoding="utf-8")
    (out_dir / "CS101_exam.json").write_text(_sample_exam("CS101").model_dump_json(indent=2), encoding="utf-8")

    r_xml = client.post("/api/courses/CS101/moodle/xml")
    assert r_xml.status_code == 200
    assert r_xml.json()["filename"] == "CS101_moodle_questions.xml"
    assert (out_dir / "CS101_moodle_questions.xml").is_file()
    assert client.get("/api/courses/CS101/download/CS101_moodle_questions.xml").status_code == 200


def test_shared_corpus_endpoints(web_env):
    client, root, _ = web_env

    r_init = client.get("/api/corpus/shared")
    assert r_init.status_code == 200
    assert r_init.json()["plo_file"] == "plo_ctdt.txt"
    assert r_init.json()["reg_file"] == "quy_che.txt"
    assert r_init.json()["plo_text"] == ""

    r_save = client.post(
        "/api/corpus/shared",
        json={"plo_text": "PLO 01: Toán & KHTN", "reg_text": "Quy chế HUST 2026"},
    )
    assert r_save.status_code == 200
    saved = r_save.json()
    assert saved["plo_text"] == "PLO 01: Toán & KHTN"
    assert saved["reg_text"] == "Quy chế HUST 2026"
    assert (root / "corpus" / "_shared" / "plo" / "plo_ctdt.txt").read_text(encoding="utf-8").strip() == "PLO 01: Toán & KHTN"
    assert (root / "corpus" / "_shared" / "reg" / "quy_che.txt").read_text(encoding="utf-8").strip() == "Quy chế HUST 2026"



