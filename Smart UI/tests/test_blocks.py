import pytest
from pydantic import TypeAdapter, ValidationError

from blocks import Block, InputBlock


def _input(**field) -> InputBlock:
    return InputBlock(**{"type": "input", "id": "field", "label": "Field", **field})


def _block(**block):
    return TypeAdapter(Block).validate_python(block)


@pytest.mark.parametrize(
    "wording",
    [
        {"label": "Password"},
        {"label": "Pass code"},
        {"id": "user_password"},
        {"id": "cardnumber"},
        {"label": "Card number"},
        {"label": "CVV"},
        {"label": "One-time code"},
        {"label": "UPI PIN"},
        {"placeholder": "Your credit card"},
    ],
)
def test_secret_fields_are_refused(wording):
    with pytest.raises(ValidationError, match="does not collect"):
        _input(**wording)


@pytest.mark.parametrize("label", ["PIN code", "Business card design", "Passport name", "Boarding pass seat"])
def test_ordinary_fields_are_not_mistaken_for_secrets(label):
    assert _input(label=label).label == label


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ({"input_type": "dropdown"}, "options are needed"),
        ({"options": ["A"]}, "options are needed"),
        ({"min_value": 1}, "only work with"),
        ({"input_type": "number", "min_value": 9, "max_value": 1}, "above its max_value"),
        ({"input_type": "slider", "min_value": 1}, "needs min_value and max_value"),
        ({"input_type": "rating", "max_value": 50}, "2 to 10 stars"),
    ],
)
def test_inputs_that_cannot_work_are_refused(field, message):
    with pytest.raises(ValidationError, match=message):
        _input(**field)


@pytest.mark.parametrize(
    ("block", "message"),
    [
        ({"type": "chart", "kind": "bar", "title": "Sales"}, "needs either"),
        (
            {"type": "chart", "kind": "bar", "title": "Sales", "labels": ["A", "B"], "series": [{"name": "S", "values": [1]}]},
            "one value per label",
        ),
        ({"type": "table", "columns": ["A", "B"], "rows": [["1"]]}, "one cell per column"),
        ({"type": "button", "label": "Go", "action": "set"}, "needs 'set'"),
        ({"type": "button", "label": "Go", "action": "open_link", "link": "javascript:alert(1)"}, "pattern"),
        ({"type": "map"}, "map"),
    ],
)
def test_other_blocks_that_cannot_work_are_refused(block, message):
    with pytest.raises(ValidationError, match=message):
        _block(**block)


def test_a_block_lists_every_formula_it_uses():
    button = _block(type="button", label="{a} left", action="send_to_chat", message="Got {b}", show_if="c", disabled_if="d")
    assert sorted(button.formulas()) == ["a", "b", "c", "d"]
