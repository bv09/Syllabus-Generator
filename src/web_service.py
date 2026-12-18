"""Lớp dịch vụ nghiệp vụ và quản lý tác vụ nền cho Web UI Syllabus-Gen Studio."""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import ValidationError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

import eval_with_sample  # noqa: E402
import evaluate  # noqa: E402
import gen_exam  # noqa: E402
import generate  # noqa: E402
import ingest_docx  # noqa: E402
import moodle_export  # noqa: E402
import pdf_ingest  # noqa: E402
import rag  # noqa: E402
from rubric import Constraints  # noqa: E402
from schema import CourseInfo, Syllabus  # noqa: E402

_COURSE_CODE_RE = re.compile(r"^[A-Z0-9_-]{2,20}$")
_PIPELINE_LOGGERS = ("generate", "gen_exam", "rag", "pdf_ingest")


def validate_course_code(code: str) -> str:
    """Chuẩn hóa và kiểm tra mã học phần để chống path traversal."""
    cleaned = (code or "").strip().upper()
    if not _COURSE_CODE_RE.fullmatch(cleaned):
        raise ValueError(
            "Mã học phần không hợp lệ (chỉ gồm chữ cái, số, '-' hoặc '_', dài 2–20 ký tự)."
        )
    return cleaned


def safe_filename(name: str, allowed_exts: tuple[str, ...]) -> str:
    """Chuẩn hóa tên file upload/download và kiểm tra phần mở rộng hợp lệ."""
    raw = (name or "").replace("\\", "/").strip()
    base = Path(raw).name.strip()
    if not base or base in {".", ".."} or "/" in base or "\\" in base:
        raise ValueError("Tên file không hợp lệ.")
    if allowed_exts and Path(base).suffix.lower() not in allowed_exts:
        exts = ", ".join(allowed_exts)
        raise ValueError(f"Định dạng file không được hỗ trợ (yêu cầu: {exts}).")
    return base


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _count_ref_lines(ref_dir: Path) -> int:
    if not ref_dir.is_dir():
        return 0
    count = 0
    for p in sorted(ref_dir.glob("*.txt")):
        lines = [
            ln.strip()
            for ln in p.read_text(encoding="utf-8", errors="replace").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")
        ]
        count += len(lines)
    return count


def _format_exception(exc: Exception) -> str:
    """Hiển thị thông báo lỗi kèm URL đích, nguyên nhân gốc và gợi ý khắc phục."""
    msg = str(exc) or type(exc).__name__
    req_url = getattr(getattr(exc, "request", None), "url", None)
    cause = getattr(exc, "__cause__", None)
    parts = [msg]
    if req_url:
        parts.append(f"(URL: {req_url})")
    if cause and str(cause) and str(cause) not in msg:
        parts.append(f"— Chi tiết: {cause}")
    full = " ".join(parts)
    lower = full.lower()
    if "connection" in lower or isinstance(exc, ConnectionError) or "connect" in type(cause).__name__.lower():
        if "11434" in lower or "localhost" in lower or "127.0.0.1" in lower:
            full += " | Gợi ý: Kiểm tra Ollama đã chạy chưa hoặc bật tùy chọn 'Chỉ dùng BM25'."
        else:
            full += " | Gợi ý: Kiểm tra kết nối mạng, LLM_BASE_URL/API key trong .env hoặc chạy 'python check_models.py'."
    return full


class _ThreadLogHandler(logging.Handler):
    """Chuyển bản ghi logging của riêng một worker thread vào hàng đợi log của job."""

    def __init__(self, thread_id: int, emit_fn):
        super().__init__(level=logging.INFO)
        self._thread_id = thread_id
        self._emit_fn = emit_fn

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self._thread_id:
            return
        try:
            msg = self.format(record)
        except Exception:  # noqa: BLE001
            msg = record.getMessage()
        if msg:
            self._emit_fn(msg)


