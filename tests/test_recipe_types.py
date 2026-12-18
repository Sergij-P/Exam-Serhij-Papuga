"""Поведінка конкретних типів рецептів і реєстрація типів."""
import unittest
from unittest import mock

from prescriptions.core.errors import InvalidRecipeError, UnknownRecipeKindError
from prescriptions.core.recipes import (
    ControlledRecipe,
    OneTimeRecipe,
    Recipe,
    RecipeStatus,
    RepeatRecipe,
)

ACTIVE = RecipeStatus.ACTIVE
DISPENSED = RecipeStatus.DISPENSED


class OneTimeRecipeTest(unittest.TestCase):
    def test_single_dispense_closes_recipe(self):
        recipe = OneTimeRecipe("RX-1", "Амоксицилін 500 мг")

        recipe.dispense()

        self.assertIs(recipe.status, DISPENSED)


class RepeatRecipeTest(unittest.TestCase):
    def test_stays_active_until_the_last_refill(self):
        recipe = RepeatRecipe("RX-2", "Метформін 850 мг", refills_left=3)
        statuses = []

        for _ in range(3):
            recipe.dispense()
            statuses.append(recipe.status)

        self.assertEqual(statuses, [ACTIVE, ACTIVE, DISPENSED])

    def test_rejects_recipe_without_refills(self):
        for refills in (0, -1):
            with self.subTest(refills=refills):
                with self.assertRaises(InvalidRecipeError):
                    RepeatRecipe("RX-2", "Метформін 850 мг", refills_left=refills)

    def test_record_keeps_remaining_refills(self):
        recipe = RepeatRecipe("RX-2", "Метформін 850 мг", refills_left=3)
        recipe.dispense()

        self.assertEqual(recipe.to_record()["refills_left"], "2")

    def test_describe_reports_remaining_refills(self):
        recipe = RepeatRecipe("RX-2", "Метформін 850 мг", refills_left=7)
        recipe.dispense()

        self.assertIn("6", recipe.describe())


class ControlledRecipeTest(unittest.TestCase):
    def test_can_stand_in_for_one_time_recipe(self):
        recipe = ControlledRecipe("RX-3", "Морфін 10 мг/мл")

        recipe.dispense()

        self.assertIsInstance(recipe, OneTimeRecipe)
        self.assertIs(recipe.status, DISPENSED)

    def test_is_stored_under_its_own_kind(self):
        recipe = ControlledRecipe("RX-3", "Морфін 10 мг/мл")

        self.assertEqual(recipe.to_record()["kind"], "controlled")
        self.assertIs(type(recipe.copy()), ControlledRecipe)


class RecipeValidationTest(unittest.TestCase):
    def test_blank_id_is_rejected(self):
        with self.assertRaises(InvalidRecipeError):
            OneTimeRecipe("   ", "Амоксицилін 500 мг")

    def test_blank_drug_is_rejected(self):
        with self.assertRaises(InvalidRecipeError):
            OneTimeRecipe("RX-1", "")

    def test_id_and_drug_are_trimmed(self):
        recipe = OneTimeRecipe("  RX-1 ", " Амоксицилін 500 мг  ")

        self.assertEqual(recipe.recipe_id, "RX-1")
        self.assertEqual(recipe.drug, "Амоксицилін 500 мг")


class RecipeFromRecordTest(unittest.TestCase):
    RECORD = {
        "id": "RX-7",
        "kind": "repeat",
        "status": "active",
        "drug": "Еналаприл 10 мг",
        "refills_left": "2",
    }

    def test_restores_type_and_state_from_plain_strings(self):
        recipe = Recipe.from_record(self.RECORD)

        self.assertIs(type(recipe), RepeatRecipe)
        self.assertEqual(recipe.recipe_id, "RX-7")
        self.assertEqual(recipe.drug, "Еналаприл 10 мг")
        recipe.dispense()
        self.assertIs(recipe.status, ACTIVE)
        recipe.dispense()
        self.assertIs(recipe.status, DISPENSED)

    def test_restores_closed_status(self):
        record = dict(self.RECORD, kind="one_time", status="cancelled")

        self.assertIs(Recipe.from_record(record).status, RecipeStatus.CANCELLED)

    def test_unknown_kind_is_reported(self):
        with self.assertRaises(UnknownRecipeKindError):
            Recipe.from_record(dict(self.RECORD, kind="homeopathic"))

    def test_missing_field_is_reported(self):
        for field in ("id", "kind", "status", "drug", "refills_left"):
            with self.subTest(field=field):
                record = {k: v for k, v in self.RECORD.items() if k != field}
                with self.assertRaises(InvalidRecipeError):
                    Recipe.from_record(record)

    def test_unknown_status_is_reported(self):
        with self.assertRaises(InvalidRecipeError):
            Recipe.from_record(dict(self.RECORD, status="lost"))

    def test_broken_refill_count_is_reported(self):
        for value in ("abc", "-1", "0"):
            with self.subTest(refills_left=value):
                with self.assertRaises(InvalidRecipeError):
                    Recipe.from_record(dict(self.RECORD, refills_left=value))


class RecipeRegistrationTest(unittest.TestCase):
    def test_builtin_types_are_registered(self):
        kinds = Recipe.kinds()

        self.assertEqual(
            {"one_time", "repeat", "controlled"} - set(kinds), set()
        )

    def test_create_builds_the_registered_type(self):
        recipe = Recipe.create("repeat", "RX-9", "Метформін 850 мг")

        self.assertIs(type(recipe), RepeatRecipe)
        self.assertIs(recipe.status, ACTIVE)

    def test_create_rejects_unknown_kind(self):
        with self.assertRaises(UnknownRecipeKindError):
            Recipe.create("homeopathic", "RX-9", "Цукрові кульки")

    def test_second_type_with_the_same_kind_is_rejected(self):
        with mock.patch.dict(Recipe._registry):
            with self.assertRaises(TypeError):

                class AnotherRepeat(Recipe, kind="repeat", title="Дублікат"):
                    def _on_dispense(self):
                        return DISPENSED

    def test_new_type_is_available_right_after_definition(self):
        with mock.patch.dict(Recipe._registry):

            class WeeklyRecipe(Recipe, kind="weekly", title="Тижневий"):
                def _on_dispense(self):
                    return DISPENSED

            self.assertEqual(Recipe.kinds()["weekly"], "Тижневий")
            self.assertIs(type(Recipe.create("weekly", "RX-9", "Вітамін D")), WeeklyRecipe)


if __name__ == "__main__":
    unittest.main()
