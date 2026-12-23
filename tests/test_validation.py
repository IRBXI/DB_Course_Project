import pytest

from app.api.validation import validation_message


@pytest.mark.parametrize(
    "field, kind, ctx, expected",
    [
        ("password", "string_too_short", {"min_length": 12}, "не менее 12 символов"),
        ("password", "string_too_long", {"max_length": 1024}, "не более 1024 символов"),
        ("password", "missing", {}, "обязательное поле"),
        ("email", "string_pattern_mismatch", {}, "user@example.com"),
        ("display_name", "string_too_short", {"min_length": 1}, "не может быть пустым"),
    ],
)
def test_validation_message(field, kind, ctx, expected):
    message = validation_message(
        {"loc": ("body", field), "type": kind, "ctx": ctx, "input": "private-value"}
    )
    assert expected in message
    assert "private-value" not in message
