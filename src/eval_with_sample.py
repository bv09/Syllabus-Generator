"""Chấm đề cương bằng LLM-judge đối chiếu trực tiếp với đề cương mẫu của trường.

Đề cương mẫu (.docx) nằm ngoài corpus/ (ví dụ eval/samples/) để KHÔNG bị rò rỉ
vào quá trình sinh, nhưng được nạp làm ngữ cảnh tham chiếu cho LLM-judge.

Ví dụ:
    python src/eval_with_sample.py outputs/IT4172/IT4172.json --sample eval/samples/IT4172_mau.docx --plos "PLO 01,PLO 02,PLO 03" --corpus corpus
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import judge as J
import rag
import rubric
from evaluate import load, print_report
from ingest_docx import parse_syllabus_docx
from rubric import Constraints
from schema import Syllabus


def format_sample_context(sample: Syllabus) -> str:
    """Chuyển đề cương mẫu thành ngữ cảnh tham chiếu gọn cho LLM-judge."""
    lines = [
        f"=== ĐỀ CƯƠNG MẪU CỦA TRƯỜNG: {sample.info.code} - {sample.info.title.vi} ({sample.info.title.en}) ===",
        f"Số tín chỉ: {sample.info.credits} | LT/BT/TN: "
        f"{sample.info.workload.lecture_periods:g}/{sample.info.workload.exercise_periods:g}/{sample.info.workload.lab_periods:g}",
        f"Mô tả: {sample.description.vi}",
        "--- CLO mẫu ---",
    ]
    for c in sample.clos:
        lines.append(f"- {c.code}: {c.description.vi}")
    lines.append("--- Các chương mẫu ---")
    for ch in sample.chapters:
        topics = "; ".join(t.vi for t in ch.topics)
        lines.append(f"- Chương {ch.number}. {ch.title.vi} (CLO: {', '.join(ch.clo_codes)}): {topics}")
    return "\n".join(lines)


def evaluate_with_sample(
    s: Syllabus,
    sample: Syllabus,
    plos: list[str] | None = None,
    n_chapters: int | None = None,
    retriever=None,
    constraints: Constraints | None = None,
    judge_llm=None,
) -> dict:
    """Chạy rubric xác định + LLM-judge với ngữ cảnh lấy từ đề cương mẫu."""
    det = rubric.run_deterministic(s, constraints, plos, n_chapters, rag.reference_texts(retriever))
    verdicts = None
    if judge_llm:
        ctx = format_sample_context(sample)
        verdicts = J.judge(s, ctx, judge_llm)
    return rubric.aggregate(det, verdicts)


def main() -> None:
    ap = argparse.ArgumentParser(description="Chấm đề cương bằng LLM-judge đối chiếu đề cương mẫu của trường")
    ap.add_argument("path", help="Đường dẫn file đề cương cần chấm (.json hoặc .docx)")
    ap.add_argument("--sample", required=True, help="Đường dẫn đề cương mẫu của trường (.docx hoặc .json)")
    ap.add_argument("--plos", default="", help="Danh sách PLO hợp lệ, phân tách bằng dấu phẩy")
    ap.add_argument("--chapters", type=int, help="Số chương kỳ vọng")
    ap.add_argument("--corpus", help="Thư mục corpus để kiểm tra nguồn gốc tài liệu tham khảo (G1)")
    ap.add_argument("--constraints", help="File JSON ghi đè Constraints")
    ap.add_argument("--no-judge", action="store_true", help="Chỉ chạy rubric xác định, không gọi LLM-judge")
    ap.add_argument("--out", help="Đường dẫn file JSON lưu báo cáo")
    a = ap.parse_args()

    s = load(Path(a.path))
    sample_path = Path(a.sample)
    sample = parse_syllabus_docx(sample_path) if sample_path.suffix.lower() == ".docx" else load(sample_path)
    plos = [p.strip() for p in a.plos.split(",") if p.strip()] or None
    cons = Constraints.from_dict(json.loads(Path(a.constraints).read_text("utf-8"))) if a.constraints else None
    retr = rag.build_retriever(a.corpus, use_dense=False) if a.corpus else None

    jl = None
    if not a.no_judge:
        from llm import judge_chat
        jl = judge_chat

    rep = evaluate_with_sample(s, sample, plos, a.chapters, retr, cons, jl)
    print_report(rep)
    out = Path(a.out) if a.out else Path("outputs") / s.info.code / f"{s.info.code}.sample_judge.report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nĐã ghi:", out)


if __name__ == "__main__":
    main()
