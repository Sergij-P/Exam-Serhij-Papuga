"""Тестові реалізації порту сховища."""
import threading
from typing import Iterable, List

from prescriptions.core.errors import StorageError
from prescriptions.core.ports import RecipeRepository
from prescriptions.core.recipes import Recipe


class ListRepository(RecipeRepository):
    """Тримає записи в пам'яті, як це робив би справжній адаптер."""

    def __init__(self, recipes: Iterable[Recipe] = ()) -> None:
        self.records = [recipe.to_record() for recipe in recipes]
        self.available = True

    def _check_available(self) -> None:
        if not self.available:
            raise StorageError("сховище недоступне")

    def load_all(self) -> List[Recipe]:
        self._check_available()
        return [Recipe.from_record(record) for record in self.records]

    def save_all(self, recipes: Iterable[Recipe]) -> None:
        self._check_available()
        self.records = [recipe.to_record() for recipe in recipes]


class GatedRepository(ListRepository):
    """Повільне сховище: операція триває, доки тест не відкриє ворота."""

    WAIT_SECONDS = 5

    def __init__(self, recipes: Iterable[Recipe] = ()) -> None:
        super().__init__(recipes)
        self.started = threading.Event()
        self.gate = threading.Event()

    def _wait(self) -> None:
        self.started.set()
        if not self.gate.wait(self.WAIT_SECONDS):
            raise StorageError("тест не відкрив ворота сховища")

    def load_all(self) -> List[Recipe]:
        self._wait()
        return super().load_all()

    def save_all(self, recipes: Iterable[Recipe]) -> None:
        recipes = list(recipes)
        self._wait()
        super().save_all(recipes)
