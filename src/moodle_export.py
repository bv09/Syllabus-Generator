"""Xuất ngân hàng câu hỏi (Quiz giữa kỳ + Tự luận cuối kỳ) sang định dạng Moodle XML.

Chạy CLI:
    python src/moodle_export.py outputs/IT4172/IT4172_exam.json
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from gen_exam import ExamPack  # noqa: E402

_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

# Emoticon mặc định của Moodle hay đụng độ với ký hiệu toán / code (vd: x(n), f(y), 8-))
_MOODLE_EMOTICONS_RE = re.compile(
    r"\(n\)|\(y\)|:-?\)|:-?\(|:-?/|:-?\||8-\)|B-\)|;-\)|:-D|:-P|:-o|:-X"
)

_BARE_LATEX_MAP = {
    "approx": "≈",
    "leq": "≤",
    "le": "≤",
    "geq": "≥",
    "ge": "≥",
    "neq": "≠",
    "ne": "≠",
    "times": "×",
    "cdot": "·",
    "infty": "∞",
    "Rightarrow": "⇒",
    "rightarrow": "→",
    "to": "→",
    "pi": "π",
    "omega": "ω",
    "Omega": "Ω",
    "delta": "δ",
    "Delta": "Δ",
    "theta": "θ",
    "alpha": "α",
    "beta": "β",
    "lambda": "λ",
    "sigma": "σ",
    "sum": "∑",
    "sqrt": "√",
}

_BARE_LATEX_CMD_RE = re.compile(r"\\([A-Za-z]+)\b")

_FENCED_CODE_RE = re.compile(r"```[a-zA-Z0-9_+-]*\n?(.*?)```", re.DOTALL)

_INLINE_TOKEN_RE = re.compile(
    r"`([^`\n]+)`"
    r"|\$\$(.+?)\$\$"
    r"|\\\[(.+?)\\\]"
    r"|(?<!\\)\$(?!\$|\s)([^$\n]+?)(?<!\s|\\)\$"
    r"|\\\((.+?)\\\)",
    re.DOTALL,
)


def _strip_xml_control_chars(text: str) -> str:
    """Loại bỏ ký tự điều khiển bị XML 1.0 cấm để tránh lỗi parse khi import vào Moodle."""
    return _XML_CTRL_RE.sub("", str(text or ""))


def _neutralize_emoticons_html(text: str) -> str:
    """Ngắt mẫu (n), (y), :-)... bằng <span> để Moodle filter_emoticon không biến thành emoji."""

    def _repl(m: re.Match[str]) -> str:
        s = m.group(0)
        if s == "(n)":
            return "(<span>n</span>)"
        if s == "(y)":
            return "(<span>y</span>)"
        return s[0] + "<span></span>" + s[1:]

    return _MOODLE_EMOTICONS_RE.sub(_repl, text)


def _neutralize_emoticons_math(expr: str) -> str:
    """Chèn khoảng trắng vô hại trong math mode để x(n), f(y) không khớp Moodle filter_emoticon."""
    return expr.replace("(n)", "( n )").replace("(y)", "( y )")


def _fix_math_body(expr: str) -> str:
    fixed = re.sub(r"\\\\([a-zA-Z]{2,})", lambda m: "\\" + m.group(1), expr)
    return _neutralize_emoticons_math(html.escape(fixed, quote=False))


def _replace_bare_latex(text: str) -> str:
    """Đổi lệnh LaTeX rời ngoài vùng $...$ (do LLM quên bọc $) sang Unicode dễ đọc."""
    out = re.sub(r"\\sqrt\{([^{}]+)\}", lambda m: f"√({m.group(1)})", text)
    return _BARE_LATEX_CMD_RE.sub(lambda m: _BARE_LATEX_MAP.get(m.group(1), m.group(0)), out)


def _format_plain_segment(seg: str) -> str:
    escaped = html.escape(seg, quote=False)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = _replace_bare_latex(escaped)
    return _neutralize_emoticons_html(escaped)


def _format_inline_html(text: str) -> str:
    """Định dạng 1 đoạn văn bản: giữ code nội dòng, chuẩn hóa MathJax, chặn emoticon."""
    cleaned = _strip_xml_control_chars(text)
    out: list[str] = []
    pos = 0
    for m in _INLINE_TOKEN_RE.finditer(cleaned):
        if m.start() > pos:
            out.append(_format_plain_segment(cleaned[pos : m.start()]))
        inline_code, disp_dollar, disp_bracket, inl_dollar, inl_paren = m.groups()
        if inline_code is not None:
            safe_code = _neutralize_emoticons_html(html.escape(inline_code, quote=False))
            out.append(f"<code>{safe_code}</code>")
        elif disp_dollar is not None or disp_bracket is not None:
            body = disp_dollar if disp_dollar is not None else disp_bracket
            out.append(r"\[" + _fix_math_body(body) + r"\]")
        else:
            body = inl_dollar if inl_dollar is not None else (inl_paren or "")
            out.append(r"\(" + _fix_math_body(body) + r"\)")
        pos = m.end()

    if pos < len(cleaned):
        out.append(_format_plain_segment(cleaned[pos:]))
    return "".join(out)


def _text_to_html(text: str) -> str:
    """Chuyển văn bản nhiều dòng (code fence, công thức, text) sang HTML tương thích mọi Moodle."""
    cleaned = _strip_xml_control_chars(text).strip()
    if not cleaned:
        return "<p></p>"

    parts: list[str] = []
    pos = 0

    def _append_text_block(block: str) -> None:
        raw_lines = block.strip("\r\n").splitlines()
        if not any(ln.strip() for ln in raw_lines):
            return
        html_lines: list[str] = []
        for ln in raw_lines:
            stripped_ln = ln.lstrip(" ")
            indent = len(ln) - len(stripped_ln)
            prefix = "&nbsp;" * indent if indent >= 2 else ""
            html_lines.append(prefix + _format_inline_html(stripped_ln))
        parts.append(f"<p>{'<br/>'.join(html_lines)}</p>")

    for m in _FENCED_CODE_RE.finditer(cleaned):
        if m.start() > pos:
            _append_text_block(cleaned[pos : m.start()])
        code_body = m.group(1).strip("\r\n")
        safe_code = _neutralize_emoticons_html(html.escape(code_body, quote=False))
        parts.append(f"<pre><code>{safe_code}</code></pre>")
        pos = m.end()

    if pos < len(cleaned):
        _append_text_block(cleaned[pos:])

    if not parts:
        return "<p></p>"
    return f'<div class="nolink">{"".join(parts)}</div>'


def _make_question_name(prefix: str, raw_question: str, max_len: int = 58) -> str:
    """Tạo tên câu hỏi ngắn gọn dạng plain-text, không cắt dở công thức LaTeX hay chứa backtick."""
    cleaned = _strip_xml_control_chars(raw_question).strip()
    line = (cleaned.splitlines() or [""])[0]
    line = line.replace("$", "").replace("`", "")
    line = re.sub(r"\\(left|right|frac|cdot|Rightarrow)\b", " ", line)
    line = re.sub(r"[{}\\]", "", line)
    line = re.sub(r"\s+", " ", line).strip(" .,:;-")
    if len(line) > max_len:
        cut = line[:max_len].rsplit(" ", 1)[0].strip(" .,:;-")
        line = (cut or line[:max_len]) + "..."
    return f"{prefix} - {line}" if line else prefix


def _add_cdata_html(
    parent: ET.Element,
    tag: str,
    html_body: str,
    attrs: dict[str, str] | None = None,
) -> ET.Element:
    el = ET.SubElement(parent, tag, attrs or {})
    txt = ET.SubElement(el, "text")
    txt.text = html_body
    return el


def _add_tags(parent: ET.Element, tag_names: list[str]) -> None:
    clean = [_strip_xml_control_chars(t).strip() for t in tag_names if t and _strip_xml_control_chars(t).strip()]
    if not clean:
        return
    tags_el = ET.SubElement(parent, "tags")
    for t in clean:
        tag_el = ET.SubElement(tags_el, "tag")
        ET.SubElement(tag_el, "text").text = t


def export_moodle_xml(pack: ExamPack, out_path: Path) -> Path:
    """Xuất ExamPack (Quiz giữa kỳ + Tự luận cuối kỳ) sang file Moodle XML chuẩn."""
    root = ET.Element("quiz")
    code = _strip_xml_control_chars(pack.course_code).strip()

    def _add_category(cat_path: str) -> None:
        q = ET.SubElement(root, "question", {"type": "category"})
        cat = ET.SubElement(q, "category")
        ET.SubElement(cat, "text").text = cat_path

    # 1. Quiz giữa kỳ (multichoice) — gom chung 1 danh mục để Moodle hiển thị đủ tất cả câu
    labels = ("A", "B", "C", "D")
    if pack.quiz:
        _add_category(f"$course$/top/{code}/Giữa kỳ - Trắc nghiệm")
        for q in sorted(pack.quiz, key=lambda item: (item.chapter, item.number)):
            q_el = ET.SubElement(root, "question", {"type": "multichoice"})
            name_el = ET.SubElement(q_el, "name")
            ET.SubElement(name_el, "text").text = _make_question_name(
                f"[{code}][Ch.{q.chapter}] Câu {q.number}", q.question
            )

            _add_cdata_html(q_el, "questiontext", _text_to_html(q.question), {"format": "html"})
            fb_parts = [_text_to_html(q.explanation)]
            if q.sources:
                src_text = html.escape(_strip_xml_control_chars(", ".join(q.sources)))
                fb_parts.append(f'<p class="nolink"><em>Nguồn giáo trình: {src_text}</em></p>')
            _add_cdata_html(q_el, "generalfeedback", "".join(fb_parts), {"format": "html"})
            ET.SubElement(q_el, "defaultgrade").text = "1.0"
            ET.SubElement(q_el, "penalty").text = "0.3333333"
            ET.SubElement(q_el, "hidden").text = "0"
            ET.SubElement(q_el, "single").text = "true"
            ET.SubElement(q_el, "shuffleanswers").text = "true"
            ET.SubElement(q_el, "answernumbering").text = "abc"
            ET.SubElement(q_el, "showstandardinstruction").text = "0"

            for idx, opt in enumerate(q.options[:4]):
                lbl = labels[idx] if idx < len(labels) else ""
                frac = "100" if lbl == q.answer else "0"
                ans_el = _add_cdata_html(
                    q_el, "answer", _text_to_html(opt), {"fraction": frac, "format": "html"}
                )
                _add_cdata_html(ans_el, "feedback", "", {"format": "html"})

            _add_tags(q_el, [q.clo_code, q.bloom_level, q.question_type, f"Chuong-{q.chapter}"])

    # 2. Tự luận cuối kỳ (essay) — gom chung 1 danh mục, kèm đáp án mẫu & barem cho giảng viên
    if pack.written:
        _add_category(f"$course$/top/{code}/Cuối kỳ - Tự luận")
        for w in sorted(pack.written, key=lambda item: (item.chapter, item.number)):
            w_el = ET.SubElement(root, "question", {"type": "essay"})
            name_el = ET.SubElement(w_el, "name")
            ET.SubElement(name_el, "text").text = _make_question_name(
                f"[{code}][Ch.{w.chapter}] Tự luận {w.number}", w.question
            )

            _add_cdata_html(w_el, "questiontext", _text_to_html(w.question), {"format": "html"})
            _add_cdata_html(w_el, "generalfeedback", "", {"format": "html"})
            ET.SubElement(w_el, "defaultgrade").text = f"{w.points:g}"
            ET.SubElement(w_el, "penalty").text = "0"
            ET.SubElement(w_el, "hidden").text = "0"
            ET.SubElement(w_el, "responseformat").text = "editorfilepicker"
            ET.SubElement(w_el, "responserequired").text = "1"
            ET.SubElement(w_el, "responsefieldlines").text = "15"
            ET.SubElement(w_el, "attachments").text = "-1"
            ET.SubElement(w_el, "attachmentsrequired").text = "0"
            ET.SubElement(w_el, "maxbytes").text = "0"

            rubric_lis = "".join(f"<li>{_format_inline_html(pt.strip())}</li>" for pt in w.rubric_points)
            src_html = (
                f"<p><em>Nguồn giáo trình: {html.escape(_strip_xml_control_chars(', '.join(w.sources)))}</em></p>"
                if w.sources else ""
            )
            grader_html = (
                f'<div class="nolink">'
                f"<h4>Đáp án mẫu</h4>{_text_to_html(w.sample_answer)}"
                f"<h4>Barem chấm điểm</h4><ul>{rubric_lis}</ul>{src_html}"
                f"</div>"
            )
            _add_cdata_html(w_el, "graderinfo", grader_html, {"format": "html"})
            _add_cdata_html(w_el, "responsetemplate", "", {"format": "html"})

            _add_tags(w_el, [w.clo_code, w.bloom_level, w.question_type, f"Chuong-{w.chapter}"])

    ET.indent(root, space="  ")
    xml_bytes = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(xml_bytes)
    return out_path


def main() -> None:
    ap = argparse.ArgumentParser(description="Xuất ngân hàng câu hỏi sang định dạng Moodle XML.")
    ap.add_argument("exam_json", help="Đường dẫn file đề thi JSON (vd: outputs/IT4172/IT4172_exam.json)")
    ap.add_argument("--out", help="Đường dẫn file .xml đầu ra (mặc định: <cùng thư mục>/<MÃ>_moodle_questions.xml)")
    args = ap.parse_args()

    exam_path = Path(args.exam_json)
    pack = ExamPack.model_validate(json.loads(exam_path.read_text(encoding="utf-8")))
    out_path = Path(args.out) if args.out else (exam_path.parent / f"{pack.course_code}_moodle_questions.xml")
    xml_out = export_moodle_xml(pack, out_path)
    print(f"Đã tạo Moodle XML: {xml_out}")


if __name__ == "__main__":
    main()
