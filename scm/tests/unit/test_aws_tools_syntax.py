"""
Regression test: todos los tools AWS registrados en aws/tools.py
deben existir y compilar sin SyntaxError.

Previene la recurrencia del bug introducido por la migracion masiva a
ExportManager, que dejo 17 checkers con try/except desbalanceados.
"""

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

AWS_DIR = Path(__file__).resolve().parent.parent.parent / "aws"


def _aws_tools():
    spec = importlib.util.spec_from_file_location(
        "_aws_tools_syntax", AWS_DIR / "tools.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {k: v for k, v in mod.TOOLS.items() if not k.startswith("_")}


def test_registered_tools_exist_and_compile():
    tools = _aws_tools()
    assert tools, "aws/tools.py no registro herramientas"
    failures = []
    for key, tool in tools.items():
        rel = tool.get("path", "")
        if not rel.endswith(".py"):
            continue  # opciones de sistema (A/Q) sin script
        path = AWS_DIR / rel
        if not path.exists():
            failures.append(f"{key}: {rel} no existe")
            continue
        src = path.read_text(encoding="utf-8")
        try:
            compile(src, str(path), "exec")
        except SyntaxError as e:
            failures.append(f"{key}: {rel}:{e.lineno} {e.msg}")
    assert not failures, "\n".join(failures)
