import pytest

from recipe import Recipe
from visitor_page import make_visitor_page, without_entries


def test_private_sharing_drops_emptied_groups_and_refuses_forms_that_follow_entries(poker):
    entries = {"type": "entries", "title": "Players"}
    tabs = {"type": "tabs", "tabs": [{"label": "Join", "blocks": poker["blocks"]}, {"label": "List", "blocks": [entries]}]}
    private = without_entries(Recipe(**{**poker, "blocks": [tabs, {"type": "card", "blocks": [entries]}]}))
    assert len(private.blocks) == 1
    assert [tab.label for tab in private.blocks[0].tabs] == ["Join"]

    poker["blocks"][-1]["disabled_if"] = "total('seats') > 5"
    with pytest.raises(ValueError, match="visitors must be able to see them"):
        without_entries(Recipe(**poker))


def test_field_rules_tell_the_dev_api_what_to_check(poker):
    poker["blocks"][2]["show_if"] = "length(name) > 0"
    poker["blocks"].insert(0, {"type": "input", "id": "stars", "label": "Stars", "input_type": "rating"})
    fields = {field["id"]: field for field in make_visitor_page(Recipe(**poker), shows_entries=False).fields}
    assert (fields["stars"]["min_value"], fields["stars"]["max_value"]) == (1, 5)
    assert fields["name"]["required"] and fields["name"]["max_chars"] == 500
    # The page may hide it, and then it can't be filled in.
    assert not fields["seats"]["required"]
    assert not fields["note"]["required"] and fields["note"]["max_chars"] == 2000
