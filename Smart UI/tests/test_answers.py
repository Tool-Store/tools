import pytest

from answers import check_answers, check_values
from recipe import Recipe


def _recipe(**field) -> Recipe:
    return Recipe(title="Test", blocks=[{"type": "input", "id": "field", "label": "Field", **field}])


def test_answers_are_cleaned_and_kept_in_field_order(poker):
    answers = check_answers(Recipe(**poker), {"seats": "2", "name": " Ravi ", "note": ""})
    assert list(answers.items()) == [("name", "Ravi"), ("seats", 2)]


@pytest.mark.parametrize(
    ("answers", "message"),
    [
        ({"seats": 2}, "Your name is required"),
        ({"name": "   ", "seats": 2}, "Your name is required"),
        ({"name": "Ravi", "seats": 0}, "1 or more"),
        ({"name": "Ravi", "seats": 5}, "4 or less"),
        ({"name": "Ravi", "seats": "two"}, "must be a number"),
        ({"name": "Ravi", "seats": "nan"}, "must be a number"),
        ({"name": "Ravi", "seats": 2, "admin": "yes"}, "no field called admin"),
        ({"name": "x" * 501, "seats": 2}, "too long"),
    ],
)
def test_wrong_answers_are_refused(poker, answers, message):
    with pytest.raises(ValueError, match=message):
        check_answers(Recipe(**poker), answers)


@pytest.mark.parametrize(
    ("field", "good", "bad"),
    [
        ({"input_type": "email"}, "a@b.co", "a@b"),
        ({"input_type": "phone"}, "+91 98765 43210", "call me"),
        ({"input_type": "date"}, "2027-01-31", "31/01/2027"),
        ({"input_type": "time"}, "18:30", "half six"),
        ({"input_type": "dropdown", "options": ["A", "B"]}, "B", "C"),
        ({"input_type": "multi_choice", "options": ["A", "B"]}, ["A", "B"], ["A", "C"]),
        ({"input_type": "rating"}, 5, 6),
        ({"input_type": "switch"}, False, "yes"),
    ],
)
def test_each_input_type_is_checked(field, good, bad):
    recipe = _recipe(**field)
    assert check_answers(recipe, {"field": good}) == {"field": good}
    with pytest.raises(ValueError, match="must be"):
        check_answers(recipe, {"field": bad})


def test_an_entry_with_nothing_filled_in_is_refused():
    with pytest.raises(ValueError, match="at least one field"):
        check_answers(_recipe(required=False), {})


def test_only_known_and_reasonably_sized_values_are_remembered(poker):
    recipe = Recipe(**poker, variables={"step": 1})
    assert check_values(recipe, {"step": 2, "name": "Ra"}) == {"step": 2, "name": "Ra"}
    for wrong in ({"other": 1}, {"step": {"deep": 1}}, {"name": "x" * 5000}):
        with pytest.raises(ValueError):
            check_values(recipe, wrong)
