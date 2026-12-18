"""Доменна модель: рецепт і його типи зі спільним контрактом."""
from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum
from typing import ClassVar, Dict, Mapping, Tuple, Type

from .errors import InvalidRecipeError, RecipeStateError, UnknownRecipeKindError


class RecipeStatus(Enum):
    ACTIVE = "active"
    DISPENSED = "dispensed"
    CANCELLED = "cancelled"

    @property
    def label(self) -> str:
        """Назва статусу для оператора."""
        return _STATUS_LABELS[self]


_STATUS_LABELS = {
    RecipeStatus.ACTIVE: "Активний",
    RecipeStatus.DISPENSED: "Відпущено",
    RecipeStatus.CANCELLED: "Скасовано",
}


class Recipe(ABC):
    """Рецепт. Спільний контракт для всіх типів:

    1. Будь-який тип створюється як ``Тип(recipe_id, drug)``; новий рецепт активний.
    2. ``recipe_id``, ``drug`` і ``kind`` не змінюються протягом життя рецепта.
    3. ``dispense()`` дозволено лише для активного рецепта. Після нього рецепт
       або лишається активним, або стає відпущеним. Скінченна кількість
       відпусків завжди доводить рецепт до статусу «відпущено».
    4. ``cancel()`` дозволено лише для активного рецепта; він стає скасованим.
    5. «Відпущено» і «скасовано» — кінцеві статуси: ``dispense()`` і ``cancel()``
       піднімають ``RecipeStateError`` і нічого не змінюють.
    6. ``Recipe.from_record(recipe.to_record())`` дорівнює вихідному рецепту.

    Пункти 3-5 забезпечує базовий клас: нащадок перевизначає лише
    ``_on_dispense()`` і за потреби ``describe()`` та додаткові поля запису,
    тому не може посилити передумови чи послабити гарантії.

    Новий тип оголошується так і одразу стає доступним усьому застосунку::

        class WeeklyRecipe(Recipe, kind="weekly", title="Тижневий"):
            def _on_dispense(self) -> RecipeStatus:
                return RecipeStatus.DISPENSED
    """

    kind: ClassVar[str] = ""
    title: ClassVar[str] = ""
    _registry: ClassVar[Dict[str, Type["Recipe"]]] = {}

    def __init_subclass__(cls, kind: str = "", title: str = "", **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if not kind:
            return  # проміжний клас без власного типу
        if kind in Recipe._registry:
            raise TypeError(f"Тип рецепта {kind!r} уже зареєстровано")
        cls.kind = kind
        cls.title = title or kind
        Recipe._registry[kind] = cls

    def __init__(self, recipe_id: str, drug: str) -> None:
        recipe_id = recipe_id.strip()
        drug = drug.strip()
        if not recipe_id:
            raise InvalidRecipeError("Вкажіть id рецепта")
        if not drug:
            raise InvalidRecipeError("Вкажіть препарат")
        self._recipe_id = recipe_id
        self._drug = drug
        self._status = RecipeStatus.ACTIVE

    # --- дані -------------------------------------------------------------

    @property
    def recipe_id(self) -> str:
        return self._recipe_id

    @property
    def drug(self) -> str:
        return self._drug

    @property
    def status(self) -> RecipeStatus:
        return self._status

    def describe(self) -> str:
        """Короткий опис рецепта для оператора."""
        return f"{self.title}: {self.drug}"

    # --- дії --------------------------------------------------------------

    def dispense(self) -> None:
        """Відпустити препарат за рецептом."""
        self._require_active("відпустити")
        self._status = self._on_dispense()

    def cancel(self) -> None:
        """Скасувати рецепт."""
        self._require_active("скасувати")
        self._status = RecipeStatus.CANCELLED

    @abstractmethod
    def _on_dispense(self) -> RecipeStatus:
        """Облікувати один відпуск і повернути новий статус.

        Викликається лише для активного рецепта. Повертає ``ACTIVE`` або
        ``DISPENSED``; після скінченної кількості викликів — ``DISPENSED``.
        """

    def _require_active(self, action: str) -> None:
        if self._status is not RecipeStatus.ACTIVE:
            raise RecipeStateError(
                f"Рецепт {self._recipe_id} неможливо {action}: "
                f"статус «{self._status.label}»"
            )

    # --- запис для сховища ------------------------------------------------

    def to_record(self) -> Dict[str, str]:
        """Плоский запис із рядків; формат файлу обирає адаптер сховища."""
        record = {
            "id": self._recipe_id,
            "kind": self.kind,
            "status": self._status.value,
            "drug": self._drug,
        }
        record.update(self._extra_record())
        return record

    def _extra_record(self) -> Dict[str, str]:
        """Додаткові поля типу. Нащадок із власним станом перевизначає."""
        return {}

    def _restore_extra(self, record: Mapping[str, str]) -> None:
        """Відновити додаткові поля типу; ``self.status`` уже відновлено."""

    @staticmethod
    def from_record(record: Mapping[str, str]) -> "Recipe":
        try:
            recipe_type = Recipe._type_for(record["kind"])
            recipe = recipe_type(record["id"], record["drug"])
            status_value = record["status"]
        except KeyError as exc:
            raise InvalidRecipeError(f"У записі немає поля {exc.args[0]!r}") from None
        try:
            recipe._status = RecipeStatus(status_value)
        except ValueError:
            raise InvalidRecipeError(f"Невідомий статус {status_value!r}") from None
        recipe._restore_extra(record)
        return recipe

    def copy(self) -> "Recipe":
        return Recipe.from_record(self.to_record())

    # --- реєстр типів -----------------------------------------------------

    @staticmethod
    def create(kind: str, recipe_id: str, drug: str) -> "Recipe":
        """Створити рецепт типу ``kind`` з типовими параметрами цього типу."""
        return Recipe._type_for(kind)(recipe_id, drug)

    @staticmethod
    def kinds() -> Dict[str, str]:
        """Зареєстровані типи: код типу -> назва для оператора."""
        return {kind: cls.title for kind, cls in Recipe._registry.items()}

    @staticmethod
    def registered_types() -> Tuple[Type["Recipe"], ...]:
        return tuple(Recipe._registry.values())

    @staticmethod
    def _type_for(kind: str) -> Type["Recipe"]:
        try:
            return Recipe._registry[kind]
        except KeyError:
            raise UnknownRecipeKindError(f"Невідомий тип рецепта {kind!r}") from None

    # --- порівняння -------------------------------------------------------

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Recipe):
            return NotImplemented
        return type(self) is type(other) and self.to_record() == other.to_record()

    __hash__ = None  # рецепт змінюваний

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.to_record()!r})"


