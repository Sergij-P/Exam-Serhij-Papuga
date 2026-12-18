"""Адаптер-обгортка: імітує повільне сховище (мережевий диск, віддалений сервер)."""
from __future__ import annotations

import time
from typing import Callable, Iterable, List

from prescriptions.core.ports import RecipeRepository
from prescriptions.core.recipes import Recipe


class DelayedRepository(RecipeRepository):
    """Чекає ``seconds`` перед кожним зверненням до справжнього сховища.

    Потрібен, щоб показати: під час довгих операцій вікно не завмирає.
    """

    def __init__(
        self,
        inner: RecipeRepository,
        seconds: float,
        sleep: Callable[[float], object] = time.sleep,
    ) -> None:
        self._inner = inner
        self._seconds = seconds
        self._sleep = sleep

    def load_all(self) -> List[Recipe]:
        self._sleep(self._seconds)
        return self._inner.load_all()

    def save_all(self, recipes: Iterable[Recipe]) -> None:
        self._sleep(self._seconds)
        self._inner.save_all(recipes)
