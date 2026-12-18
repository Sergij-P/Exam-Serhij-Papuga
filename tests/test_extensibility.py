"""Розширюваність: новий тип рецепта і новий адаптер без змін у решті коду."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prescriptions.adapters.storage.delayed import DelayedRepository
from prescriptions.adapters.storage.json_file import JsonFileRecipeRepository
from prescriptions.adapters.storage.text_file import TextFileRecipeRepository
from prescriptions.core.errors import InvalidRecipeError
from prescriptions.core.recipes import Recipe, RecipeStatus
from prescriptions.core.service import RegistryService
from tests.fakes import ListRepository


def define_course_recipe():
    """Тип, якого немає в застосунку: курс лікування з власним полем."""

    class CourseRecipe(Recipe, kind="course", title="Курсовий"):
        def __init__(self, recipe_id, drug, doses_left=2):
            super().__init__(recipe_id, drug)
            self._doses_left = doses_left

        def _on_dispense(self):
            self._doses_left -= 1
            return RecipeStatus.ACTIVE if self._doses_left > 0 else RecipeStatus.DISPENSED

        def _extra_record(self):
            return {"doses_left": str(self._doses_left)}

        def _restore_extra(self, record):
            try:
                self._doses_left = int(record["doses_left"])
            except (KeyError, ValueError):
                raise InvalidRecipeError("некоректне поле doses_left") from None

    return CourseRecipe


class TemporaryDirectoryTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)


class NewRecipeTypeTest(TemporaryDirectoryTestCase):
    """Сервіс і адаптери не змінюються, коли з'являється новий тип."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(Recipe._registry)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.course_recipe_type = define_course_recipe()

    def test_service_offers_the_new_type(self):
        service = RegistryService(ListRepository())

        self.assertEqual(service.kinds()["course"], "Курсовий")

    def test_service_creates_and_dispenses_the_new_type(self):
        service = RegistryService(ListRepository())

        added = service.add("course", "RX-0500", "Азитроміцин 500 мг")
        after_first = service.dispense("RX-0500").status
        after_second = service.dispense("RX-0500").status

        self.assertIs(type(added), self.course_recipe_type)
        self.assertEqual(
            [after_first, after_second], [RecipeStatus.ACTIVE, RecipeStatus.DISPENSED]
        )

    def test_every_storage_adapter_keeps_the_new_type_and_its_state(self):
        adapters = {
            "text": lambda: TextFileRecipeRepository(self.directory / "recipes.txt"),
            "json": lambda: JsonFileRecipeRepository(self.directory / "recipes.json"),
        }
        for name, make_repository in adapters.items():
            with self.subTest(adapter=name):
                service = RegistryService(make_repository())
                service.add("course", "RX-0500", "Азитроміцин 500 мг")
                service.dispense("RX-0500")
                service.save()

                reopened = RegistryService(make_repository())
                reopened.load()
                (restored,) = reopened.recipes()
                closed = reopened.dispense("RX-0500")

                self.assertIs(type(restored), self.course_recipe_type)
                self.assertIs(restored.status, RecipeStatus.ACTIVE)
                self.assertIs(closed.status, RecipeStatus.DISPENSED)


class AdapterSwapTest(TemporaryDirectoryTestCase):
    """Один і той самий сценарій ядра дає той самий результат на будь-якому адаптері."""

    def run_scenario(self, make_repository):
        service = RegistryService(make_repository())
        service.load()
        service.add("one_time", "RX-0001", "Амоксицилін 500 мг")
        service.add("repeat", "RX-0002", "Метформін 850 мг")
        service.add("controlled", "RX-0003", "Морфін 10 мг/мл")
        service.dispense("RX-0001")
        service.dispense("RX-0002")
        service.cancel("RX-0003")
        service.save()

        reopened = RegistryService(make_repository())
        reopened.load()
        return [(r.recipe_id, r.kind, r.status.value) for r in reopened.recipes()]

    def test_scenario_result_does_not_depend_on_the_adapter(self):
        memory = ListRepository()
        adapters = {
            "in memory": lambda: memory,
            "text file": lambda: TextFileRecipeRepository(self.directory / "recipes.txt"),
            "json file": lambda: JsonFileRecipeRepository(self.directory / "recipes.json"),
            "slow text file": lambda: DelayedRepository(
                TextFileRecipeRepository(self.directory / "slow.txt"),
                seconds=3,
                sleep=lambda seconds: None,
            ),
        }
        for name, make_repository in adapters.items():
            with self.subTest(adapter=name):
                self.assertEqual(
                    self.run_scenario(make_repository),
                    [
                        ("RX-0001", "one_time", "dispensed"),
                        ("RX-0002", "repeat", "active"),
                        ("RX-0003", "controlled", "cancelled"),
                    ],
                )


if __name__ == "__main__":
    unittest.main()
