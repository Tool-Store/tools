import pytest
from pydantic import ValidationError

from recipe import Recipe

CHOICE = {"type": "input", "id": "stage", "label": "Stage", "input_type": "dropdown", "options": ["To do", "Done"]}
NAME = {"type": "input", "id": "name", "label": "Name"}
SAVE = {"type": "button", "label": "Save"}


def _recipe(*blocks: dict, **settings) -> Recipe:
    return Recipe(title="Test", blocks=blocks, **settings)


@pytest.mark.parametrize(
    ("blocks", "settings", "message"),
    [
        ([NAME, NAME], {}, "its own id"),
        ([NAME], {"variables": {"name": 1}}, "its own id"),
        ([], {}, "at least 1"),
        ([{**NAME, "id": "class"}], {}, "special meaning"),
        ([{**NAME, "id": "total"}], {}, "special meaning"),
        ([SAVE], {}, "the app has none"),
        ([{"type": "button", "label": "Go", "action": "set", "set": {"step": 2}}], {}, "sets 'step'"),
        ([{"type": "text", "text": "Hi {who}"}], {}, "'who' is not an input id"),
        ([{"type": "entries", "title": "All"}], {}, "has no inputs"),
        ([NAME, {"type": "entries", "title": "All", "view": "board", "group_by": "name"}], {}, "dropdown or choice"),
        ([NAME, {"type": "chart", "kind": "pie", "title": "Votes", "group_by": "vote"}], {}, "not an input id"),
        (
            [CHOICE, {"type": "chart", "kind": "bar", "title": "Sum", "group_by": "stage", "add_up": "stage"}],
            {},
            "not a numeric input",
        ),
        ([{"type": "card", "blocks": [{"type": "text", "text": "x"}] * 80}], {}, "the limit is 80"),
    ],
)
def test_apps_that_cannot_work_are_refused(blocks, settings, message):
    with pytest.raises(ValidationError, match=message):
        _recipe(*blocks, **settings)


def test_inputs_and_formulas_are_found_at_every_level():
    row = {"type": "row", "blocks": [NAME, {"type": "text", "text": "{length(name)}"}]}
    tabs = {
        "type": "tabs",
        "tabs": [{"label": "A", "blocks": [{"type": "card", "blocks": [row]}]}, {"label": "B", "blocks": [CHOICE]}],
    }
    recipe = _recipe(tabs)
    assert [field.id for field in recipe.inputs] == ["name", "stage"]
    assert list(recipe.compile_formulas()) == ["length(name)"]


def test_an_input_inside_a_hidden_block_is_optional():
    recipe = _recipe(CHOICE, {"type": "card", "show_if": "stage == 'Done'", "blocks": [NAME]})
    assert recipe.optional_when_hidden == {"name"}
