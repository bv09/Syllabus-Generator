"""LLM-as-judge cho các tiêu chí không kiểm tra bằng code được (L1-L3 trong rubric.py).

Chấm nghiêm theo thang 0-10 bằng cơ chế trừ điểm (deductive rubric):
  - Bắt đầu từ 10 điểm và trừ cụ thể cho từng thiếu sót/lỗi ghi vào deductions.
  - Điểm yếu đã biết: thiên vị tự ưu tiên nếu dùng cùng họ model với generator -> đặt
    LLM_JUDGE_MODEL khác LLM_MODEL; cần hiệu chuẩn với điểm giảng viên khi báo cáo.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from pydantic import BaseModel, Field, ValidationError, field_validator

from rubric import CRIT, CRITERIA
from schema import Syllabus

SCORE_MAX = 10
LLM_IDS = [c.id for c in CRITERIA if c.kind == "llm"]

JUDGE_SYSTEM = """Bạn là hội đồng thẩm định đề cương học phần đại học, chấm RẤT NGHIÊM theo phương pháp trừ điểm từ 10.
Với MỖI tiêu chí (L1, L2, L3):
1. Trích bằng chứng cụ thể từ đề cương và đối chiếu NGỮ CẢNH THAM CHIẾU / ĐỀ CƯƠNG MẪU (evidence).
2. Liệt kê rõ các khiếm khuyết (issue) và từng khoản điểm bị trừ vào danh sách deductions (ví dụ: "-1.5: Thiếu nội dung biến đổi Laplace").
3. Tính score trên thang 0.0–10.0 (làm tròn 0.5 hoặc 0.1):
   - 9.0–10.0: Xuất sắc, hầu như không có khiếm khuyết, đủ sâu và bám sát mẫu/ngữ cảnh.
   - 7.0–8.5: Tốt, còn 1–2 lỗi nhỏ (hơi chung chung, thiếu 1–2 tiểu mục phụ hoặc trùng nhẹ CLO).
   - 5.0–6.5: Trung bình; thiếu mảng kiến thức quan trọng, có nội dung lạc đề hoặc CLO mơ hồ/trùng lặp.
   - 3.0–4.5: Yếu; thiếu nhiều nội dung cốt lõi, mạch sư phạm hoặc CLO không đo được.
   - 0.0–2.5: Không đạt / lạc môn.
Không thưởng cho độ dài hay văn phong. Chỉ trả về MỘT đối tượng JSON hợp lệ."""


class Verdict(BaseModel):
    evidence: str
    issue: str
    deductions: list[str] = Field(default_factory=list)
    score: float

    @field_validator("score")
    @classmethod
    def _rng(cls, v: float) -> float:
        val = round(float(v), 1)
        if not 0.0 <= val <= float(SCORE_MAX):
            raise ValueError(f"score phải trong 0..{SCORE_MAX}")
        return val


def _fix_json_escapes(s: str) -> str:
    return re.sub(
        r'\\(\\|["/bfnrt]|u[0-9a-fA-F]{4})|\\',
        lambda m: m.group(0) if m.group(1) else r"\\",
        s,
    )


def build_prompt(s: Syllabus, ctx: str) -> str:
    rubric = "\n".join(
        f"{c.id} — {c.name}\n" + "\n".join(f"   {k}: {v}" for k, v in c.anchors.items())
        for c in CRITERIA if c.kind == "llm")
    body = {
        "title": s.info.title.model_dump(), "credits": s.info.credits,
        "workload": s.info.workload.model_dump(), "prerequisites": s.info.prerequisites,
        "description": s.description.vi,
        "clos": [{"code": c.code, "vi": c.description.vi, "bloom": c.bloom_level} for c in s.clos],
        "chapters": [{"n": ch.number, "title": ch.title.vi, "topics": [t.vi for t in ch.topics],
                      "clos": ch.clo_codes} for ch in s.chapters],
    }
    return f"""RUBRIC THAM CHIẾU (thang chuẩn hóa 0-10):
{rubric}

QUY TẮC TRỪ ĐIỂM:
- Nếu có NGỮ CẢNH / ĐỀ CƯƠNG MẪU / CHECKLIST ĐỐI CHIẾU:
  + Mảng/chương cốt lõi bị thiếu hoàn toàn: trừ 1.5–2.0đ cho mỗi mảng lớn.
  + Tiểu mục chi tiết cấp 3 bị thiếu khi mảng cha đã có, hoặc chỉ phủ một phần: chỉ trừ 0.3–0.5đ/mục (tổng điểm trừ cho các tiểu mục chi tiết không vượt quá 2.5đ).
  + Chủ đề thực sự lạc môn học: trừ 1.0đ/mục (KHÔNG trừ điểm đối với kỹ thuật chi tiết hợp lệ cùng chuyên ngành).
  + CLO trùng ý hoặc quá chung chung: trừ 0.5–1.0đ/CLO.
  + Neo tham chiếu L1 theo Checklist: nếu độ phủ ≥ 75% và đúng chuyên ngành thì L1 nằm trong dải 6.5–8.5/10 (không chấm dưới 6.0/10 trừ khi sai chuyên môn nghiêm trọng); mức 0.0–3.0/10 chỉ dành cho đề cương thiếu quá nửa nội dung cốt lõi hoặc lạc môn.
- Nếu NGỮ CẢNH trống: chấm theo kiến thức chuyên môn chuẩn đại học và ghi 'chưa kiểm chứng với mẫu'.

NGỮ CẢNH THAM CHIẾU:
{ctx or '(trống)'}

ĐỀ CƯƠNG CẦN CHẤM:
{json.dumps(body, ensure_ascii=False)}

Trả JSON dạng:
{{"L1": {{"evidence": "...", "issue": "...", "deductions": ["-1.5: ..."], "score": 7.5}}, "L2": {{...}}, "L3": {{...}}}}"""


def judge(s: Syllabus, ctx: str, llm: Callable[[str, str], str], max_retry: int = 2) -> dict[str, dict]:
    prompt, err = build_prompt(s, ctx), ""
    for _ in range(max_retry + 1):
        raw = llm(JUDGE_SYSTEM, prompt + (f"\n\nLần trước lỗi: {err}\nChỉ trả JSON đúng định dạng." if err else ""))
        try:
            t = re.sub(r"<think>.*?</think>", "", raw.strip(), flags=re.M).strip()
            cleaned = _fix_json_escapes(re.sub(r",\s*([\]}])", r"\1", t))
            data = json.loads(cleaned[cleaned.find("{"): cleaned.rfind("}") + 1])
            out = {}
            for i in LLM_IDS:
                v = Verdict.model_validate(data[i]).model_dump()
                v["scale"] = SCORE_MAX
                out[i] = v
            return out
        except (ValueError, KeyError, ValidationError) as e:
            err = str(e)[:400]
    raise RuntimeError(f"Judge trả về định dạng sai sau {max_retry + 1} lần: {err}")
