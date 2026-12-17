"""REST API & Web Server (FastAPI + Uvicorn) cho Syllabus-Gen Studio.

Chạy:
    python src/web_app.py
    uvicorn web_app:app --app-dir src --reload
"""
from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path
from typing import Any, Literal

import uvicorn
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from web_service import SyllabusWebService  # noqa: E402

_STATIC_DIR = _SRC_DIR / "web"
_MAX_UPLOAD_BYTES = 60 * 1024 * 1024  # 60 MB


# --- Pydantic Request Schemas (hiển thị mẫu trực tiếp trên Swagger /docs) -----
class RefsRequest(BaseModel):
    text: str = Field(default="", description="Mỗi dòng một tài liệu tham khảo")


class SharedCorpusRequest(BaseModel):
    plo_text: str = Field(default="", description="Nội dung chuẩn PLO CTĐT (corpus/_shared/plo/)")
    reg_text: str = Field(default="", description="Nội dung quy chế chung (corpus/_shared/reg/)")


class GenerateRequest(BaseModel):
    use_pdf_chapters: bool = False
    no_dense: bool = False
    run_evaluate: bool = True
    use_judge: bool = False
    sample_name: str | None = None
    allow_self: bool = False


class EvaluateRequest(BaseModel):
    use_judge: bool = False
    sample_name: str | None = None


class ExamRequest(BaseModel):
    n_quiz: int = Field(default=50, ge=0, le=200)
    n_written: int = Field(default=10, ge=0, le=50)
    batch_size: int = Field(default=15, ge=1, le=30)
    style: Literal["auto", "math", "code", "design"] = "auto"
    focus: str = ""
    quiz_applied_ratio: float = Field(default=0.5, ge=0.0, le=1.0)
    written_applied_ratio: float = Field(default=0.8, ge=0.0, le=1.0)
    no_dense: bool = False


async def _read_upload_limited(file: UploadFile) -> bytes:
    data = await file.read()
    if len(data) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Kích thước file vượt quá giới hạn 60 MB.")
    return data


