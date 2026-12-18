"""Порти ядра: інтерфейси, які реалізують адаптери."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterable, List

from .recipes import Recipe


class RecipeRepository(ABC):
    """Порт сховища рецептів.

    Виклики можуть тривати довго (диск, мережа), тому ядро не тримає своїх
    блокувань під час них, а інтерфейс запускає їх поза циклом подій.
    """

    @abstractmethod
    def load_all(self) -> List[Recipe]:
        """Повернути всі рецепти у збереженому порядку.

        Якщо сховища ще немає, повертає порожній список.
        Піднімає ``StorageError``, якщо дані недоступні або пошкоджені.
        """

    @abstractmethod
    def save_all(self, recipes: Iterable[Recipe]) -> None:
        """Замінити вміст сховища переданими рецептами.

        Піднімає ``StorageError``; у разі помилки попередній вміст зберігається.
        """
