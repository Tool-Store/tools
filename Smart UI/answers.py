"""Checks what people enter before it is saved."""

import math
import re
from datetime import date, time
from typing import Any

from blocks import CHOICE_INPUTS, NUMERIC_INPUTS, InputBlock
from constants import DEFAULT_MAX_RATING, MAX_ANSWER_CHARS, MAX_LONG_ANSWER_CHARS
from recipe import Recipe

Answer = bool | int | float | str | list[str]

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_PHONE = re.compile(r"\+?[\d\s().-]{6,20}")


def check_answers(recipe: Recipe, answers: dict[str, Any]) -> dict[str, Answer]:
    """Clean answers in field order; raises ValueError naming the first field that is wrong."""
    unknown = answers.keys() - {field.id for field in recipe.inputs}
    if unknown:
        raise ValueError(f"This app has no field called {', '.join(sorted(unknown))}.")
    hideable = recipe.optional_when_hidden
    checked = {}
    for field in recipe.inputs:
        answer = _check_answer(field, answers.get(field.id))
        if answer is not None:
            checked[field.id] = answer
        elif field.required and field.id not in hideable and field.input_type != "switch":
            raise ValueError(f"{field.label} is required.")
    if not checked:
        raise ValueError("Fill in at least one field.")
    return checked


def check_values(recipe: Recipe, values: dict[str, Any]) -> dict[str, Answer]:
    """Current values of inputs and variables. They may be half typed, so only names, types and size are checked."""
    unknown = values.keys() - {field.id for field in recipe.inputs} - recipe.variables.keys()
    if unknown:
        raise ValueError(f"This app has no value called {', '.join(sorted(unknown))}.")
    for name, value in values.items():
        parts = value if isinstance(value, list) else [value]
        if not all(isinstance(part, str | int | float) for part in parts) or len(str(value)) > MAX_LONG_ANSWER_CHARS:
            raise ValueError(f"The value of {name} can't be saved.")
    return values


def _check_answer(field: InputBlock, value: Any) -> Answer | None:
    if value is None or value == [] or (isinstance(value, str) and not value.strip()):
        return None
    if field.input_type == "switch":
        return _check_switch(field, value)
    if field.input_type in CHOICE_INPUTS:
        return _check_choice(field, value)
    text = str(value).strip()
    if field.input_type in NUMERIC_INPUTS:
        return _check_number(field, text)
    return _check_text(field, text)


def _check_switch(field: InputBlock, value: Any) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field.label} must be true or false.")
    return value


def _check_choice(field: InputBlock, value: Any) -> str | list[str]:
    chosen = value if isinstance(value, list) else [value]
    if any(option not in field.options for option in chosen):
        raise ValueError(f"{field.label} must be one of: {', '.join(field.options)}.")
    if field.input_type == "multi_choice":
        return [option for option in field.options if option in chosen]
    if len(chosen) != 1:
        raise ValueError(f"{field.label} takes one option.")
    return chosen[0]


def _check_number(field: InputBlock, text: str) -> int | float:
    try:
        number = float(text)
    except ValueError:
        number = math.nan
    if not math.isfinite(number):
        raise ValueError(f"{field.label} must be a number.")
    is_rating = field.input_type == "rating"
    low = 1 if is_rating else field.min_value
    high = field.max_value or DEFAULT_MAX_RATING if is_rating else field.max_value
    if low is not None and number < low:
        raise ValueError(f"{field.label} must be {low:g} or more.")
    if high is not None and number > high:
        raise ValueError(f"{field.label} must be {high:g} or less.")
    return int(number) if number.is_integer() else number


def _check_text(field: InputBlock, text: str) -> str:
    limit = MAX_LONG_ANSWER_CHARS if field.input_type == "long_text" else MAX_ANSWER_CHARS
    if len(text) > limit:
        raise ValueError(f"{field.label} is too long; the limit is {limit} characters.")
    if field.input_type == "email" and not _EMAIL.fullmatch(text):
        raise ValueError(f"{field.label} must be an email address, like name@example.com.")
    if field.input_type == "phone" and not _PHONE.fullmatch(text):
        raise ValueError(f"{field.label} must be a phone number.")
    if field.input_type == "date":
        _check_iso(field, text, date, "a date, like 2027-01-31")
    if field.input_type == "time":
        _check_iso(field, text, time, "a time, like 18:30")
    return text


def _check_iso(field: InputBlock, text: str, kind: type[date] | type[time], example: str) -> None:
    try:
        kind.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field.label} must be {example}.") from None
