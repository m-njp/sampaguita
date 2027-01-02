import ast
import io
import re
import tokenize

import pytest
from testNamingConventions import CODE_FILES

DIRECTIVE = re.compile(r"#\s*(?:noqa|fmt:|type:|ruff:)")
NAMED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def problems(source):
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and not DIRECTIVE.match(token.string):
            yield f"{token.start[0]}: comment"
    tree = ast.parse(source)
    if ast.get_docstring(tree) and "__doc__" not in source:
        yield "1: docstring of the file"
    for node in ast.walk(tree):
        if isinstance(node, NAMED) and ast.get_docstring(node):
            yield f"{node.lineno}: docstring of {node.name}"


def test_code_holds_no_comments_or_docstrings():
    found = [f"{path.as_posix()}:{problem}" for path in CODE_FILES for problem in problems(path.read_text(encoding="utf8"))]
    assert not found, "\n".join(found[:40])


@pytest.mark.parametrize(
    "source,expected",
    [
        ("# total = lines + 1\n", "1: comment"),
        ("total = 1  # one line\n", "1: comment"),
        ('"""Reads the rows."""\n', "docstring of the file"),
        ('def read_rows(path):\n    """Reads the rows."""\n', "docstring of read_rows"),
        ('class Rows:\n    """The rows."""\n', "docstring of Rows"),
    ],
)
def test_each_kind_of_comment_is_found(source, expected):
    assert any(expected in problem for problem in problems(source))


def test_a_directive_and_the_text_of_help_may_stay():
    source = '"""What the command does."""\nimport os  # noqa: F401\n\nprint(__doc__)\n'
    assert list(problems(source)) == []
