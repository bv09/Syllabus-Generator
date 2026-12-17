"""Kiểm thử xuất ngân hàng câu hỏi sang định dạng Moodle XML."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from src.gen_exam import ExamPack, QuizQuestion, WrittenQuestion
from src.moodle_export import export_moodle_xml


def test_export_moodle_xml_multichoice_essay_and_code_escape(tmp_path: Path):
    pack = ExamPack(
        course_code="IT3170",
        course_title="Thuật toán ứng dụng",
        quiz=[
            QuizQuestion(
                number=1,
                chapter=1,
                clo_code="CLO1",
                bloom_level="apply",
                question_type="applied",
                question="Cho std::vector<int> v = {1, 2}; độ phức tạp $O(1)$ của push_back?",
                options=["$O(1)$ amortized", "O(n)", "O(log n)", "O(n^2)"],
                answer="A",
                explanation="push_back tăng dung lượng theo cấp số nhân $$T(n) = O(1)$$.",
                sources=["week1:0"],
            )
        ],
        written=[
            WrittenQuestion(
                number=1,
                chapter=2,
                clo_code="CLO2",
                bloom_level="analyze",
                question_type="applied",
                points=5.0,
                question="Cho bộ lọc tương tự có hàm truyền đạt $H(s) = \\frac{1}{(s+1)(s+2)}$ và $\\delta_1 = \\\\delta_2$.",
                sample_answer="Thay $$\\Omega_p = \\frac{\\omega_p}{T}$$ và kiểm tra $H(s)$.",
                rubric_points=[
                    "Tính đúng $\\delta_1 = \\\\delta_2 = 0.1$ (3đ)",
                    "Kết luận $H(Z)$ (2đ)",
                ],
                sources=["week6:2"],
            )
        ],
    )
    out_xml = tmp_path / "IT3170_moodle_questions.xml"
    export_moodle_xml(pack, out_xml)
    assert out_xml.is_file()

    root = ET.fromstring(out_xml.read_text(encoding="utf-8"))
    assert root.tag == "quiz"
    cats = [q.findtext("category/text") for q in root.findall("question[@type='category']")]
    assert cats == [
        "$course$/top/IT3170/Giữa kỳ - Trắc nghiệm",
        "$course$/top/IT3170/Cuối kỳ - Tự luận",
    ]

    mcq = root.find("question[@type='multichoice']")
    assert mcq is not None
    q_html = mcq.findtext("questiontext/text")
    assert "std::vector&lt;int&gt;" in q_html
    assert r"\(O(1)\)" in q_html
    assert "$O(1)$" not in q_html
    assert 'class="nolink"' in q_html
    ans_fracs = [a.attrib["fraction"] for a in mcq.findall("answer")]
    assert ans_fracs == ["100", "0", "0", "0"]
    assert r"\(O(1)\)" in mcq.find("answer").findtext("text")
    fb_html = mcq.findtext("generalfeedback/text")
    assert r"\[T( n ) = O(1)\]" in fb_html
    assert "week1:0" in fb_html
    tags = [t.text for t in mcq.findall("tags/tag/text")]
    assert {"CLO1", "apply", "applied", "Chuong-1"} <= set(tags)

    essay = root.find("question[@type='essay']")
    assert essay is not None
    essay_name = essay.findtext("name/text")
    assert "$" not in essay_name
    assert r"\frac" not in essay_name
    assert essay.findtext("defaultgrade") == "5"
    essay_q = essay.findtext("questiontext/text")
    assert r"\(H(s) = \frac{1}{(s+1)(s+2)}\)" in essay_q
    assert r"\(\delta_1 = \delta_2\)" in essay_q
    grader_html = essay.findtext("graderinfo/text")
    assert r"\[\Omega_p = \frac{\omega_p}{T}\]" in grader_html
    assert r"\(H(s)\)" in grader_html
    assert r"\(\delta_1 = \delta_2 = 0.1\)" in grader_html
    assert r"\(H(Z)\)" in grader_html


def test_export_moodle_xml_neutralizes_emoticons_code_blocks_bare_latex_and_ctrl_chars(tmp_path: Path):
    pack = ExamPack(
        course_code="IT4172",
        course_title="Xử lý tín hiệu & Thuật toán",
        quiz=[
            QuizQuestion(
                number=1,
                chapter=1,
                clo_code="CLO1",
                bloom_level="apply",
                question_type="applied",
                question=(
                    "Cho tín hiệu x(n) = [2, 1, 1, 2] và y(y), cùng công thức $y(n) = x(-n)$.\x00\n"
                    "```cpp\n"
                    "#include <bits/stdc++.h>\n"
                    "int f(int n) {\n"
                    "    if (n) return n;\n"
                    "}\n"
                    "```"
                ),
                options=[
                    "Dùng `S.upper_bound(x)` và $\\sqrt{2} \\approx 1.414$",
                    "Sai x(n)",
                    "Sai y(y)",
                    "Không có",
                ],
                answer="A",
                explanation="Giá trị \\sqrt{2} \\approx 1.414 và hệ số e^{-j\\pi/2} cho x(n).\x0c",
                sources=["book:1"],
            )
        ],
        written=[],
    )
    out_xml = tmp_path / "IT4172_edge_moodle.xml"
    export_moodle_xml(pack, out_xml)

    xml_text = out_xml.read_text(encoding="utf-8")
    assert "\x00" not in xml_text
    assert "\x0c" not in xml_text
    root = ET.fromstring(xml_text)

    mcq = root.find("question[@type='multichoice']")
    assert mcq is not None
    assert "`" not in mcq.findtext("name/text")

    q_html = mcq.findtext("questiontext/text")
    assert 'class="nolink"' in q_html
    assert "x(<span>n</span>)" in q_html
    assert "y(<span>y</span>)" in q_html
    assert r"\(y( n ) = x(-n)\)" in q_html
    assert "<pre><code>" in q_html
    assert "#include &lt;bits/stdc++.h&gt;" in q_html
    assert "if (<span>n</span>) return n;" in q_html
    assert "```" not in q_html
    assert "(n)" not in q_html
    assert "(y)" not in q_html

    opt_a = mcq.find("answer").findtext("text")
    assert "<code>S.upper_bound(x)</code>" in opt_a
    assert r"\(\sqrt{2} \approx 1.414\)" in opt_a

    fb_html = mcq.findtext("generalfeedback/text")
    assert "√(2) ≈ 1.414" in fb_html
    assert "π" in fb_html
    assert "x(<span>n</span>)" in fb_html
    assert "(n)" not in fb_html
