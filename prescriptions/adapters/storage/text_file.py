"""Адаптер сховища: текстовий файл, один рецепт на рядок.

Формат рядка: ``поле=значення|поле=значення|...``, наприклад::

    id=RX-0001|kind=one_time|status=active|drug=Амоксицилін 500 мг

Порожні рядки і рядки, що починаються з ``#``, під час читання ігноруються
(під час збереження файл переписується цілком, тож коментарі не зберігаються).
У значеннях ``|``, перенос рядка і ``\\`` записуються як ``\\p``, ``\\n``
(``\\r``) і ``\\\\``.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Iterable, List, Union

from prescriptions.core.errors import DomainError, StorageError
from prescriptions.core.ports import RecipeRepository
from prescriptions.core.recipes import Recipe

from ._files import read_text, write_text_atomically

_FIELD_SEPARATOR = "|"
_ESCAPES = {"\\": "\\\\", "|": "\\p", "\n": "\\n", "\r": "\\r"}
_UNESCAPES = {"\\": "\\", "p": "|", "n": "\n", "r": "\r"}


class TextFileRecipeRepository(RecipeRepository):
    def __init__(self, path: Union[str, Path]) -> None:
        self._path = Path(path)

    def load_all(self) -> List[Recipe]:
        text = read_text(self._path)
        if text is None:
            return []
        recipes = []
        for number, line in enumerate(text.split("\n"), start=1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            try:
                recipes.append(Recipe.from_record(_parse_line(line)))
            except (DomainError, ValueError) as exc:
                raise StorageError(f"{self._path}, рядок {number}: {exc}") from exc
        return recipes

    def save_all(self, recipes: Iterable[Recipe]) -> None:
        lines = [_format_line(recipe.to_record()) for recipe in recipes]
        write_text_atomically(self._path, "".join(line + "\n" for line in lines))


def _format_line(record: Dict[str, str]) -> str:
    return _FIELD_SEPARATOR.join(
        f"{_escape(name)}={_escape(value)}" for name, value in record.items()
    )


def _parse_line(line: str) -> Dict[str, str]:
    record: Dict[str, str] = {}
    for field in line.split(_FIELD_SEPARATOR):
        name, separator, value = field.partition("=")
        name = _unescape(name.strip())
        if not separator or not name:
            raise ValueError(f"очікується «поле=значення», а не {field!r}")
        if name in record:
            raise ValueError(f"поле {name!r} повторюється")
        record[name] = _unescape(value)
    return record


def _escape(value: str) -> str:
    return "".join(_ESCAPES.get(char, char) for char in value)


def _unescape(value: str) -> str:
    result = []
    chars = iter(value)
    for char in chars:
        if char != "\\":
            result.append(char)
            continue
        code = next(chars, None)
        if code not in _UNESCAPES:
            raise ValueError(f"незрозуміла послідовність після «\\» у {value!r}")
        result.append(_UNESCAPES[code])
    return "".join(result)
