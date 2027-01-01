"""Comments and docstrings state a rule or stay away, as written in docs/conventions.md."""

import ast
import io
import re
import tokenize

import pytest
from testNamingConventions import CODE_FILES, PORTABLE_SCRIPTS

DIRECTIVE = re.compile(r"#\s*(?:noqa|fmt:|type:|ruff:)")
CODE_SHAPES = (ast.Assign, ast.AugAssign, ast.Return, ast.Import, ast.ImportFrom, ast.For, ast.If, ast.FunctionDef, ast.Raise)
MOST_LINES = 2
FILLER = {"a", "an", "and", "the", "of", "for", "to", "in", "with", "from", "this", "function", "method", "class", "returns", "return"}
FILES = [path for path in CODE_FILES if path not in PORTABLE_SCRIPTS]


def words(text):
    return {word.rstrip("s") for word in re.findall(r"[a-z]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text).lower()) if word not in FILLER}


def is_code(text):
    try:
        tree = ast.parse(text.strip())
    except SyntaxError:
        return False
    return any(isinstance(node, CODE_SHAPES) or isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) for node in tree.body)


def problems(source):
    comments = {
        token.start[0]: token.string.lstrip("# ")
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.COMMENT and not DIRECTIVE.match(token.string)
    }
    for line, text in comments.items():
        if is_code(text):
            yield f"{line}: code left in a comment"
        if all(line - step in comments for step in range(1, MOST_LINES + 1)):
            yield f"{line}: comment longer than {MOST_LINES} lines"
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and (text := ast.get_docstring(node)):
            if len(text.splitlines()) > MOST_LINES:
                yield f"{node.lineno}: docstring of {node.name} longer than {MOST_LINES} lines"
            if words(text) <= words(node.name):
                yield f"{node.lineno}: docstring of {node.name} only repeats the name"


def test_comments_and_docstrings_state_a_rule():
    found = [f"{path.as_posix()}:{problem}" for path in FILES for problem in problems(path.read_text(encoding="utf8"))]
    assert not found, "\n".join(found[:40])


@pytest.mark.parametrize(
    "source,expected",
    [
        ("# total = lines + 1\n", "code left in a comment"),
        ("# save(rows)\n", "code left in a comment"),
        ("# one\n# two\n# three\n", "comment longer"),
        ('def read_rows(path):\n    """Reads the rows."""\n', "only repeats the name"),
        ('def rate():\n    """One\n    two\n    three."""\n', "longer than 2 lines"),
    ],
)
def test_each_kind_of_clutter_is_found(source, expected):
    assert any(expected in problem for problem in problems(source))


def test_a_rule_and_a_directive_may_stay():
    source = '# Dual certificate: y A >= 0 and y b < 0\nimport os  # noqa: F401\n\n\ndef gap(total):\n    """None when the cell is unreadable."""\n'
    assert list(problems(source)) == []
