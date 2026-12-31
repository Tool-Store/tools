import json
import re

from blocks import InputBlock
from guide import BUILD_GUIDE
from recipe import Recipe

EXAMPLE = re.compile(r"^- (\{\"type\".*?\})(?: with variables (\{.*?\}))?$", re.MULTILINE | re.DOTALL)


def test_every_example_in_the_guide_works():
    examples = EXAMPLE.findall(BUILD_GUIDE.split("Examples:")[1].split("Not possible")[0])
    assert len(examples) == 4
    needed = [InputBlock(type="input", id=name, label=name, input_type="number") for name in ("amount", "rate", "years")]
    choice = InputBlock(type="input", id="favourite", label="Favourite", input_type="choice", options=["A", "B"])
    for block, variables in examples:
        parsed = json.loads(block.replace("\n ", ""))
        Recipe(title="Example", variables=json.loads(variables or "{}"), blocks=[parsed, *needed, choice])
