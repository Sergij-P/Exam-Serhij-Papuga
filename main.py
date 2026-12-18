"""Точка входу: збирає застосунок із ядра та адаптерів.

Це єдине місце, яке знає і про ядро, і про конкретні адаптери. Щоб замінити
сховище, достатньо змінити вибір тут (або аргумент --storage); ядро і вікно
при цьому не змінюються.

Приклади:
    python main.py
    python main.py --storage json
    python main.py --delay 3        # повільне сховище: вікно не завмирає
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

from prescriptions.adapters.storage.delayed import DelayedRepository
from prescriptions.adapters.storage.json_file import JsonFileRecipeRepository
from prescriptions.adapters.storage.text_file import TextFileRecipeRepository
from prescriptions.core.ports import RecipeRepository
from prescriptions.core.service import RegistryService

DATA_DIR = Path(__file__).resolve().parent / "data"
STORAGES = {
    "txt": (TextFileRecipeRepository, DATA_DIR / "recipes.txt"),
    "json": (JsonFileRecipeRepository, DATA_DIR / "recipes.json"),
}


def build_repository(
    storage: str,
    path: Optional[Path] = None,
    delay: float = 0.0,
    sleep: Callable[[float], object] = time.sleep,
) -> RecipeRepository:
    """Обрати адаптер сховища; ``delay`` > 0 додає штучну затримку."""
    adapter, default_path = STORAGES[storage]
    repository: RecipeRepository = adapter(path or default_path)
    if delay > 0:
        repository = DelayedRepository(repository, delay, sleep)
    return repository


def _non_negative_seconds(text: str) -> float:
    seconds = float(text)
    if not 0 <= seconds < math.inf:
        raise argparse.ArgumentTypeError("затримка має бути невід'ємним числом секунд")
    return seconds


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Реєстр рецептів Farma Inc.")
    parser.add_argument(
        "--storage",
        choices=sorted(STORAGES),
        default="txt",
        help="формат сховища (типово: txt)",
    )
    parser.add_argument(
        "--file",
        type=Path,
        default=None,
        help="файл реєстру (типово: data/recipes.txt або data/recipes.json)",
    )
    parser.add_argument(
        "--delay",
        type=_non_negative_seconds,
        default=0.0,
        metavar="СЕКУНДИ",
        help="штучна затримка сховища, щоб побачити роботу без зависань",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    service = RegistryService(build_repository(args.storage, args.file, args.delay))
    try:
        from prescriptions.adapters.gui.app import run
    except ImportError as exc:
        print(f"Не вдалося запустити вікно: потрібен Tkinter ({exc})", file=sys.stderr)
        return 1
    run(service)
    return 0


if __name__ == "__main__":
    sys.exit(main())
