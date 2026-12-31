"""Turns formulas such as 'price * seats' into a small tree the UI page can work out. No code is ever run."""

import ast
import re
from collections.abc import Iterator
from typing import Any

# A tree is ["value", x], ["name", id] or [operation, *trees].
Tree = list[Any]

_BINARY = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Mod: "%", ast.Pow: "**"}
_COMPARE = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}
_CONSTANT_NAMES = {"true": True, "false": False}
_TEMPLATE_PART = re.compile(r"\{([^{}]*)\}")

# Function name -> fewest and most inputs.
FUNCTIONS = {
    "when": (3, 3),
    "min": (2, 10),
    "max": (2, 10),
    "round": (1, 2),
    "floor": (1, 1),
    "ceil": (1, 1),
    "abs": (1, 1),
    "sqrt": (1, 1),
    "log": (1, 1),
    "length": (1, 1),
    "contains": (2, 2),
    "today": (0, 0),
    "days_between": (2, 2),
    "random": (2, 2),
    "count": (0, 2),
    "total": (1, 1),
    "average": (1, 1),
    "lowest": (1, 1),
    "highest": (1, 1),
}
_ENTRY_FUNCTIONS = {"count", "total", "average", "lowest", "highest"}


def template_formulas(template: str) -> list[str]:
    """The formulas inside a text such as 'You owe {total("cost")}'."""
    return [part.strip() for part in _TEMPLATE_PART.findall(template)]


def uses_entries(tree: Tree) -> bool:
    """Whether the result depends on what is in saved entries; how many there are gives nobody away."""
    operation, *parts = tree
    if operation in ("value", "name") or tree == ["count"]:
        return False
    return operation in _ENTRY_FUNCTIONS or any(uses_entries(part) for part in parts)


class FormulaCompiler:
    """Checks formulas against the names one app has."""

    def __init__(self, names: set[str], entry_fields: set[str]) -> None:
        self._names = names
        self._entry_fields = entry_fields

    def compile(self, source: str, *, allow_random: bool = False) -> Tree:
        try:
            parsed = ast.parse(source.strip(), mode="eval").body
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            raise ValueError(
                f"Can't read the formula '{source}'. Use == to compare and when(condition, a, b) instead of if."
            ) from None
        if not allow_random and any(name == "random" for name in _called_names(parsed)):
            raise ValueError(f"'{source}' uses random(), which only works in a button's 'set'.")
        try:
            return self._tree(parsed)
        except ValueError as error:
            raise ValueError(f"Formula '{source}': {error}") from None

    def _tree(self, node: ast.expr) -> Tree:
        match node:
            case ast.Constant(value=str() | int() | float() | bool() as value):
                return ["value", value]
            case ast.Name(id=name):
                return self._name(name)
            case ast.BinOp(left=left, op=op, right=right) if type(op) in _BINARY:
                return [_BINARY[type(op)], self._tree(left), self._tree(right)]
            case ast.Compare(left=left, ops=[op], comparators=[right]) if type(op) in _COMPARE:
                return [_COMPARE[type(op)], self._tree(left), self._tree(right)]
            case ast.BoolOp(op=op, values=values):
                return ["and" if isinstance(op, ast.And) else "or", *map(self._tree, values)]
            case ast.UnaryOp(op=ast.Not(), operand=operand):
                return ["not", self._tree(operand)]
            case ast.UnaryOp(op=ast.USub(), operand=operand):
                return ["-", ["value", 0], self._tree(operand)]
            case ast.Call(func=ast.Name(id=name), args=args, keywords=[]):
                return self._call(name, args)
        raise ValueError(f"'{ast.unparse(node)}' is not supported.")

    def _name(self, name: str) -> Tree:
        if name in self._names:
            return ["name", name]
        if name in _CONSTANT_NAMES:
            return ["value", _CONSTANT_NAMES[name]]
        raise ValueError(f"'{name}' is not an input id or a variable.")

    def _call(self, name: str, args: list[ast.expr]) -> Tree:
        if name not in FUNCTIONS:
            raise ValueError(f"there is no function '{name}'. Use one of: {', '.join(FUNCTIONS)}.")
        fewest, most = FUNCTIONS[name]
        if not fewest <= len(args) <= most:
            raise ValueError(f"{name}() has the wrong number of inputs.")
        if name in _ENTRY_FUNCTIONS and args:
            field = args[0].value if isinstance(args[0], ast.Constant) else None
            if field not in self._entry_fields:
                raise ValueError(f'{name}() needs an input id in quotes, like {name}("seats").')
        return [name, *map(self._tree, args)]


def _called_names(node: ast.expr) -> Iterator[str]:
    return (part.func.id for part in ast.walk(node) if isinstance(part, ast.Call) and isinstance(part.func, ast.Name))
