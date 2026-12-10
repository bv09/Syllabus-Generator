import src.rag
from src.rag import Chunk, Retriever


def make():
    return Retriever([
        Chunk("a:0", "Cormen Introduction to Algorithms MIT Press 2022", src.rag.REFERENCE, "ref"),
        Chunk("b:0", "Chương 7 Sắp xếp: merge sort, quick sort, heap sort", src.rag.SYLLABUS, "s", course="IT3011"),
        Chunk("c:0", "Chương 5 Mạng máy tính: giao thức TCP", src.rag.SYLLABUS, "s2", course="IT3080"),
    ])


def test_bm25_finds_vietnamese_topic():
    hits = make().search("sắp xếp quick sort", k=2)
    assert hits[0].chunk.id == "b:0"


def test_kind_filter_and_course_exclusion():
    r = make()
    assert all(h.chunk.kind == src.rag.REFERENCE for h in r.search("algorithms", kinds={src.rag.REFERENCE}))
    assert not [h for h in r.search("sắp xếp", exclude_course="IT3011") if h.chunk.course == "IT3011"]


def test_dense_fusion_runs_with_fake_embedder():
    fake = lambda texts: [[float(len(t) % 7), 1.0] for t in texts]
    assert make().__class__(make().chunks, embed_fn=fake).search("sắp xếp", k=2)


def test_course_filter_keeps_own_books_excludes_own_syllabus_and_other_courses():
    r = Retriever([
        Chunk("b4172:0", "Xử lý tín hiệu rời rạc biến đổi Z", src.rag.GENERAL, "book.pdf", course="IT4172"),
        Chunk("s4172:0", "Xử lý tín hiệu rời rạc đề cương mẫu", src.rag.SYLLABUS, "mau.docx", course="IT4172"),
        Chunk("plo:0", "Xử lý tín hiệu chuẩn đầu ra PLO 01", "plo", "plo.txt", course=None),
        Chunk("b3011:0", "Xử lý tín hiệu cấu trúc dữ liệu", src.rag.GENERAL, "dsa.pdf", course="IT3011"),
    ])
    hits = r.search("Xử lý tín hiệu", k=10, course="IT4172", exclude_syllabus_course="IT4172")
    ids = {h.chunk.id for h in hits}
    assert ids == {"b4172:0", "plo:0"}
