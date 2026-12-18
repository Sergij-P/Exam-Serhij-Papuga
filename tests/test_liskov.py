"""Принцип підстановки Liskov: спільний контракт Recipe для кожного типу.

Тести написані лише проти базового Recipe і проганяються для кожного
зареєстрованого типу. Новий тип потрапляє сюди автоматично: якщо він ламає
контракт, ці тести впадуть без жодних правок у них.
"""
import unittest
from unittest import mock

from prescriptions.core.errors import RecipeStateError
from prescriptions.core.recipes import Recipe, RecipeStatus

DISPENSE_LIMIT = 1000


def make(recipe_type) -> Recipe:
    """Контракт конструктора: будь-який тип створюється з id і препарату."""
    return recipe_type("RX-100", "Тестовий препарат")


def dispense_until_closed(recipe: Recipe) -> int:
    """Клієнтський код, що знає лише про Recipe."""
    count = 0
    while recipe.status is RecipeStatus.ACTIVE:
        if count >= DISPENSE_LIMIT:
            raise AssertionError("рецепт не закривається після відпусків")
        recipe.dispense()
        count += 1
    return count


class RecipeContractTest(unittest.TestCase):
    def each_type(self):
        types = Recipe.registered_types()
        self.assertGreaterEqual(len(types), 3, "очікуються щонайменше три типи рецептів")
        return types

    def test_new_recipe_is_active_and_keeps_its_data(self):
        for recipe_type in self.each_type():
            with self.subTest(recipe_type=recipe_type.__name__):
                recipe = make(recipe_type)
                self.assertIs(recipe.status, RecipeStatus.ACTIVE)
                self.assertEqual(recipe.recipe_id, "RX-100")
                self.assertEqual(recipe.drug, "Тестовий препарат")

    def test_kind_and_title_identify_the_type(self):
        for recipe_type in self.each_type():
            with self.subTest(recipe_type=recipe_type.__name__):
                recipe = make(recipe_type)
                self.assertTrue(recipe.kind)
                self.assertTrue(recipe.title)
                self.assertEqual(Recipe.kinds()[recipe.kind], recipe.title)

    def test_dispense_leaves_recipe_active_or_dispensed(self):
        for recipe_type in self.each_type():
            with self.subTest(recipe_type=recipe_type.__name__):
                recipe = make(recipe_type)
                kind_before = recipe.kind

                result = recipe.dispense()

                self.assertIsNone(result)
                self.assertIn(recipe.status, (RecipeStatus.ACTIVE, RecipeStatus.DISPENSED))
                self.assertEqual(recipe.recipe_id, "RX-100")
                self.assertEqual(recipe.drug, "Тестовий препарат")
                self.assertEqual(recipe.kind, kind_before)

    def test_repeated_dispense_eventually_closes_recipe(self):
        for recipe_type in self.each_type():
            with self.subTest(recipe_type=recipe_type.__name__):
                recipe = make(recipe_type)

                count = dispense_until_closed(recipe)

                self.assertGreaterEqual(count, 1)
                self.assertIs(recipe.status, RecipeStatus.DISPENSED)

    def test_dispensed_recipe_rejects_further_changes(self):
        for recipe_type in self.each_type():
            with self.subTest(recipe_type=recipe_type.__name__):
                recipe = make(recipe_type)
                dispense_until_closed(recipe)

                with self.assertRaises(RecipeStateError):
                    recipe.dispense()
                with self.assertRaises(RecipeStateError):
                    recipe.cancel()

                self.assertIs(recipe.status, RecipeStatus.DISPENSED)

    def test_active_recipe_can_be_cancelled(self):
        for recipe_type in self.each_type():
            with self.subTest(recipe_type=recipe_type.__name__):
                recipe = make(recipe_type)

                result = recipe.cancel()

                self.assertIsNone(result)
                self.assertIs(recipe.status, RecipeStatus.CANCELLED)

    def test_cancelled_recipe_rejects_further_changes(self):
        for recipe_type in self.each_type():
            with self.subTest(recipe_type=recipe_type.__name__):
                recipe = make(recipe_type)
                recipe.cancel()

                with self.assertRaises(RecipeStateError):
                    recipe.dispense()
                with self.assertRaises(RecipeStateError):
                    recipe.cancel()

                self.assertIs(recipe.status, RecipeStatus.CANCELLED)

    def test_record_has_the_string_fields_storage_relies_on(self):
        for recipe_type in self.each_type():
            with self.subTest(recipe_type=recipe_type.__name__):
                record = make(recipe_type).to_record()

                self.assertEqual(record["id"], "RX-100")
                self.assertEqual(record["drug"], "Тестовий препарат")
                self.assertEqual(record["status"], "active")
                self.assertIs(type(Recipe.create(record["kind"], "RX-1", "Інший")), recipe_type)
                for key, value in record.items():
                    self.assertIsInstance(key, str)
                    self.assertIsInstance(value, str)

    def test_record_round_trip_preserves_type_and_state(self):
        def fresh(recipe):
            pass

        def dispensed_once(recipe):
            recipe.dispense()

        def closed(recipe):
            dispense_until_closed(recipe)

        def cancelled(recipe):
            recipe.cancel()

        for recipe_type in self.each_type():
            for prepare in (fresh, dispensed_once, closed, cancelled):
                with self.subTest(recipe_type=recipe_type.__name__, state=prepare.__name__):
                    original = make(recipe_type)
                    prepare(original)
                    twin = make(recipe_type)  # такий самий рецепт, що не проходив через запис
                    prepare(twin)
                    remaining = dispense_until_closed(twin)

                    restored = Recipe.from_record(original.to_record())

                    self.assertIs(type(restored), recipe_type)
                    self.assertIs(restored.status, original.status)
                    self.assertEqual(restored, original)
                    self.assertEqual(dispense_until_closed(restored), remaining)

    def test_copy_does_not_share_state_with_original(self):
        for recipe_type in self.each_type():
            with self.subTest(recipe_type=recipe_type.__name__):
                original = make(recipe_type)

                duplicate = original.copy()
                duplicate.cancel()

                self.assertIs(type(duplicate), recipe_type)
                self.assertIs(original.status, RecipeStatus.ACTIVE)

    def test_describe_mentions_the_drug(self):
        for recipe_type in self.each_type():
            with self.subTest(recipe_type=recipe_type.__name__):
                self.assertIn("Тестовий препарат", make(recipe_type).describe())


