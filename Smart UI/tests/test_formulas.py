import pytest

from formulas import FormulaCompiler, template_formulas


@pytest.fixture
def compiler() -> FormulaCompiler:
    return FormulaCompiler(names={"price", "seats"}, entry_fields={"seats"})


def test_a_formula_becomes_a_tree_that_follows_math_order(compiler):
    assert compiler.compile("price * seats + 5") == ["+", ["*", ["name", "price"], ["name", "seats"]], ["value", 5]]
    assert compiler.compile("when(price > 9 and not false, 'high', -1)") == [
        "when",
        ["and", [">", ["name", "price"], ["value", 9]], ["not", ["value", False]]],
        ["value", "high"],
        ["-", ["value", 0], ["value", 1]],
    ]


@pytest.mark.parametrize(
    "source",
    [
        "__import__('os').system('ls')",
        "price.__class__",
        "[x for x in seats]",
        "(lambda: 1)()",
        "open('file')",
        "price if seats else 1",
        "price = 1",
        "1 < price < 5",
        "",
        "(" * 200,
    ],
)
def test_anything_that_is_not_a_plain_formula_is_refused(compiler, source):
    with pytest.raises(ValueError):
        compiler.compile(source)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("cost * 2", "'cost' is not an input id or a variable"),
        ("sum(price)", "no function 'sum'"),
        ("round()", "wrong number of inputs"),
        ("total(seats)", 'like total\\("seats"\\)'),
        ("total('price')", "needs an input id in quotes"),
        ("random(1, 6)", "only works in a button"),
    ],
)
def test_mistakes_are_explained(compiler, source, message):
    with pytest.raises(ValueError, match=message):
        compiler.compile(source)


def test_random_is_allowed_where_it_runs_once(compiler):
    assert compiler.compile("random(1, 6)", allow_random=True)[0] == "random"


def test_formulas_are_found_inside_text():
    assert template_formulas("You owe {price * 2} for { seats } seats") == ["price * 2", "seats"]
