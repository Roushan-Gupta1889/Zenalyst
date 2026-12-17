from decimal import Decimal

from factories import col

from app.domain.activation import refusal_reasons, shared_numeric_meanings, view_name


def test_view_name_is_a_stable_hash_never_client_text():
    name = view_name("green_valley", "exam_marks")
    assert name == view_name("green_valley", "exam_marks")
    assert name.startswith("a_") and len(name) == 42 and "exam" not in name


def test_long_names_never_collide():
    long_a, long_b = "d" * 62 + "a", "d" * 62 + "b"  # differ only after PostgreSQL's 63-byte cut
    assert view_name("green_valley", long_a) != view_name("green_valley", long_b)
    assert view_name("green_valley", "x") != view_name("sunrise", "x")


def test_shared_numeric_meanings():
    old = [col("Code", "student_id"), col("Marks", "marks", "integer"), col("Max", "max_marks", "integer")]
    new = [col("Code", "student_id"), col("Marks", "marks", "decimal"), col("Max", "max_marks", "text")]
    assert shared_numeric_meanings(old, new) == ["marks"]


def test_refusal_reasons():
    assert refusal_reasons(0, {"marks": (Decimal("78"), Decimal("78.0"))}) == []  # whole numbers are valid decimals
    assert refusal_reasons(0, {"marks": (None, None)}) == []
    reasons = refusal_reasons(2, {"marks": (Decimal(100), Decimal(90))})
    assert len(reasons) == 2 and "2 row(s)" in reasons[0] and "'marks'" in reasons[1]