class JobManager:
    """Quản lý tác vụ nền (sinh đề cương, đánh giá, sinh đề thi) an toàn đa luồng."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}

    def create(self, kind: str, course_code: str) -> dict[str, Any]:
        job_id = uuid.uuid4().hex[:12]
        job = {
            "id": job_id,
            "kind": kind,
            "course_code": course_code,
            "status": "running",
            "logs": [],
            "result": None,
            "error": None,
            "started_at": time.time(),
            "finished_at": None,
        }
        with self._lock:
            self._jobs[job_id] = job
            return self._snapshot(job)

    def append_log(self, job_id: str, msg: str) -> None:
        text = str(msg).strip()
        if not text:
            return
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job["logs"].append(text)

    def complete(self, job_id: str, result: dict[str, Any]) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job["status"] = "done"
                job["result"] = result
                job["finished_at"] = time.time()

    def fail(self, job_id: str, error: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job["status"] = "error"
                job["error"] = error
                job["finished_at"] = time.time()

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return self._snapshot(job) if job is not None else None

    @staticmethod
    def _snapshot(job: dict[str, Any]) -> dict[str, Any]:
        return {
            **job,
            "logs": list(job["logs"]),
        }


class SyllabusWebService:
    """Facade phục vụ HTTP API cho toàn bộ quy trình sinh đề cương, chấm điểm và sinh đề thi."""

    def __init__(self, root_dir: str | Path | None = None) -> None:
        self.root_dir = Path(root_dir).resolve() if root_dir else Path(__file__).resolve().parents[1]
        self.inputs_dir = self.root_dir / "inputs"
        self.corpus_dir = self.root_dir / "corpus"
        self.outputs_dir = self.root_dir / "outputs"
        self.samples_dir = self.root_dir / "eval" / "samples"
        self.templates_dir = self.root_dir / "templates"
        self.jobs = JobManager()

    def get_env_status(self) -> dict[str, Any]:
        """Đọc trạng thái cấu hình từ .env/môi trường, tuyệt đối không trả API key."""
        load_dotenv(self.root_dir / ".env", override=False)
        llm_key = bool(os.getenv("LLM_API_KEY"))
        llm_model = os.getenv("LLM_MODEL") or ""
        judge_key = bool(os.getenv("LLM_JUDGE_API_KEY")) or llm_key
        judge_model = os.getenv("LLM_JUDGE_MODEL") or llm_model
        embed_model = os.getenv("LLM_EMBED_MODEL") or ""
        embed_url = os.getenv("LLM_EMBED_BASE_URL") or ""
        return {
            "llm_model": llm_model,
            "llm_base_url": os.getenv("LLM_BASE_URL") or "",
            "has_llm_key": llm_key,
            "judge_model": judge_model,
            "judge_base_url": os.getenv("LLM_JUDGE_BASE_URL") or os.getenv("LLM_BASE_URL") or "",
            "has_judge_key": judge_key,
            "embed_model": embed_model,
            "embed_base_url": embed_url,
            "has_embed": bool(embed_model and (llm_key or embed_url)),
        }

    def get_template_config(self) -> dict[str, Any]:
        tpl_path = self.inputs_dir / "template_input.json"
        data = _read_json(tpl_path)
        if data is None:
            raise FileNotFoundError("Không tìm thấy inputs/template_input.json")
        return data

    def list_courses(self) -> list[dict[str, Any]]:
        """Tổng hợp danh sách học phần từ inputs/, corpus/ và outputs/."""
        codes: set[str] = set()
        if self.inputs_dir.is_dir():
            for p in self.inputs_dir.glob("*.json"):
                if p.name == "template_input.json":
                    continue
                try:
                    codes.add(validate_course_code(p.stem))
                except ValueError:
                    pass
        for folder in (self.corpus_dir, self.outputs_dir):
            if folder.is_dir():
                for p in folder.iterdir():
                    if p.is_dir() and not p.name.startswith(("_", ".")):
                        try:
                            codes.add(validate_course_code(p.name))
                        except ValueError:
                            pass

        items: list[dict[str, Any]] = []
        for code in sorted(codes):
            cfg = _read_json(self.inputs_dir / f"{code}.json")
            out_dir = self.outputs_dir / code
            syl = _read_json(out_dir / f"{code}.json")
            rep_path = out_dir / f"{code}.report.json"
            sample_rep_path = out_dir / f"{code}.sample_judge.report.json"
            if rep_path.is_file() and sample_rep_path.is_file():
                chosen = sample_rep_path if sample_rep_path.stat().st_mtime > rep_path.stat().st_mtime else rep_path
                rep = _read_json(chosen)
            else:
                rep = _read_json(rep_path) or _read_json(sample_rep_path)
            exam = _read_json(out_dir / f"{code}_exam.json")
            books_dir = self.corpus_dir / code / "books"
            ref_dir = self.corpus_dir / code / "ref"

            title_src = (cfg or {}).get("info", {}).get("title") or (syl or {}).get("info", {}).get("title") or {}
            items.append({
                "code": code,
                "title_vi": title_src.get("vi", ""),
                "title_en": title_src.get("en", ""),
                "has_config": cfg is not None,
                "pdf_count": len(list(books_dir.glob("*.pdf"))) if books_dir.is_dir() else 0,
                "ref_count": _count_ref_lines(ref_dir),
                "has_syllabus": syl is not None,
                "has_docx": (out_dir / f"{code}.docx").is_file(),
                "rubric_score": rep.get("total") if rep else None,
                "rubric_passed": rep.get("passed") if rep else None,
                "quiz_count": len(exam.get("quiz", [])) if exam else 0,
                "written_count": len(exam.get("written", [])) if exam else 0,
            })
        return items

    def _list_corpus_books(self, code: str) -> list[dict[str, Any]]:
        books_dir = self.corpus_dir / code / "books"
        if not books_dir.is_dir():
            return []
        return [
            {"filename": p.name, "size_bytes": p.stat().st_size}
            for p in sorted(books_dir.glob("*.pdf"), key=lambda x: x.name.lower())
        ]

    @staticmethod
    def _quick_analyze_pdf(
        path: Path, sample_limit: int = 20
    ) -> tuple[pdf_ingest.PdfReport, list[pdf_ingest.ChapterSuggestion]]:
        """Phân tích nhanh PDF khi upload (lấy mẫu trang tránh nghẽn với PDF dày & đóng handle ngay)."""
        report = pdf_ingest.PdfReport(filename=path.name, num_pages=0, is_scan=False, has_bookmarks=False)
        chapters: list[pdf_ingest.ChapterSuggestion] = []
        try:
            with path.open("rb") as fh:
                reader = PdfReader(fh)
                report.num_pages = len(reader.pages)
                chapters = pdf_ingest._outline_chapters(reader, path.name)
                report.has_bookmarks = bool(chapters)
                if report.num_pages > 0:
                    if report.num_pages <= sample_limit:
                        indices = list(range(report.num_pages))
                    else:
                        indices = [
                            int(i * (report.num_pages - 1) / (sample_limit - 1))
                            for i in range(sample_limit)
                        ]
                    for idx in indices:
                        try:
                            text = reader.pages[idx].extract_text() or ""
                        except Exception:  # noqa: BLE001
                            text = ""
                        if len(text.strip()) < 20:
                            report.empty_pages.append(idx + 1)
                    report.is_scan = len(report.empty_pages) / len(indices) >= 0.5
        except (PdfReadError, Exception) as exc:  # noqa: BLE001
            report.errors.append(f"Không đọc được PDF: {exc}")
        return report, chapters

    def list_samples(self) -> list[str]:
        if not self.samples_dir.is_dir():
            return []
        return sorted(p.name for p in self.samples_dir.glob("*.docx") if not p.name.startswith("~$"))

    def get_course_bundle(self, raw_code: str) -> dict[str, Any]:
        code = validate_course_code(raw_code)
        cfg = _read_json(self.inputs_dir / f"{code}.json")
        out_dir = self.outputs_dir / code

        books = self._list_corpus_books(code)

        ref_dir = self.corpus_dir / code / "ref"
        ref_files = sorted(ref_dir.glob("*.txt")) if ref_dir.is_dir() else []
        refs_text = "\n".join(
            p.read_text(encoding="utf-8", errors="replace").strip()
            for p in ref_files
            if p.read_text(encoding="utf-8", errors="replace").strip()
        )
        refs_file = ref_files[0].name if ref_files else "references.txt"

        downloads: list[dict[str, Any]] = []
        if out_dir.is_dir():
            for p in sorted(out_dir.iterdir(), key=lambda x: x.name.lower()):
                if p.is_file() and p.suffix.lower() in (".docx", ".json", ".xml"):
                    st = p.stat()
                    downloads.append({
                        "filename": p.name,
                        "size_bytes": st.st_size,
                        "mtime": int(st.st_mtime),
                    })

        rep_path = out_dir / f"{code}.report.json"
        sample_rep_path = out_dir / f"{code}.sample_judge.report.json"
        latest_report_kind = "standard"
        if sample_rep_path.is_file() and (
            not rep_path.is_file() or sample_rep_path.stat().st_mtime > rep_path.stat().st_mtime
        ):
            latest_report_kind = "sample"

        return {
            "code": code,
            "config": cfg,
            "corpus": {
                "books": books,
                "refs_text": refs_text,
                "refs_file": refs_file,
                "ref_count": _count_ref_lines(ref_dir),
            },
            "syllabus": _read_json(out_dir / f"{code}.json"),
            "report": _read_json(rep_path),
            "sample_report": _read_json(sample_rep_path),
            "latest_report_kind": latest_report_kind,
            "exam": _read_json(out_dir / f"{code}_exam.json"),
            "downloads": downloads,
            "samples": self.list_samples(),
        }

    def save_course_config(self, raw_code: str, cfg: dict[str, Any]) -> dict[str, Any]:
        code = validate_course_code(raw_code)
        if not isinstance(cfg, dict) or not isinstance(cfg.get("info"), dict):
            raise ValueError("Cấu hình phải là đối tượng JSON chứa trường 'info'.")

        cleaned = json.loads(json.dumps(cfg, ensure_ascii=False))
        cleaned["info"]["code"] = code

        try:
            CourseInfo(**cleaned["info"])
        except ValidationError as e:
            raise ValueError(f"Thông tin học phần không hợp lệ: {e}") from e

        Constraints.from_dict(cleaned.get("constraints"))

        plos = [str(p).strip() for p in cleaned.get("plos", []) if str(p).strip()]
        if not plos:
            raise ValueError("Danh sách PLO không được để trống.")
        cleaned["plos"] = plos

        try:
            num_chapters = int(cleaned.get("num_chapters", 0))
        except (TypeError, ValueError) as e:
            raise ValueError("Số chương phải là số nguyên dương.") from e
        if num_chapters < 1:
            raise ValueError("Số chương phải >= 1.")
        cleaned["num_chapters"] = num_chapters

        assessments = cleaned.get("assessments")
        if assessments is not None:
            if not isinstance(assessments, list) or not assessments:
                raise ValueError("Danh sách thành phần đánh giá (assessments) không được rỗng.")
            total_weight = 0.0
            for a in assessments:
                if not isinstance(a, dict):
                    raise ValueError("Mỗi thành phần đánh giá phải là một đối tượng.")
                name = a.get("name") or {}
                if not str(name.get("vi", "")).strip() or not str(name.get("en", "")).strip():
                    raise ValueError("Mỗi thành phần đánh giá cần đủ tên tiếng Việt và tiếng Anh.")
                try:
                    w = float(a.get("weight", 0))
                except (TypeError, ValueError) as e:
                    raise ValueError("Tỉ trọng đánh giá phải là số.") from e
                if w <= 0:
                    raise ValueError(f"Tỉ trọng của '{name.get('vi')}' phải > 0.")
                total_weight += w
            if abs(total_weight - 100.0) > 0.1:
                raise ValueError(f"Tổng tỉ trọng đánh giá hiện là {total_weight:g}%, phải bằng 100%.")

        self.inputs_dir.mkdir(parents=True, exist_ok=True)
        out_path = self.inputs_dir / f"{code}.json"
        out_path.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
        return cleaned

    def save_corpus_pdf(self, raw_code: str, filename: str, data: bytes) -> dict[str, Any]:
        code = validate_course_code(raw_code)
        safe_name = safe_filename(filename, (".pdf",))
        if not data:
            raise ValueError("File PDF tải lên bị rỗng.")

        books_dir = self.corpus_dir / code / "books"
        books_dir.mkdir(parents=True, exist_ok=True)
        dst = (books_dir / safe_name).resolve()
        if dst.parent != books_dir.resolve():
            raise ValueError("Đường dẫn file PDF không hợp lệ.")
        dst.write_bytes(data)

        report, chapters = self._quick_analyze_pdf(dst)
        return {
            "report": asdict(report),
            "chapters": [asdict(c) for c in chapters],
            "books": self._list_corpus_books(code),
        }

    def delete_corpus_pdf(self, raw_code: str, filename: str) -> list[dict[str, Any]]:
        code = validate_course_code(raw_code)
        safe_name = safe_filename(filename, (".pdf",))
        books_dir = (self.corpus_dir / code / "books").resolve()
        target = (books_dir / safe_name).resolve()
        if target.parent != books_dir or not target.is_file():
            raise FileNotFoundError(f"Không tìm thấy file PDF '{safe_name}' trong corpus/{code}/books/.")
        target.unlink()
        return self._list_corpus_books(code)

    def save_corpus_refs(self, raw_code: str, text: str) -> dict[str, Any]:
        code = validate_course_code(raw_code)
        ref_dir = self.corpus_dir / code / "ref"
        ref_dir.mkdir(parents=True, exist_ok=True)
        existing = sorted(ref_dir.glob("*.txt"))
        target = existing[0] if existing else (ref_dir / "references.txt")
        normalized = (text or "").replace("\r\n", "\n").strip()
        target.write_text((normalized + "\n") if normalized else "", encoding="utf-8")
        return {
            "filename": target.name,
            "ref_count": _count_ref_lines(ref_dir),
        }

    def _resolve_shared_file(self, subdir: str, default_name: str) -> Path:
        folder = self.corpus_dir / "_shared" / subdir
        existing = sorted(folder.glob("*.txt")) if folder.is_dir() else []
        return existing[0] if existing else (folder / default_name)

    def get_shared_corpus(self) -> dict[str, Any]:
        """Đọc nội dung corpus/_shared/ (PLO CTĐT & Quy chế chung)."""
        plo_path = self._resolve_shared_file("plo", "plo_ctdt.txt")
        reg_path = self._resolve_shared_file("reg", "quy_che.txt")
        return {
            "plo_file": plo_path.name,
            "plo_text": plo_path.read_text(encoding="utf-8", errors="replace").strip() if plo_path.is_file() else "",
            "reg_file": reg_path.name,
            "reg_text": reg_path.read_text(encoding="utf-8", errors="replace").strip() if reg_path.is_file() else "",
        }

    def save_shared_corpus(self, plo_text: str, reg_text: str) -> dict[str, Any]:
        """Lưu nội dung corpus/_shared/ (plo/ và reg/)."""
        for subdir, default_name, raw in (
            ("plo", "plo_ctdt.txt", plo_text),
            ("reg", "quy_che.txt", reg_text),
        ):
            target = self._resolve_shared_file(subdir, default_name)
            target.parent.mkdir(parents=True, exist_ok=True)
            normalized = (raw or "").replace("\r\n", "\n").strip()
            target.write_text((normalized + "\n") if normalized else "", encoding="utf-8")
        return self.get_shared_corpus()

    def save_sample_docx(self, filename: str, data: bytes) -> dict[str, Any]:
        safe_name = safe_filename(filename, (".docx",))
        if not data:
            raise ValueError("File đề cương mẫu rỗng.")
        self.samples_dir.mkdir(parents=True, exist_ok=True)
        dst = (self.samples_dir / safe_name).resolve()
        if dst.parent != self.samples_dir.resolve():
            raise ValueError("Đường dẫn file mẫu không hợp lệ.")
        dst.write_bytes(data)
        return {"filename": safe_name, "samples": self.list_samples()}

    def resolve_download_path(self, raw_code: str, filename: str) -> Path:
        code = validate_course_code(raw_code)
        safe_name = safe_filename(filename, (".docx", ".json", ".xml"))
        out_dir = (self.outputs_dir / code).resolve()
        target = (out_dir / safe_name).resolve()
        if target.parent != out_dir or not target.is_file():
            raise FileNotFoundError(f"Không tìm thấy file '{safe_name}' trong outputs/{code}/.")
        return target

    def _run_in_job(self, kind: str, code: str, worker_fn) -> dict[str, Any]:
        job = self.jobs.create(kind, code)
        job_id = job["id"]

        def _runner() -> None:
            tid = threading.get_ident()
            handler = _ThreadLogHandler(tid, lambda m: self.jobs.append_log(job_id, m))
            loggers = [logging.getLogger(name) for name in _PIPELINE_LOGGERS]
            for lg in loggers:
                lg.addHandler(handler)
            try:
                result = worker_fn(lambda m: self.jobs.append_log(job_id, m))
                self.jobs.complete(job_id, result)
            except Exception as exc:  # noqa: BLE001
                err_msg = _format_exception(exc)
                self.jobs.append_log(job_id, f"[LỖI] {err_msg}")
                self.jobs.fail(job_id, err_msg)
            finally:
                for lg in loggers:
                    lg.removeHandler(handler)

        t = threading.Thread(target=_runner, name=f"job-{kind}-{code}-{job_id}", daemon=True)
        t.start()
        return job

    def _prepare_retriever(self, use_dense: bool, emit, course: str | None = None):
        if not self.corpus_dir.is_dir():
            return None
        retr = rag.build_retriever(self.corpus_dir, use_dense=use_dense, course=course)
        if retr and retr.embed_fn:
            try:
                retr.embed_fn(["test"])
            except Exception as exc:  # noqa: BLE001
                embed_url = os.getenv("LLM_EMBED_BASE_URL") or os.getenv("LLM_BASE_URL") or "embedding API"
                emit(
                    f"[Cảnh báo] Không kết nối được embedding ({embed_url}): "
                    f"{_format_exception(exc)} → Tự động chuyển sang BM25-only."
                )
                retr.embed_fn = None
        return retr

    def start_generate_job(self, raw_code: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        code = validate_course_code(raw_code)
        cfg_path = self.inputs_dir / f"{code}.json"
        if not cfg_path.is_file():
            raise FileNotFoundError(f"Chưa có cấu hình inputs/{code}.json. Hãy lưu cấu hình trước.")
        opts = options or {}

        def _work(emit) -> dict[str, Any]:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            info = CourseInfo(**cfg["info"])
            cons = Constraints.from_dict(cfg.get("constraints"))

            suggested_chapters = None
            books_dir = self.corpus_dir / code / "books"
            if opts.get("use_pdf_chapters") and books_dir.is_dir():
                pdf_files = sorted(books_dir.glob("*.pdf"), key=lambda x: x.name)
                if pdf_files:
                    emit(f"[PDF] Đang phân tích cấu trúc chương từ {len(pdf_files)} file PDF...")
                    _, suggested_chapters = pdf_ingest.ingest_pdfs(pdf_files, info.code, self.corpus_dir)
                    if suggested_chapters:
                        emit(f"[PDF] Gợi ý {len(suggested_chapters)} chương từ tài liệu.")

            use_dense = not bool(opts.get("no_dense", False))
            emit(f"[RAG] Đang nạp corpus cho {info.code} từ '{self.corpus_dir.name}'...")
            retr = self._prepare_retriever(use_dense=use_dense, emit=emit, course=info.code)
            n_chunks = len(retr.chunks) if retr else 0
            mode = "Hybrid: BM25 + Dense" if (retr and retr.embed_fn) else ("BM25-only" if retr else "không có RAG")
            emit(f"[RAG] Đã nạp {n_chunks} đoạn trích ({mode}).")

            n_ch = len(suggested_chapters) if suggested_chapters else int(cfg["num_chapters"])
            emit(f"[LLM] Bắt đầu sinh đề cương {info.code} ({n_ch} chương) qua 4 giai đoạn...")

            exclude_course = "" if opts.get("allow_self") else None
            syl = generate.generate_syllabus(
                info,
                cfg["plos"],
                n_ch,
                cfg.get("hint", ""),
                retriever=retr,
                constraints=cons,
                exclude_course=exclude_course,
                chapter_suggestions=suggested_chapters,
                fixed_assessments=cfg.get("assessments"),
            )

            out_dir = self.outputs_dir / info.code
            out_dir.mkdir(parents=True, exist_ok=True)
            out_json = out_dir / f"{info.code}.json"
            out_json.write_text(syl.model_dump_json(indent=2), encoding="utf-8")
            emit(f"[OK] Đã lưu đề cương JSON: {out_json.name}")

            tpl_docx = self.templates_dir / "syllabus_template.docx"
            if tpl_docx.is_file():
                out_docx = out_dir / f"{info.code}.docx"
                emit("[DOCX] Đang xuất file Word từ template...")
                proc = subprocess.run(
                    [sys.executable, str(_SRC_DIR / "render.py"), str(out_json), str(tpl_docx), str(out_docx)],
                    cwd=str(self.root_dir),
                    env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                if proc.returncode == 0:
                    emit(f"[OK] Đã xuất Word: {out_docx.name}")
                else:
                    emit(f"[Cảnh báo] Render Word lỗi: {proc.stderr.strip() or proc.stdout.strip()}")

            report_data = None
            sample_name = (opts.get("sample_name") or "").strip()
            use_judge = bool(opts.get("use_judge", False))
            run_eval = bool(opts.get("run_evaluate", True)) or use_judge or bool(sample_name)
            if run_eval:
                report_data = self._run_evaluation(
                    syl,
                    plos=cfg["plos"],
                    n_chapters=n_ch,
                    retriever=retr,
                    constraints=cons,
                    use_judge=use_judge,
                    sample_name=sample_name or None,
                    emit=emit,
                )
            return {
                "code": info.code,
                "has_syllabus": True,
                "report": report_data,
            }

        return self._run_in_job("generate", code, _work)

    def start_evaluate_job(self, raw_code: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        code = validate_course_code(raw_code)
        syl_path = self.outputs_dir / code / f"{code}.json"
        if not syl_path.is_file():
            raise FileNotFoundError(f"Chưa có đề cương outputs/{code}/{code}.json để đánh giá.")
        opts = options or {}

        def _work(emit) -> dict[str, Any]:
            syl = Syllabus.model_validate(json.loads(syl_path.read_text(encoding="utf-8")))
            cfg = _read_json(self.inputs_dir / f"{code}.json") or {}
            plos = cfg.get("plos") or None
            n_ch = cfg.get("num_chapters") or len(syl.chapters)
            cons = Constraints.from_dict(cfg.get("constraints")) if cfg.get("constraints") else None
            retr = rag.build_retriever(self.corpus_dir, use_dense=False, course=code) if self.corpus_dir.is_dir() else None
            sample_name = (opts.get("sample_name") or "").strip() or None
            use_judge = bool(opts.get("use_judge", False))
            rep = self._run_evaluation(
                syl,
                plos=plos,
                n_chapters=n_ch,
                retriever=retr,
                constraints=cons,
                use_judge=use_judge,
                sample_name=sample_name,
                emit=emit,
            )
            return {"code": code, "report": rep}

        return self._run_in_job("evaluate", code, _work)

    def _run_evaluation(
        self,
        syl: Syllabus,
        plos: list[str] | None,
        n_chapters: int | None,
        retriever,
        constraints: Constraints | None,
        use_judge: bool,
        sample_name: str | None,
        emit,
    ) -> dict[str, Any]:
        jl = None
        if use_judge:
            from llm import judge_chat

            jl = judge_chat
            emit("[Judge] Đang chấm điểm định tính bằng LLM-as-Judge...")
        else:
            emit("[Rubric] Đang chấm 9 tiêu chí xác định...")

        out_dir = self.outputs_dir / syl.info.code
        out_dir.mkdir(parents=True, exist_ok=True)

        if sample_name:
            safe_sample = safe_filename(sample_name, (".docx", ".json"))
            sample_path = (self.samples_dir / safe_sample).resolve()
            if sample_path.parent != self.samples_dir.resolve() or not sample_path.is_file():
                raise FileNotFoundError(f"Không tìm thấy đề cương mẫu '{safe_sample}'.")
            sample = (
                ingest_docx.parse_syllabus_docx(sample_path)
                if sample_path.suffix.lower() == ".docx"
                else Syllabus.model_validate(json.loads(sample_path.read_text(encoding="utf-8")))
            )
            sample_code = (sample.info.code or "").strip().upper()
            course_code = syl.info.code.strip().upper()
            rep = eval_with_sample.evaluate_with_sample(
                syl, sample, plos, n_chapters, retriever, constraints, jl
            )
            rep["sample_name"] = safe_sample
            rep["sample_code"] = sample_code
            if sample_code and sample_code != course_code:
                warn_msg = (
                    f"Đề cương mẫu '{safe_sample}' thuộc mã học phần {sample_code}, "
                    f"KHÁC với học phần đang chấm ({course_code}). Kết quả đối chiếu LLM-Judge có thể không chính xác."
                )
                emit(f"[Cảnh báo] {warn_msg}")
                rep["sample_warning"] = warn_msg
            rep_path = out_dir / f"{syl.info.code}.sample_judge.report.json"
        else:
            rep = evaluate.evaluate(syl, plos, n_chapters, retriever, constraints, jl)
            rep_path = out_dir / f"{syl.info.code}.report.json"

        rep_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        emit(f"[OK] Hoàn tất chấm điểm ({rep['total']}/100) → {rep_path.name}")
        return rep

    def start_exam_job(self, raw_code: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        code = validate_course_code(raw_code)
        syl_path = self.outputs_dir / code / f"{code}.json"
        if not syl_path.is_file():
            raise FileNotFoundError(f"Chưa có đề cương outputs/{code}/{code}.json để sinh đề thi.")
        opts = options or {}

        def _work(emit) -> dict[str, Any]:
            syl = Syllabus.model_validate(json.loads(syl_path.read_text(encoding="utf-8")))
            n_quiz = max(0, int(opts.get("n_quiz", 50)))
            n_written = max(0, int(opts.get("n_written", 10)))
            batch_size = max(1, int(opts.get("batch_size", 15)))
            style = str(opts.get("style", "auto"))
            if style not in {"auto", "math", "code", "design"}:
                style = "auto"
            focus = str(opts.get("focus", "") or "")
            quiz_applied_ratio = float(opts.get("quiz_applied_ratio", 0.5))
            written_applied_ratio = float(opts.get("written_applied_ratio", 0.8))
            use_dense = not bool(opts.get("no_dense", False))

            emit(f"[RAG] Đang nạp corpus cho ngân hàng đề {code}...")
            retr = self._prepare_retriever(use_dense=use_dense, emit=emit, course=code)
            resolved_style = gen_exam.detect_exam_style(syl) if style == "auto" else style
            emit(
                f"[LLM] Đang sinh {n_quiz} câu Quiz & {n_written} câu Tự luận "
                f"(phong cách: {resolved_style}, batch={batch_size})..."
            )

            pack = gen_exam.generate_exam(
                syl,
                retriever=retr,
                n_quiz=n_quiz,
                n_written=n_written,
                max_quiz_batch=batch_size,
                style=style,
                focus=focus,
                quiz_applied_ratio=quiz_applied_ratio,
                written_applied_ratio=written_applied_ratio,
            )

            out_dir = self.outputs_dir / code
            out_dir.mkdir(parents=True, exist_ok=True)
            json_out = out_dir / f"{code}_exam.json"
            json_out.write_text(pack.model_dump_json(indent=2), encoding="utf-8")
            emit(f"[OK] Đã lưu đề thi JSON: {json_out.name}")

            if pack.quiz:
                q_docx = out_dir / f"{code}_quiz.docx"
                gen_exam.render_quiz_docx(pack, q_docx)
                emit(f"[OK] Đã xuất Quiz Word: {q_docx.name}")
            if pack.written:
                w_docx = out_dir / f"{code}_written.docx"
                gen_exam.render_written_docx(pack, w_docx)
                emit(f"[OK] Đã xuất Tự luận Word: {w_docx.name}")

            return {
                "code": code,
                "quiz_count": len(pack.quiz),
                "written_count": len(pack.written),
            }

        return self._run_in_job("exam", code, _work)

    # --- Moodle Export -------------------------------------------------------
    def export_moodle_xml(self, raw_code: str) -> dict[str, Any]:
        code = validate_course_code(raw_code)
        exam_path = self.outputs_dir / code / f"{code}_exam.json"
        if not exam_path.is_file():
            raise FileNotFoundError(f"Chưa có file đề thi outputs/{code}/{code}_exam.json để xuất Moodle XML.")
        pack = gen_exam.ExamPack.model_validate(json.loads(exam_path.read_text(encoding="utf-8")))
        if not pack.quiz and not pack.written:
            raise ValueError("Ngân hàng đề thi đang trống, chưa có câu hỏi nào để xuất Moodle XML.")
        out_path = self.outputs_dir / code / f"{code}_moodle_questions.xml"
        moodle_export.export_moodle_xml(pack, out_path)
        return {
            "filename": out_path.name,
            "quiz_count": len(pack.quiz),
            "written_count": len(pack.written),
            "size_bytes": out_path.stat().st_size,
        }
