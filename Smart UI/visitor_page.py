"""The copy of an app that people with a share link get, without anything its owner keeps private."""

from typing import Any

from pydantic import BaseModel

from blocks import Block, ButtonBlock, CardBlock, ChartBlock, EntriesBlock, InputBlock, RowBlock, TabsBlock
from constants import DEFAULT_MAX_RATING, MAX_ANSWER_CHARS, MAX_LONG_ANSWER_CHARS
from formulas import Tree, uses_entries
from recipe import Recipe


class VisitorPage(BaseModel):
    recipe: Recipe
    formulas: dict[str, Tree]
    fields: list[dict[str, Any]]


def make_visitor_page(recipe: Recipe, *, shows_entries: bool) -> VisitorPage:
    """Raises ValueError when the app can't work without its entries and they are private."""
    shown = recipe if shows_entries else without_entries(recipe)
    hideable = shown.optional_when_hidden
    return VisitorPage(
        recipe=shown,
        formulas=shown.compile_formulas(),
        fields=[_field_rules(field, can_be_hidden=field.id in hideable) for field in shown.inputs],
    )


def _field_rules(field: InputBlock, *, can_be_hidden: bool) -> dict[str, Any]:
    """What the Dev API checks, because visitors send their answers straight to it."""
    is_rating = field.input_type == "rating"
    return {
        "id": field.id,
        "label": field.label,
        "input_type": field.input_type,
        "required": field.required and not can_be_hidden and field.input_type != "switch",
        "options": field.options,
        "min_value": 1 if is_rating else field.min_value,
        "max_value": field.max_value or DEFAULT_MAX_RATING if is_rating else field.max_value,
        "max_chars": MAX_LONG_ANSWER_CHARS if field.input_type == "long_text" else MAX_ANSWER_CHARS,
    }


def without_entries(recipe: Recipe) -> Recipe:
    """The app without anything that shows or is worked out from saved entries."""
    blocks = _private_blocks(recipe.blocks, recipe.compile_formulas())
    if not blocks:
        raise ValueError("This app only shows saved entries, so there is nothing to share unless visitors can see them.")
    # Not checked again: taking blocks out can leave fewer than the assistant must send, such as a single tab.
    return recipe.model_copy(update={"blocks": blocks})


def _private_blocks(blocks: list[Block], trees: dict[str, Tree]) -> list[Block]:
    kept = []
    for block in blocks:
        if _reveals_entries(block, trees):
            continue
        if isinstance(block, RowBlock | CardBlock):
            block = block.model_copy(update={"blocks": _private_blocks(block.blocks, trees)})
            if not block.blocks:
                continue
        elif isinstance(block, TabsBlock):
            tabs = [tab.model_copy(update={"blocks": _private_blocks(tab.blocks, trees)}) for tab in block.tabs]
            block = block.model_copy(update={"tabs": [tab for tab in tabs if tab.blocks]})
            if not block.tabs:
                continue
        kept.append(block)
    return kept


def _reveals_entries(block: Block, trees: dict[str, Tree]) -> bool:
    if isinstance(block, EntriesBlock) or (isinstance(block, ChartBlock) and block.group_by):
        return True
    sources = block.formulas()
    if isinstance(block, ButtonBlock):
        sources = sources + [value for value in block.set.values() if isinstance(value, str)]
    if not any(uses_entries(trees[source]) for source in sources):
        return False
    if isinstance(block, InputBlock | ButtonBlock | RowBlock | CardBlock | TabsBlock):
        raise ValueError(
            "Part of this app changes with its saved entries, so visitors must be able to see them. "
            "Share it with visitors_see_entries on, or change the app first."
        )
    return True
