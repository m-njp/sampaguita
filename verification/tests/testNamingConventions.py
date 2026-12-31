"""The naming and structure conventions in docs/conventions.md, enforced."""

import ast
import re
from pathlib import Path

CODE_ROOTS = (Path("sampaguita"), Path("verification"))
CODE_FILES = sorted([*(path for root in CODE_ROOTS for path in root.rglob("*.py")), Path("run.py")])
# Portable verifiers ship inside evidence ZIPs and run as bare scripts, so they keep their script guard.
PORTABLE_SCRIPTS = {Path("sampaguita/pdfReview/fiscalYearFollowup.py"), *Path("verification/packages").glob("*.py")}

CAMEL = re.compile(r"^[a-z][a-zA-Z0-9]*$")
SNAKE = re.compile(r"^_{0,2}[a-z][a-z0-9_]*$")
PASCAL = re.compile(r"^_?[A-Z][a-zA-Z0-9]*$")
UPPER = re.compile(r"^_?[A-Z][A-Z0-9_]*$")
VERSION_TAG = re.compile(r"v2[0-13-9]|v25|phase\d", re.IGNORECASE)
# Names fixed by libraries or by recorded data.
EXTERNAL_NAMES = {"_", "tmp_path", "_fields_", "__all__", "np", "nn"}
SHORT_NAMES = {"x", "y", "ok", "np", "nn", "_"}


def bound_names(tree):
    """(kind, name, line) for every name the code itself binds, outside class bodies (attributes keep their spelling)."""
    attributeNames = {
        id(name)
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        for statement in node.body
        if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.AugAssign))
        for name in ast.walk(statement)
    }
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield "function", node.name, node.lineno
            for argument in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs, node.args.vararg, node.args.kwarg]:
                if argument is not None and argument.arg not in ("self", "cls"):
                    yield "parameter", argument.arg, argument.lineno
        elif isinstance(node, ast.Lambda):
            for argument in node.args.args:
                yield "parameter", argument.arg, node.lineno
        elif isinstance(node, ast.ClassDef):
            yield "class", node.name, node.lineno
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and id(node) not in attributeNames:
            yield "variable", node.id, node.lineno
        elif isinstance(node, ast.ExceptHandler) and node.name:
            yield "variable", node.name, node.lineno
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.asname:
                    yield "alias", alias.asname, node.lineno


def module_constants(tree):
    return {
        name.id
        for node in tree.body
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        for name in ast.walk(target)
        if isinstance(name, ast.Name)
    }


def naming_problems(path):
    tree = ast.parse(path.read_text(encoding="utf8"))
    constants = module_constants(tree)
    for kind, name, line in bound_names(tree):
        where = f"{path.as_posix()}:{line} {kind} {name}"
        if name in EXTERNAL_NAMES:
            continue
        if VERSION_TAG.search(name):
            yield f"{where}: version tag in a name"
        if len(name.strip("_")) <= 2 and name not in SHORT_NAMES:
            yield f"{where}: abbreviation"
        if kind == "function" and not SNAKE.match(name):
            yield f"{where}: functions are snake_case"
        elif kind == "class" and not PASCAL.match(name):
            yield f"{where}: classes are PascalCase"
        elif kind in ("parameter", "variable"):
            if kind == "variable" and name in constants and (UPPER.match(name) or PASCAL.match(name)):
                continue
            if not CAMEL.match(name.lstrip("_")):
                yield f"{where}: variables and parameters are camelCase"
        elif kind == "alias" and not (CAMEL.match(name) or SNAKE.match(name) or UPPER.match(name) or PASCAL.match(name)):
            yield f"{where}: unreadable alias"


def test_names_follow_conventions():
    problems = [problem for path in CODE_FILES for problem in naming_problems(path)]
    assert not problems, "\n".join(problems[:40])


def test_file_and_folder_names_are_camel_case():
    paths = [path for root in CODE_ROOTS for path in root.rglob("*") if "__pycache__" not in path.parts]
    badPaths = [
        path.as_posix()
        for path in paths
        if (path.is_dir() and not CAMEL.match(path.name)) or (path.suffix == ".py" and not CAMEL.match(path.stem))
    ]
    assert not badPaths, badPaths


def test_packages_are_plain_folders():
    assert not [path.as_posix() for root in CODE_ROOTS for path in root.rglob("__init__.py")]


def test_entry_points_live_in_commands():
    guarded = [
        path.as_posix()
        for path in CODE_FILES
        if path not in PORTABLE_SCRIPTS and re.search(r"^if __name__ == .__main__.:", path.read_text(encoding="utf8"), re.M)
    ]
    assert not guarded, guarded


def test_docs_are_kebab_case_without_numbers():
    badDocs = [path.name for path in Path("docs").glob("*.md") if not re.match(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*\.md$", path.name)]
    assert not badDocs, badDocs
