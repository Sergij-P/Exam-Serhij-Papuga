"""Адаптер сховища: JSON-файл зі списком записів рецептів."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Iterable, List, Union

from prescriptions.core.errors import DomainError, StorageError
from prescriptions.core.ports import RecipeRepository
from prescriptions.core.recipes import Recipe

from ._files import read_text, write_text_atomically


class JsonFileRecipeRepository(RecipeRepository):
    def __init__(self, path: Union[str, Path]) -> None:
        self._path = Path(path)

    def load_all(self) -> List[Recipe]:
        text = read_text(self._path)
        if text is None:
            return []
        try:
            document = json.loads(text)
        except ValueError as exc:
            raise StorageError(f"{self._path}: це не JSON ({exc})") from exc
        if not isinstance(document, list):
            raise StorageError(f"{self._path}: очікується список рецептів")
        recipes = []
        for number, item in enumerate(document, start=1):
            try:
                recipes.append(Recipe.from_record(_as_record(item)))
            except (DomainError, ValueError) as exc:
                raise StorageError(f"{self._path}, запис {number}: {exc}") from exc
        return recipes

    def save_all(self, recipes: Iterable[Recipe]) -> None:
        records = [recipe.to_record() for recipe in recipes]
        text = json.dumps(records, ensure_ascii=False, indent=2)
        write_text_atomically(self._path, text + "\n")


def _as_record(item: object) -> Dict[str, str]:
    if not isinstance(item, dict):
        raise ValueError("очікується об'єкт із полями рецепта")
    for name, value in item.items():
        if not isinstance(value, str):
            raise ValueError(f"значення поля {name!r} має бути рядком")
    return item