class OneTimeRecipe(Recipe, kind="one_time", title="Разовий"):
    """Закривається після першого відпуску."""

    def _on_dispense(self) -> RecipeStatus:
        return RecipeStatus.DISPENSED


class ControlledRecipe(OneTimeRecipe, kind="controlled", title="Підконтрольний"):
    """Разовий рецепт на препарат суворого обліку."""

    def describe(self) -> str:
        return f"{super().describe()} (суворий облік, рецепт лишається в аптеці)"


class RepeatRecipe(Recipe, kind="repeat", title="Багаторазовий"):
    """Дозволяє кілька відпусків і закривається після останнього."""

    DEFAULT_REFILLS = 3

    def __init__(self, recipe_id: str, drug: str, refills_left: int = DEFAULT_REFILLS) -> None:
        super().__init__(recipe_id, drug)
        if refills_left < 1:
            raise InvalidRecipeError("Кількість відпусків має бути не меншою за 1")
        self._refills_left = refills_left

    def describe(self) -> str:
        return f"{super().describe()} (залишилось відпусків: {self._refills_left})"

    def _on_dispense(self) -> RecipeStatus:
        self._refills_left -= 1
        if self._refills_left > 0:
            return RecipeStatus.ACTIVE
        return RecipeStatus.DISPENSED

    def _extra_record(self) -> Dict[str, str]:
        return {"refills_left": str(self._refills_left)}

    def _restore_extra(self, record: Mapping[str, str]) -> None:
        try:
            refills_left = int(record["refills_left"])
        except KeyError:
            raise InvalidRecipeError("У записі немає поля 'refills_left'") from None
        except ValueError:
            raise InvalidRecipeError(
                f"Некоректна кількість відпусків {record['refills_left']!r}"
            ) from None
        minimum = 1 if self.status is RecipeStatus.ACTIVE else 0
        if refills_left < minimum:
            raise InvalidRecipeError(
                f"Некоректна кількість відпусків {refills_left} "
                f"для статусу «{self.status.label}»"
            )
        self._refills_left = refills_left
