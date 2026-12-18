"""Тест меж: ядро не імпортує адаптери та бібліотеку інтерфейсу.

Залежності спрямовані всередину: адаптери знають про ядро, ядро про них — ні.
"""
import ast
import os
import subprocess
import sys
import unittest
from pathlib import Path

import prescriptions.core

CORE_DIR = Path(prescriptions.core.__file__).resolve().parent
PROJECT_ROOT = CORE_DIR.parents[1]
FORBIDDEN = ("prescriptions.adapters", "tkinter")


def imported_modules(source: str, package: str) -> set:
    """Модулі, які імпортує код із пакета ``package`` (відносні імпорти розгорнуто)."""
    modules = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parents = package.split(".")
                parents = parents[: len(parents) - (node.level - 1)]
                base = ".".join(parents + ([node.module] if node.module else []))
            modules.add(base)
            modules.update(f"{base}.{alias.name}" for alias in node.names)
    return modules


def forbidden_imports(source: str, package: str) -> list:
    return sorted(
        module
        for module in imported_modules(source, package)
        if any(module == name or module.startswith(name + ".") for name in FORBIDDEN)
    )


def package_of(path: Path) -> str:
    return ".".join(path.relative_to(PROJECT_ROOT).parts[:-1])


class CoreBoundaryTest(unittest.TestCase):
    def test_core_sources_do_not_import_adapters_or_gui(self):
        sources = sorted(CORE_DIR.rglob("*.py"))
        self.assertGreaterEqual(len(sources), 4, "не знайдено модулів ядра")

        violations = {}
        for path in sources:
            found = forbidden_imports(path.read_text(encoding="utf-8"), package_of(path))
            if found:
                violations[str(path.relative_to(PROJECT_ROOT))] = found

        self.assertEqual(violations, {})

    def test_importing_core_does_not_load_adapters_or_gui(self):
        script = (
            "import importlib, pkgutil, sys\n"
            "import prescriptions.core as core\n"
            "for info in pkgutil.walk_packages(core.__path__, core.__name__ + '.'):\n"
            "    importlib.import_module(info.name)\n"
            f"forbidden = {FORBIDDEN!r}\n"
            "loaded = sorted(m for m in sys.modules\n"
            "                if any(m == f or m.startswith(f + '.') for f in forbidden))\n"
            "print(','.join(loaded))\n"
        )
        environment = dict(os.environ, PYTHONPATH=str(PROJECT_ROOT), PYTHONIOENCODING="utf-8")

        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=environment,
            cwd=str(PROJECT_ROOT),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "")


class ImportDetectorTest(unittest.TestCase):
    """Перевіряє сам детектор: інакше «зелений» тест меж нічого б не доводив."""

    def test_forbidden_imports_are_detected(self):
        cases = {
            "from prescriptions.adapters.storage.text_file import TextFileRecipeRepository":
                "prescriptions.core",
            "import prescriptions.adapters": "prescriptions.core",
            "import prescriptions.adapters.gui.app as app": "prescriptions.core",
            "from ..adapters import storage": "prescriptions.core",
            "from .. import adapters": "prescriptions.core",
            "from ...adapters.gui import app": "prescriptions.core.rules",
            "import tkinter as tk": "prescriptions.core",
            "from tkinter import ttk": "prescriptions.core",
            "def lazy():\n    import tkinter.messagebox": "prescriptions.core",
        }
        for source, package in cases.items():
            with self.subTest(source=source):
                self.assertNotEqual(forbidden_imports(source, package), [])

    def test_allowed_imports_are_not_reported(self):
        cases = {
            "from .recipes import Recipe": "prescriptions.core",
            "from . import ports": "prescriptions.core",
            "from ..errors import StorageError": "prescriptions.core.rules",
            "from prescriptions.core.errors import StorageError": "prescriptions.core",
            "import threading\nfrom abc import ABC": "prescriptions.core",
            "import prescriptions.adapters_guide": "prescriptions.core",
        }
        for source, package in cases.items():
            with self.subTest(source=source):
                self.assertEqual(forbidden_imports(source, package), [])


if __name__ == "__main__":
    unittest.main()
