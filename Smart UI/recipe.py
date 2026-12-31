"""A whole app: its blocks and variables, and the rules that connect them."""

from collections.abc import Iterator
from keyword import iskeyword
from typing import Literal, Self

from pydantic import Field, model_validator

from blocks import (
    NUMERIC_INPUTS,
    Block,
    ButtonBlock,
    CardBlock,
    ChartBlock,
    EntriesBlock,
    FieldId,
    InputBlock,
    Label,
    RowBlock,
    Scalar,
    Strict,
    TabsBlock,
)
from constants import MAX_BLOCKS, MAX_TITLE_CHARS, MAX_VARIABLES
from formulas import FUNCTIONS, FormulaCompiler, Tree

Accent = Literal["blue", "teal", "green", "orange", "red", "violet"]


class Recipe(Strict):
    """Everything needed to draw one app."""

    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARS)
    responses_title: Label = "Responses"
    accent: Accent = "blue"
    variables: dict[FieldId, Scalar] = Field(default={}, max_length=MAX_VARIABLES)
    blocks: list[Block] = Field(min_length=1, max_length=MAX_BLOCKS)

    @property
    def inputs(self) -> list[InputBlock]:
        return [block for block, _ in _walk(self.blocks) if isinstance(block, InputBlock)]

    @property
    def optional_when_hidden(self) -> set[str]:
        """Inputs that can be hidden by show_if, so the page decides whether they are required."""
        return {block.id for block, conditional in _walk(self.blocks) if isinstance(block, InputBlock) and conditional}

    def compile_formulas(self) -> dict[str, Tree]:
        """Each formula in the app with its tree; raises ValueError for one that can't work."""
        field_ids = {field.id for field in self.inputs}
        compiler = FormulaCompiler(field_ids | self.variables.keys(), field_ids)
        trees = {}
        for block, _ in _walk(self.blocks):
            trees |= {source: compiler.compile(source) for source in block.formulas()}
            if isinstance(block, ButtonBlock):
                new_values = [value for value in block.set.values() if isinstance(value, str)]
                trees |= {source: compiler.compile(source, allow_random=True) for source in new_values}
        return trees

    @model_validator(mode="after")
    def _check_app(self) -> Self:
        blocks = [block for block, _ in _walk(self.blocks)]
        if len(blocks) > MAX_BLOCKS:
            raise ValueError(f"The app has {len(blocks)} blocks; the limit is {MAX_BLOCKS}.")
        self._check_names()
        fields = {field.id: field for field in self.inputs}
        for block in blocks:
            if isinstance(block, ButtonBlock):
                self._check_button(block, fields)
            elif isinstance(block, ChartBlock | EntriesBlock):
                _check_entry_source(block, fields)
        self.compile_formulas()
        return self

    def _check_names(self) -> None:
        names = [field.id for field in self.inputs] + list(self.variables)
        if len(names) != len(set(names)):
            raise ValueError("Every input and variable needs its own id.")
        reserved = [name for name in names if iskeyword(name) or name in FUNCTIONS or name in ("true", "false")]
        if reserved:
            raise ValueError(f"'{reserved[0]}' has a special meaning in formulas; use another id.")

    def _check_button(self, button: ButtonBlock, fields: dict[str, InputBlock]) -> None:
        if button.action == "save" and not fields:
            raise ValueError(f"Button '{button.label}' saves the inputs, but the app has none. Add an input or use action 'set'.")
        unknown = button.set.keys() - fields.keys() - self.variables.keys()
        if unknown:
            raise ValueError(f"Button '{button.label}' sets '{min(unknown)}', which is not an input id or a variable.")


def _check_entry_source(block: ChartBlock | EntriesBlock, fields: dict[str, InputBlock]) -> None:
    if isinstance(block, EntriesBlock):
        if not fields:
            raise ValueError(f"'{block.title}' shows saved entries, but the app has no inputs.")
        if block.view == "board" and (
            block.group_by not in fields or fields[block.group_by].input_type not in ("dropdown", "choice")
        ):
            raise ValueError(f"Board '{block.title}' needs group_by with the id of a dropdown or choice input.")
        return
    if block.group_by and block.group_by not in fields:
        raise ValueError(f"Chart '{block.title}' groups by '{block.group_by}', which is not an input id.")
    if block.add_up and (block.add_up not in fields or fields[block.add_up].input_type not in NUMERIC_INPUTS):
        raise ValueError(f"Chart '{block.title}' adds up '{block.add_up}', which is not a numeric input.")


def _walk(blocks: list, conditional: bool = False) -> Iterator[tuple[Block, bool]]:
    """Every block, nested ones included, and whether a show_if can hide it."""
    for block in blocks:
        hideable = conditional or block.show_if is not None
        yield block, hideable
        if isinstance(block, RowBlock | CardBlock):
            yield from _walk(block.blocks, hideable)
        elif isinstance(block, TabsBlock):
            for tab in block.tabs:
                yield from _walk(tab.blocks, hideable)
