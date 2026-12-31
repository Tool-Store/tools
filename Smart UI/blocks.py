"""The blocks an app can be built from. Rules that need the whole app are in recipe.py."""

import re
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from constants import (
    MAX_BLOCKS,
    MAX_CHART_POINTS,
    MAX_CHART_SERIES,
    MAX_FORMULA_CHARS,
    MAX_LABEL_CHARS,
    MAX_OPTIONS,
    MAX_TABLE_ROWS,
    MAX_TEXT_CHARS,
)
from formulas import template_formulas

FIELD_ID = r"^[a-z][a-z0-9_]{0,39}$"
NUMERIC_INPUTS = {"number", "slider", "rating"}
CHOICE_INPUTS = {"dropdown", "choice", "multi_choice"}

FieldId = Annotated[str, Field(pattern=FIELD_ID)]
Label = Annotated[str, Field(min_length=1, max_length=MAX_LABEL_CHARS)]
Text = Annotated[str, Field(min_length=1, max_length=MAX_TEXT_CHARS)]
Formula = Annotated[str, Field(min_length=1, max_length=MAX_FORMULA_CHARS)]
NumberOrFormula = float | Formula
Scalar = bool | int | float | Annotated[str, Field(max_length=MAX_TEXT_CHARS)]

# "PIN code" alone stays allowed: it is a postal code in India.
_SECRET_FIELD = re.compile(
    r"\bpass\s?(word|code|phrase)|\bpwd\b|\bcv[vc]\b|\botp\b|\bone time (code|pin)\b"
    r"|\b(credit|debit|atm|bank) card\b|\bcard\s?(number|no)\b|\b(atm|upi|card|bank) pin\b"
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _Block(Strict):
    show_if: Formula | None = Field(default=None, description="Show this block only while the formula is true.")

    def formulas(self) -> list[str]:
        """Every formula in this block except the ones in a button's 'set'."""
        return [self.show_if] if self.show_if else []


class TextBlock(_Block):
    """Words on the page. Put a formula in {braces} to show a live value."""

    type: Literal["text"]
    text: Text
    style: Literal["body", "heading", "note", "success", "warning"] = "body"

    def formulas(self) -> list[str]:
        return super().formulas() + template_formulas(self.text)


class StatBlock(_Block):
    """One important number or word with a label."""

    type: Literal["stat"]
    label: Label
    value: NumberOrFormula
    format: Literal["number", "currency", "percent", "text"] = "number"
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    decimals: int | None = Field(default=None, ge=0, le=6)

    def formulas(self) -> list[str]:
        return super().formulas() + _only_formulas(self.value)


class ProgressBlock(_Block):
    """A bar showing how far 'value' is towards 'goal'."""

    type: Literal["progress"]
    label: Label
    value: NumberOrFormula
    goal: NumberOrFormula = 100

    def formulas(self) -> list[str]:
        return super().formulas() + _only_formulas(self.value, self.goal)


class TableBlock(_Block):
    """A table with fixed rows. Text cells may hold formulas in {braces}. For saved entries use 'entries'."""

    type: Literal["table"]
    columns: list[Label] = Field(min_length=1, max_length=10)
    rows: list[list[float | Annotated[str, Field(max_length=MAX_TEXT_CHARS)]]] = Field(min_length=1, max_length=MAX_TABLE_ROWS)

    def formulas(self) -> list[str]:
        cells = [cell for row in self.rows for cell in row if isinstance(cell, str)]
        return super().formulas() + [formula for cell in cells for formula in template_formulas(cell)]

    @model_validator(mode="after")
    def _check_rows(self) -> Self:
        if any(len(row) != len(self.columns) for row in self.rows):
            raise ValueError("Every table row needs one cell per column.")
        return self


class Series(Strict):
    name: Label
    values: list[NumberOrFormula] = Field(min_length=1, max_length=MAX_CHART_POINTS)


class ChartBlock(_Block):
    """A chart of 'labels' and 'series', or of saved entries when 'group_by' is set."""

    type: Literal["chart"]
    kind: Literal["bar", "line", "pie"]
    title: Label
    labels: list[Label] = Field(default=[], max_length=MAX_CHART_POINTS)
    series: list[Series] = Field(default=[], max_length=MAX_CHART_SERIES)
    group_by: FieldId | None = Field(default=None, description="Input id; entries are grouped by its answer and counted.")
    add_up: FieldId | None = Field(default=None, description="Numeric input id to add up per group instead of counting.")

    def formulas(self) -> list[str]:
        return super().formulas() + _only_formulas(*(value for series in self.series for value in series.values))

    @model_validator(mode="after")
    def _check_source(self) -> Self:
        if bool(self.group_by) == bool(self.series):
            raise ValueError(f"Chart '{self.title}' needs either 'labels' and 'series', or 'group_by'.")
        if any(len(series.values) != len(self.labels) for series in self.series):
            raise ValueError(f"Chart '{self.title}' needs one value per label in every series.")
        if self.kind == "pie" and (len(self.series) > 1 or len(self.labels) > MAX_CHART_SERIES):
            raise ValueError(f"Pie chart '{self.title}' can have one series with up to {MAX_CHART_SERIES} slices.")
        return self


class EntriesBlock(_Block):
    """The saved entries, where people can also edit and remove them."""

    type: Literal["entries"]
    title: Label
    view: Literal["list", "table", "board"] = "list"
    group_by: FieldId | None = Field(
        default=None, description="For 'board': the dropdown or choice whose options are the columns."
    )


class InputBlock(_Block):
    """A field to fill in. Passwords, one-time codes and card details are not allowed."""

    type: Literal["input"]
    id: FieldId = Field(description="Unique key for the answer, e.g. 'player_name'. Formulas use it as a name.")
    label: Label
    input_type: Literal[
        "text", "long_text", "number", "email", "phone", "date", "time",
        "dropdown", "choice", "multi_choice", "slider", "rating", "switch",
    ] = "text"  # fmt: skip
    placeholder: str | None = Field(default=None, max_length=MAX_LABEL_CHARS)
    required: bool = True
    options: list[Label] = Field(default=[], max_length=MAX_OPTIONS, description="For dropdown, choice and multi_choice.")
    default: Scalar | list[Label] | None = Field(default=None, description="Value before anyone changes it.")
    min_value: float | None = Field(default=None, description="For number and slider.")
    max_value: float | None = Field(default=None, description="For number, slider and rating (stars, up to 10).")
    step: float | None = Field(default=None, gt=0, description="For number and slider.")

    @model_validator(mode="after")
    def _check_field(self) -> Self:
        wording = " ".join((self.id, self.label, self.placeholder or "")).lower()
        if _SECRET_FIELD.search(re.sub(r"[_-]+", " ", wording)):
            raise ValueError(
                f"'{self.label}' asks for a password, code or card detail. Smart UI does not collect those; remove it."
            )
        if (self.input_type in CHOICE_INPUTS) != bool(self.options):
            raise ValueError(f"'{self.label}': options are needed for dropdown, choice and multi_choice, and only for those.")
        self._check_range()
        return self

    def _check_range(self) -> None:
        low, high = self.min_value, self.max_value
        if (low is not None or high is not None) and self.input_type not in NUMERIC_INPUTS:
            raise ValueError(f"'{self.label}' has min_value or max_value, which only work with number, slider and rating.")
        if low is not None and high is not None and low > high:
            raise ValueError(f"'{self.label}' has a min_value above its max_value.")
        if self.input_type == "slider" and (low is None or high is None):
            raise ValueError(f"Slider '{self.label}' needs min_value and max_value.")
        if self.input_type == "rating" and not 2 <= (high or 5) <= 10:
            raise ValueError(f"Rating '{self.label}' can have 2 to 10 stars.")


class ButtonBlock(_Block):
    """A button. 'save' saves the inputs as an entry; 'set' only changes values."""

    type: Literal["button"]
    label: Label
    action: Literal["save", "set", "send_to_chat", "open_link"] = "save"
    set: dict[FieldId, Scalar] = Field(
        default={},
        description="New values for variables or inputs, as formulas, e.g. {'score': 'score + 1', 'step': '2', 'turn': '\"O\"'}. "
        "With action 'save' they change after saving.",
    )
    message: Text | None = Field(default=None, description="For send_to_chat: what to send, with formulas in {braces}.")
    link: str | None = Field(default=None, pattern=r"^https://\S+$", max_length=MAX_TEXT_CHARS)
    style: Literal["primary", "secondary"] = "primary"
    disabled_if: Formula | None = None

    def formulas(self) -> list[str]:
        disabled = [self.disabled_if] if self.disabled_if else []
        return super().formulas() + disabled + template_formulas(self.label) + template_formulas(self.message or "")

    @model_validator(mode="after")
    def _check_action(self) -> Self:
        needs = {"set": self.set, "send_to_chat": self.message, "open_link": self.link}
        if self.action in needs and not needs[self.action]:
            field = {"set": "set", "send_to_chat": "message", "open_link": "link"}[self.action]
            raise ValueError(f"Button '{self.label}' with action '{self.action}' needs '{field}'.")
        return self


_Leaf = TextBlock | StatBlock | ProgressBlock | TableBlock | ChartBlock | EntriesBlock | InputBlock | ButtonBlock


class RowBlock(_Block):
    """Blocks side by side."""

    type: Literal["row"]
    blocks: list[Annotated[_Leaf, Field(discriminator="type")]] = Field(min_length=1, max_length=8)


class CardBlock(_Block):
    """A framed group of blocks."""

    type: Literal["card"]
    title: Label | None = None
    blocks: list[Annotated[_Leaf | RowBlock, Field(discriminator="type")]] = Field(min_length=1, max_length=MAX_BLOCKS)


class Tab(Strict):
    label: Label
    blocks: list[Annotated[_Leaf | RowBlock | CardBlock, Field(discriminator="type")]] = Field(
        min_length=1, max_length=MAX_BLOCKS
    )


class TabsBlock(_Block):
    """Groups of blocks where one is shown at a time."""

    type: Literal["tabs"]
    tabs: list[Tab] = Field(min_length=2, max_length=8)


# Layout blocks nest to a fixed depth, because some assistants can't use a schema that refers to itself.
Block = Annotated[_Leaf | RowBlock | CardBlock | TabsBlock, Field(discriminator="type")]


def _only_formulas(*values: float | str) -> list[str]:
    return [value for value in values if isinstance(value, str)]
