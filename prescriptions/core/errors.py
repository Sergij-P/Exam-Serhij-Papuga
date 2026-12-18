"""Помилки реєстру рецептів."""


class RegistryError(Exception):
    """Будь-яка очікувана помилка реєстру. Її текст можна показати оператору."""


class DomainError(RegistryError):
    """Порушено правило предметної області."""


class InvalidRecipeError(DomainError):
    """Дані рецепта некоректні."""


class RecipeStateError(DomainError):
    """Дія неможлива в поточному статусі рецепта."""


class UnknownRecipeKindError(DomainError):
    """Тип рецепта не зареєстровано."""


class DuplicateRecipeError(DomainError):
    """Рецепт із таким id уже є в реєстрі."""


class RecipeNotFoundError(DomainError):
    """Рецепта з таким id немає в реєстрі."""


class StorageError(RegistryError):
    """Сховище не змогло прочитати або записати рецепти."""
