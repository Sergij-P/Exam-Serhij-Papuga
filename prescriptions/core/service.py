"""Сценарії використання реєстру рецептів."""
from __future__ import annotations

import threading
from operator import methodcaller
from typing import Callable, Dict, List

from .errors import DuplicateRecipeError, RecipeNotFoundError
from .ports import RecipeRepository
from .recipes import Recipe


class RegistryService:
    """Реєстр рецептів у пам'яті поверх порту сховища.

    Назовні віддає лише копії рецептів, тож змінити реєстр можна тільки через
    методи сервісу. ``load()`` і ``save()`` звертаються до сховища і можуть
    тривати довго; їх безпечно викликати з фонового потоку.
    """

    def __init__(self, repository: RecipeRepository) -> None:
        self._repository = repository
        self._lock = threading.Lock()
        self._recipes: Dict[str, Recipe] = {}
        self._version = 0
        self._saved_version = 0

    # --- робота зі сховищем (повільно) -------------------------------------

    def load(self) -> int:
        """Перечитати реєстр зі сховища. Повертає кількість рецептів."""
        loaded: Dict[str, Recipe] = {}
        for recipe in self._repository.load_all():
            if recipe.recipe_id in loaded:
                raise DuplicateRecipeError(
                    f"У сховищі кілька рецептів з id {recipe.recipe_id}"
                )
            loaded[recipe.recipe_id] = recipe.copy()
        with self._lock:
            self._recipes = loaded
            self._version += 1
            self._saved_version = self._version
        return len(loaded)

    def save(self) -> int:
        """Записати реєстр у сховище. Повертає кількість рецептів."""
        with self._lock:
            snapshot = [recipe.copy() for recipe in self._recipes.values()]
            version = self._version
        self._repository.save_all(snapshot)
        with self._lock:
            self._saved_version = version
        return len(snapshot)

    # --- читання ----------------------------------------------------------

    def recipes(self) -> List[Recipe]:
        with self._lock:
            return [recipe.copy() for recipe in self._recipes.values()]

    def kinds(self) -> Dict[str, str]:
        """Доступні типи рецептів: код типу -> назва для оператора."""
        return Recipe.kinds()

    @property
    def has_unsaved_changes(self) -> bool:
        with self._lock:
            return self._version != self._saved_version

    # --- зміни ------------------------------------------------------------

    def add(self, kind: str, recipe_id: str, drug: str) -> Recipe:
        recipe = Recipe.create(kind, recipe_id, drug)
        with self._lock:
            if recipe.recipe_id in self._recipes:
                raise DuplicateRecipeError(f"Рецепт {recipe.recipe_id} уже є в реєстрі")
            self._recipes[recipe.recipe_id] = recipe
            self._version += 1
            return recipe.copy()

    def dispense(self, recipe_id: str) -> Recipe:
        return self._change(recipe_id, methodcaller("dispense"))

    def cancel(self, recipe_id: str) -> Recipe:
        return self._change(recipe_id, methodcaller("cancel"))

    def _change(self, recipe_id: str, action: Callable[[Recipe], None]) -> Recipe:
        with self._lock:
            try:
                recipe = self._recipes[recipe_id]
            except KeyError:
                raise RecipeNotFoundError(f"Рецепта {recipe_id} немає в реєстрі") from None
            action(recipe)
            self._version += 1
            return recipe.copy()