class ContractCatchesViolationsTest(unittest.TestCase):
    """Контрактні тести справді ловлять нащадка, що ламає підстановку.

    Кожен тест оголошує тимчасовий тип і проганяє для нього RecipeContractTest.
    """

    def setUp(self):
        patcher = mock.patch.dict(Recipe._registry)
        patcher.start()
        self.addCleanup(patcher.stop)

    def broken_checks(self, recipe_type):
        """Назви контрактних перевірок, які не пройшов ``recipe_type``."""
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(RecipeContractTest)
        result = unittest.TestResult()
        suite.run(result)
        broken = set()
        for test, _ in result.failures + result.errors:
            self.assertEqual(test.params["recipe_type"], recipe_type.__name__)
            broken.add(test.test_case._testMethodName)
        return broken

    def test_well_behaved_new_type_passes_every_check(self):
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
                self._doses_left = int(record["doses_left"])

        self.assertEqual(self.broken_checks(CourseRecipe), set())

    def test_type_that_never_closes_is_caught(self):
        class EndlessRecipe(Recipe, kind="endless", title="Безстроковий"):
            def _on_dispense(self):
                return RecipeStatus.ACTIVE

        self.assertIn(
            "test_repeated_dispense_eventually_closes_recipe",
            self.broken_checks(EndlessRecipe),
        )

    def test_type_that_forbids_cancelling_is_caught(self):
        class UncancellableRecipe(Recipe, kind="uncancellable", title="Нескасовний"):
            def _on_dispense(self):
                return RecipeStatus.DISPENSED

            def cancel(self):
                raise RecipeStateError("цей тип не скасовується")

        self.assertIn(
            "test_active_recipe_can_be_cancelled", self.broken_checks(UncancellableRecipe)
        )

    def test_type_that_reopens_a_closed_recipe_is_caught(self):
        class ReusableRecipe(Recipe, kind="reusable", title="Повторно відкривний"):
            def _on_dispense(self):
                return RecipeStatus.DISPENSED

            def dispense(self):
                self._status = RecipeStatus.DISPENSED

        self.assertIn(
            "test_dispensed_recipe_rejects_further_changes",
            self.broken_checks(ReusableRecipe),
        )

    def test_type_that_changes_status_to_something_else_is_caught(self):
        class SelfCancellingRecipe(Recipe, kind="self_cancelling", title="Самоскасовний"):
            def _on_dispense(self):
                return RecipeStatus.CANCELLED

        self.assertIn(
            "test_dispense_leaves_recipe_active_or_dispensed",
            self.broken_checks(SelfCancellingRecipe),
        )

    def test_type_that_needs_an_extra_constructor_argument_is_caught(self):
        class SignedRecipe(Recipe, kind="signed", title="З підписом"):
            def __init__(self, recipe_id, drug, pharmacist):
                super().__init__(recipe_id, drug)
                self._pharmacist = pharmacist

            def _on_dispense(self):
                return RecipeStatus.DISPENSED

        self.assertIn(
            "test_new_recipe_is_active_and_keeps_its_data", self.broken_checks(SignedRecipe)
        )

    def test_type_that_loses_its_state_in_storage_is_caught(self):
        class ForgetfulRecipe(Recipe, kind="forgetful", title="Забудькуватий"):
            def __init__(self, recipe_id, drug, doses_left=2):
                super().__init__(recipe_id, drug)
                self._doses_left = doses_left

            def _on_dispense(self):
                self._doses_left -= 1
                return RecipeStatus.ACTIVE if self._doses_left > 0 else RecipeStatus.DISPENSED

        self.assertIn(
            "test_record_round_trip_preserves_type_and_state",
            self.broken_checks(ForgetfulRecipe),
        )


if __name__ == "__main__":
    unittest.main()