def create_app(service: SyllabusWebService | None = None) -> FastAPI:
    """Tạo ứng dụng FastAPI gắn với SyllabusWebService."""
    svc = service or SyllabusWebService()

    api = FastAPI(
        title="Syllabus-Gen Studio API",
        description="REST API sinh đề cương song ngữ (RAG + Bloom + Rubric) và ngân hàng câu hỏi Quiz / Tự luận.",
        version="1.0.0",
    )

    if _STATIC_DIR.is_dir():
        api.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

    @api.middleware("http")
    async def _cache_headers(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif path == "/" or path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @api.exception_handler(ValueError)
    async def _value_error_handler(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error": str(exc), "detail": str(exc)})

    @api.exception_handler(FileNotFoundError)
    async def _not_found_handler(_: Request, exc: FileNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"error": str(exc), "detail": str(exc)})

    @api.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        return FileResponse(_STATIC_DIR / "index.html")

    # --- 1. Hệ thống ----------------------------------------------------------
    @api.get("/api/status", tags=["1. Hệ thống"], summary="Kiểm tra cấu hình LLM / Judge / Embedding")
    def get_status() -> dict[str, Any]:
        return svc.get_env_status()

    # --- 2. Học phần & Cấu hình ----------------------------------------------
    @api.get("/api/courses", tags=["2. Học phần & Cấu hình"], summary="Danh sách các học phần")
    def list_courses() -> dict[str, Any]:
        return {"courses": svc.list_courses()}

    @api.get("/api/courses/template", tags=["2. Học phần & Cấu hình"], summary="Lấy mẫu cấu hình chuẩn")
    def get_template() -> dict[str, Any]:
        return svc.get_template_config()

    @api.get("/api/courses/{code}", tags=["2. Học phần & Cấu hình"], summary="Chi tiết học phần (config, corpus, đề cương, đề thi)")
    def get_course(code: str) -> dict[str, Any]:
        return svc.get_course_bundle(code)

    @api.post("/api/courses/{code}/config", tags=["2. Học phần & Cấu hình"], summary="Lưu cấu hình inputs/<MÃ>.json")
    def save_config(code: str, body: dict[str, Any]) -> dict[str, Any]:
        saved = svc.save_course_config(code, body)
        return {"code": saved["info"]["code"], "config": saved}

    # --- 3. Corpus (PDF & Tài liệu) ------------------------------------------
    @api.post("/api/courses/{code}/corpus/pdf", tags=["3. Corpus (PDF & Tài liệu)"], summary="Upload PDF giáo trình vào corpus")
    async def upload_pdf(code: str, file: UploadFile = File(...)) -> dict[str, Any]:
        data = await _read_upload_limited(file)
        return await run_in_threadpool(svc.save_corpus_pdf, code, file.filename or "", data)

    @api.delete("/api/courses/{code}/corpus/pdf/{filename}", tags=["3. Corpus (PDF & Tài liệu)"], summary="Xóa file PDF khỏi corpus")
    def delete_pdf(code: str, filename: str) -> dict[str, Any]:
        books = svc.delete_corpus_pdf(code, filename)
        return {"deleted": filename, "books": books}

    @api.post("/api/courses/{code}/corpus/refs", tags=["3. Corpus (PDF & Tài liệu)"], summary="Lưu danh mục tài liệu tham khảo")
    def save_refs(code: str, body: RefsRequest) -> dict[str, Any]:
        return svc.save_corpus_refs(code, body.text)

    @api.get("/api/corpus/shared", tags=["3. Corpus (PDF & Tài liệu)"], summary="Đọc tài liệu dùng chung (_shared)")
    def get_shared_corpus() -> dict[str, Any]:
        return svc.get_shared_corpus()

    @api.post("/api/corpus/shared", tags=["3. Corpus (PDF & Tài liệu)"], summary="Lưu tài liệu dùng chung (_shared)")
    def save_shared_corpus(body: SharedCorpusRequest) -> dict[str, Any]:
        return svc.save_shared_corpus(body.plo_text, body.reg_text)

    @api.post("/api/samples", tags=["3. Corpus (PDF & Tài liệu)"], summary="Upload đề cương mẫu (.docx)")
    async def upload_sample(file: UploadFile = File(...)) -> dict[str, Any]:
        data = await _read_upload_limited(file)
        return await run_in_threadpool(svc.save_sample_docx, file.filename or "", data)

    # --- 4. Đề cương & Đánh giá ----------------------------------------------
    @api.post("/api/courses/{code}/generate", status_code=202, tags=["4. Đề cương & Đánh giá"], summary="Chạy job nền sinh đề cương + Word + Rubric")
    def generate_course_syllabus(code: str, body: GenerateRequest | None = None) -> dict[str, Any]:
        opts = (body or GenerateRequest()).model_dump()
        return {"job": svc.start_generate_job(code, opts)}

    @api.post("/api/courses/{code}/evaluate", status_code=202, tags=["4. Đề cương & Đánh giá"], summary="Chạy job nền chấm Rubric / LLM-Judge")
    def evaluate_course_syllabus(code: str, body: EvaluateRequest | None = None) -> dict[str, Any]:
        opts = (body or EvaluateRequest()).model_dump()
        return {"job": svc.start_evaluate_job(code, opts)}

    # --- 5. Đề thi (Quiz & Tự luận) ------------------------------------------
    @api.post("/api/courses/{code}/exam", status_code=202, tags=["5. Đề thi (Quiz & Tự luận)"], summary="Chạy job nền sinh Quiz & Tự luận")
    def generate_course_exam(code: str, body: ExamRequest | None = None) -> dict[str, Any]:
        opts = (body or ExamRequest()).model_dump()
        return {"job": svc.start_exam_job(code, opts)}

    # --- 6. Tác vụ nền & Tải file --------------------------------------------
    @api.get("/api/jobs/{job_id}", tags=["6. Tác vụ nền & Tải file"], summary="Xem trạng thái & log tác vụ nền")
    def get_job(job_id: str) -> dict[str, Any]:
        job = svc.jobs.get(job_id)
        if job is None:
            raise FileNotFoundError(f"Không tìm thấy job '{job_id}'.")
        return job

    @api.get("/api/courses/{code}/download/{filename}", tags=["6. Tác vụ nền & Tải file"], summary="Tải file kết quả (.docx / .json / .xml)")
    def download_file(code: str, filename: str) -> FileResponse:
        target = svc.resolve_download_path(code, filename)
        return FileResponse(
            path=target,
            filename=target.name,
            headers={"Cache-Control": "no-store"},
        )

    # --- 7. Moodle LMS (Moodle XML) ------------------------------------------
    @api.post("/api/courses/{code}/moodle/xml", tags=["7. Moodle LMS"], summary="Xuất Ngân hàng câu hỏi Moodle XML")
    def export_moodle_xml(code: str) -> dict[str, Any]:
        return svc.export_moodle_xml(code)

    return api


app = create_app()


def main() -> None:
    ap = argparse.ArgumentParser(description="Chạy Syllabus-Gen Studio (FastAPI + Uvicorn).")
    ap.add_argument("--host", default="127.0.0.1", help="Địa chỉ bind (mặc định 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8000, help="Cổng HTTP (mặc định 8000)")
    ap.add_argument("--no-browser", action="store_true", help="Không tự mở trình duyệt")
    args = ap.parse_args()

    url = f"http://{args.host}:{args.port}/"
    print(f"Web UI:           {url}", flush=True)
    print(f"Swagger REST API: {url}docs", flush=True)
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
