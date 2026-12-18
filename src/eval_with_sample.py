"""Chấm đề cương bằng LLM-judge đối chiếu trực tiếp với đề cương mẫu của trường.

Đề cương mẫu (.docx) nằm ngoài corpus/ (ví dụ eval/samples/) để KHÔNG bị rò rỉ
vào quá trình sinh, nhưng được nạp làm ngữ cảnh tham chiếu cho LLM-judge và
Checklist đối chiếu từng chủ đề (C1).

Ví dụ:
    python src/eval_with_sample.py outputs/IT4172/IT4172.json --sample eval/samples/IT4172_mau.docx --plos "PLO 01,PLO 02,PLO 03" --corpus corpus
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

import judge as J
import rag
import rubric
from evaluate import load, print_report
from ingest_docx import parse_syllabus_docx
from rubric import Constraints
from schema import Syllabus

CHECKLIST_SYSTEM = """Bạn là hội đồng kiểm định đại học, đối chiếu NGHIÊM TÚC từng chủ đề trong ĐỀ CƯƠNG MẪU với ĐỀ CƯƠNG CẦN CHẤM.
Với MỖI mã chủ đề T1..Tk của đề cương mẫu, đánh giá trạng thái trong đề cương cần chấm:
- "covered": có dạy rõ ràng nội dung tương ứng (không cần trùng y hệt câu chữ, nhưng đúng thuật ngữ/khái niệm).
- "partial": chỉ nhắc lướt qua tên hoặc mới phủ một phần nhỏ, thiếu chiều sâu.
- "missing": hoàn toàn không có hoặc bỏ sót.
Quy tắc cho extra_off_topic:
- CHỈ liệt kê vào extra_off_topic các chủ đề THỰC SỰ lạc môn học (ví dụ đưa kiến thức mạng máy tính vào môn Xử lý tín hiệu).
- KHÔNG gắn extra_off_topic cho các kỹ thuật/tiểu mục chi tiết hợp lệ thuộc cùng chuyên ngành hoặc cùng các chương của đề cương mẫu.
Chỉ trả về MỘT đối tượng JSON hợp lệ theo schema."""


class ChecklistItemVerdict(BaseModel):
    id: str
    status: Literal["covered", "partial", "missing"]
    note: str = ""


class ChecklistVerdict(BaseModel):
    items: list[ChecklistItemVerdict]
    extra_off_topic: list[str] = Field(default_factory=list)


_LVL3_RE = re.compile(r"^\s*\d+\.\d+\.\d+")


def extract_sample_topics(sample: Syllabus, max_items: int = 32) -> list[dict]:
    """Trích danh sách chủ đề cốt lõi T1..Tk, đảm bảo giữ đủ mọi chương của đề cương mẫu."""
    per_ch: list[tuple[int, str, list[str]]] = []
    for ch in sample.chapters:
        raw_topics = [t.vi.strip() or t.en.strip() for t in ch.topics if (t.vi.strip() or t.en.strip())]
        if not raw_topics:
            fallback = ch.title.vi.strip() or ch.title.en.strip()
            if fallback:
                raw_topics = [fallback]
        if raw_topics:
            per_ch.append((ch.number, ch.title.vi or ch.title.en, raw_topics))

    if sum(len(tps) for _, _, tps in per_ch) > max_items:
        # Ưu tiên giữ mục cấp 2 (1.1, 1.2, 4.1...); chỉ giữ mục cấp 3 nếu chương đó không có mục cấp 2.
        compact: list[tuple[int, str, list[str]]] = []
        for num, title, tps in per_ch:
            lvl2 = [tp for tp in tps if not _LVL3_RE.match(tp)]
            compact.append((num, title, lvl2 or tps))
        per_ch = compact

    if sum(len(tps) for _, _, tps in per_ch) > max_items and per_ch:
        # Lấy vòng tròn (round-robin) theo từng chương để không cắt cụt các chương cuối.
        picked_idx: list[list[int]] = [[] for _ in per_ch]
        total_picked = 0
        pos = 0
        while total_picked < max_items:
            progressed = False
            for ci, (_, _, tps) in enumerate(per_ch):
                if pos < len(tps) and total_picked < max_items:
                    picked_idx[ci].append(pos)
                    total_picked += 1
                    progressed = True
            if not progressed:
                break
            pos += 1
        per_ch = [
            (num, title, [tps[i] for i in idxs])
            for (num, title, tps), idxs in zip(per_ch, picked_idx)
            if idxs
        ]

    out: list[dict] = []
    for num, title, tps in per_ch:
        for tp in tps:
            out.append({
                "id": f"T{len(out) + 1}",
                "chapter": num,
                "chapter_title": title,
                "topic": tp,
            })
    return out


def judge_sample_checklist(s: Syllabus, sample: Syllabus, llm, max_retry: int = 2) -> dict | None:
    """Đối chiếu từng chủ đề mẫu với đề cương cần chấm, tính tỉ lệ phủ bằng code."""
    topics = extract_sample_topics(sample)
    if not topics:
        return None

    all_sample_chapters = "\n".join(
        f"- Chương {ch.number}: {ch.title.vi or ch.title.en}" for ch in sample.chapters
    )
    topic_lines = "\n".join(
        f"- {t['id']} [Ch.{t['chapter']} - {t['chapter_title']}]: {t['topic']}" for t in topics
    )
    gen_chapters = [
        {
            "chapter": ch.number,
            "title": ch.title.vi,
            "topics": [t.vi for t in ch.topics],
        }
        for ch in s.chapters
    ]
    prompt = (
        f"TỔNG QUAN TẤT CẢ CÁC CHƯƠNG CỦA ĐỀ CƯƠNG MẪU ({sample.info.code} - {sample.info.title.vi}):\n"
        f"{all_sample_chapters}\n\n"
        f"DANH SÁCH CHỦ ĐỀ CỐT LÕI CẦN ĐỐI CHIẾU ({len(topics)} mục):\n"
        f"{topic_lines}\n\n"
        f"NỘI DUNG CÁC CHƯƠNG CỦA ĐỀ CƯƠNG CẦN CHẤM ({s.info.code} - {s.info.title.vi}):\n"
        f"{json.dumps(gen_chapters, ensure_ascii=False)}\n\n"
        'Trả JSON dạng: {"items": [{"id": "T1", "status": "covered|partial|missing", "note": "..."}], '
        '"extra_off_topic": ["..."]}'
    )

    parsed: ChecklistVerdict | None = None
    err = ""
    for _ in range(max_retry + 1):
        user_msg = prompt if not err else f"{prompt}\n\nLần trước lỗi: {err}\nChỉ trả JSON đúng định dạng."
        raw = llm(CHECKLIST_SYSTEM, user_msg)
        try:
            t = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
            cleaned = J._fix_json_escapes(re.sub(r",\s*([\]}])", r"\1", t))
            a, b = cleaned.find("{"), cleaned.rfind("}")
            if a == -1 or b <= a:
                raise ValueError("Không tìm thấy JSON checklist")
            parsed = ChecklistVerdict.model_validate_json(cleaned[a:b + 1])
            break
        except (ValueError, ValidationError) as e:
            err = str(e)[:300]

    if parsed is None:
        return None

    by_id = {it.id.strip().upper(): it for it in parsed.items}
    merged_items: list[dict] = []
    for t in topics:
        v = by_id.get(t["id"])
        status = v.status if v else "missing"
        note = v.note if v else "Không có trong phản hồi đối chiếu"
        merged_items.append({**t, "status": status, "note": note})

    total_topics = len(merged_items)
    covered = sum(1 for x in merged_items if x["status"] == "covered")
    partial = sum(1 for x in merged_items if x["status"] == "partial")
    missing = sum(1 for x in merged_items if x["status"] == "missing")
    coverage_pct = round(100.0 * (covered + 0.5 * partial) / total_topics, 1) if total_topics else 0.0
    extra = [x.strip() for x in parsed.extra_off_topic if x.strip()]
    penalty = min(0.15, 0.03 * len(extra))
    score = max(0.0, min(1.0, round(coverage_pct / 100.0 - penalty, 4)))

    return {
        "total_topics": total_topics,
        "covered_count": covered,
        "partial_count": partial,
        "missing_count": missing,
        "coverage_pct": coverage_pct,
        "extra_off_topic": extra,
        "items": merged_items,
        "score": score,
    }


def format_checklist_context(checklist: dict) -> str:
    """Tóm tắt kết quả checklist để LLM-judge L1-L3 dựa vào đó trừ điểm chính xác."""
    lines = [
        f"=== CHECKLIST ĐỐI CHIẾU CHỦ ĐỀ MẪU (Độ phủ: {checklist['coverage_pct']}% | "
        f"Đủ: {checklist['covered_count']}, Một phần: {checklist['partial_count']}, Thiếu: {checklist['missing_count']}) ==="
    ]
    missing_items = [x for x in checklist["items"] if x["status"] == "missing"]
    partial_items = [x for x in checklist["items"] if x["status"] == "partial"]
    if missing_items:
        lines.append("Chủ đề mẫu BỊ THIẾU:")
        lines.extend(f"- {x['id']} [Ch.{x['chapter']}]: {x['topic']}" for x in missing_items)
    if partial_items:
        lines.append("Chủ đề mẫu MỚI PHỦ MỘT PHẦN:")
        lines.extend(f"- {x['id']} [Ch.{x['chapter']}]: {x['topic']} ({x['note']})" for x in partial_items)
    if checklist.get("extra_off_topic"):
        lines.append("Chủ đề có dấu hiệu LẠC ĐỀ / NGOÀI PHẠM VI:")
        lines.extend(f"- {x}" for x in checklist["extra_off_topic"])
    return "\n".join(lines)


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
    """Chạy rubric xác định + Checklist đối chiếu chủ đề mẫu + LLM-judge."""
    det = rubric.run_deterministic(s, constraints, plos, n_chapters, rag.reference_texts(retriever))
    verdicts = None
    checklist = None
    extra_quality: list[dict] = []

    if judge_llm:
        checklist = judge_sample_checklist(s, sample, judge_llm)
        ctx = format_sample_context(sample)
        if checklist:
            ctx = f"{ctx}\n\n{format_checklist_context(checklist)}"
            extra_quality.append({
                "id": "C1",
                "name": "Độ phủ chủ đề so với đề cương mẫu (Checklist)",
                "weight": 15,
                "kind": "checklist",
                "score": checklist["score"],
                "gate": False,
                "checklist": {
                    "coverage_pct": checklist["coverage_pct"],
                    "covered_count": checklist["covered_count"],
                    "partial_count": checklist["partial_count"],
                    "missing_count": checklist["missing_count"],
                    "total_topics": checklist["total_topics"],
                    "extra_off_topic": checklist["extra_off_topic"],
                },
            })
        verdicts = J.judge(s, ctx, judge_llm)

    rep = rubric.aggregate(det, verdicts, extra_quality=extra_quality or None)
    if checklist is not None:
        rep["sample_checklist"] = checklist
    return rep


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
    retr = rag.build_retriever(a.corpus, use_dense=False, course=s.info.code) if a.corpus else None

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
