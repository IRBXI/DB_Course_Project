from collections.abc import Mapping
from typing import Any


def validation_message(error: Mapping[str, Any]) -> str:
    # Never echo the submitted value or a validator's raw exception.
    kind = error["type"]
    location = error["loc"]
    if kind == "json_invalid":
        return "Проверьте синтаксис JSON в теле запроса."
    if kind == "extra_forbidden":
        return "В запросе есть лишнее поле. Проверьте список допустимых полей."
    if location == ("body",):
        return "Передайте тело запроса в формате JSON."

    field = ".".join(map(str, location[1:])) or "запрос"
    label = {
        "password": "Пароль",
        "email": "Адрес электронной почты",
        "display_name": "Имя пользователя",
    }.get(field, f"Поле «{field}»")
    limits = error.get("ctx", {})
    if kind == "missing":
        return f"{label} — обязательное поле."
    if kind == "string_type":
        return f"{label} нужно передать строкой."
    if kind == "string_too_short" and limits.get("min_length") == 1:
        return f"{label} не может быть пустым."
    if field == "password":
        if kind == "string_too_short":
            return f"Пароль должен содержать не менее {limits['min_length']} символов."
        if kind == "string_too_long":
            return f"Пароль должен содержать не более {limits['max_length']} символов."
    if kind == "string_too_long":
        return f"{label} — максимум {limits['max_length']} символов."
    if field == "email":
        return "Введите корректный адрес электронной почты, например user@example.com."
    return f"Проверьте значение поля «{field}»."
