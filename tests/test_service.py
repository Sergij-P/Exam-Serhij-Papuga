"""Сценарії ядра: сервіс реєстру поверх порту сховища."""
import threading
import unittest

from prescriptions.core.errors import (
    DuplicateRecipeError,
    RecipeNotFoundError,
    RecipeStateError,
    StorageError,
    UnknownRecipeKindError,
)
from prescriptions.core.recipes import (
    ControlledRecipe,
    OneTimeRecipe,
    RecipeStatus,
    RepeatRecipe,
)
from prescriptions.core.service import RegistryService
from tests.fakes import GatedRepository, ListRepository


def stored_recipes():
    return [
        OneTimeRecipe("RX-0001", "Амоксицилін 500 мг"),
        RepeatRecipe("RX-0002", "Метформін 850 мг", refills_left=2),
        ControlledRecipe("RX-0003", "Морфін 10 мг/мл"),
    ]


def loaded_service(repository=None) -> RegistryService:
    service = RegistryService(repository or ListRepository(stored_recipes()))
    service.load()
    return service


class LoadTest(unittest.TestCase):
    def test_registry_is_empty_before_loading(self):
        service = RegistryService(ListRepository(stored_recipes()))

        self.assertEqual(service.recipes(), [])

    def test_load_reads_recipes_in_stored_order(self):
        service = RegistryService(ListRepository(stored_recipes()))

        count = service.load()

        self.assertEqual(count, 3)
        self.assertEqual(
            [(r.recipe_id, r.kind, r.status) for r in service.recipes()],
            [
                ("RX-0001", "one_time", RecipeStatus.ACTIVE),
                ("RX-0002", "repeat", RecipeStatus.ACTIVE),
                ("RX-0003", "controlled", RecipeStatus.ACTIVE),
            ],
        )

    def test_load_replaces_previous_contents(self):
        repository = ListRepository(stored_recipes())
        service = loaded_service(repository)
        service.add("one_time", "RX-0009", "Ібупрофен 200 мг")

        service.load()

        self.assertEqual(
            [r.recipe_id for r in service.recipes()], ["RX-0001", "RX-0002", "RX-0003"]
        )

    def test_duplicate_ids_in_storage_are_rejected_and_registry_is_kept(self):
        repository = ListRepository(stored_recipes())
        service = loaded_service(repository)
        repository.records.append(dict(repository.records[0]))

        with self.assertRaises(DuplicateRecipeError):
            service.load()

        self.assertEqual(len(service.recipes()), 3)

    def test_storage_failure_keeps_registry(self):
        repository = ListRepository(stored_recipes())
        service = loaded_service(repository)
        repository.available = False

        with self.assertRaises(StorageError):
            service.load()

        self.assertEqual(len(service.recipes()), 3)


class ChangeTest(unittest.TestCase):
    def test_add_appends_active_recipe_of_requested_kind(self):
        service = loaded_service()

        added = service.add("repeat", "RX-0004", "Еналаприл 10 мг")

        self.assertIs(type(added), RepeatRecipe)
        last = service.recipes()[-1]
        self.assertEqual(
            (last.recipe_id, last.kind, last.drug, last.status),
            ("RX-0004", "repeat", "Еналаприл 10 мг", RecipeStatus.ACTIVE),
        )

    def test_add_rejects_existing_id(self):
        service = loaded_service()

        with self.assertRaises(DuplicateRecipeError):
            service.add("one_time", " RX-0002 ", "Ібупрофен 200 мг")

        self.assertEqual(len(service.recipes()), 3)

    def test_add_rejects_unknown_kind(self):
        service = loaded_service()

        with self.assertRaises(UnknownRecipeKindError):
            service.add("homeopathic", "RX-0004", "Цукрові кульки")

    def test_dispense_updates_the_stored_recipe(self):
        service = loaded_service()

        returned = service.dispense("RX-0001")

        self.assertIs(returned.status, RecipeStatus.DISPENSED)
        self.assertIs(service.recipes()[0].status, RecipeStatus.DISPENSED)
        self.assertIs(service.recipes()[1].status, RecipeStatus.ACTIVE)

    def test_cancel_updates_the_stored_recipe(self):
        service = loaded_service()

        service.cancel("RX-0002")

        self.assertIs(service.recipes()[1].status, RecipeStatus.CANCELLED)

    def test_unknown_id_is_reported(self):
        service = loaded_service()

        with self.assertRaises(RecipeNotFoundError):
            service.dispense("RX-4040")
        with self.assertRaises(RecipeNotFoundError):
            service.cancel("RX-4040")

    def test_closed_recipe_cannot_be_dispensed_again(self):
        service = loaded_service()
        service.dispense("RX-0001")

        with self.assertRaises(RecipeStateError):
            service.dispense("RX-0001")

    def test_returned_recipes_cannot_change_the_registry(self):
        service = loaded_service()

        service.recipes()[0].cancel()
        service.add("one_time", "RX-0004", "Ібупрофен 200 мг").cancel()

        self.assertIs(service.recipes()[0].status, RecipeStatus.ACTIVE)
        self.assertIs(service.recipes()[-1].status, RecipeStatus.ACTIVE)

    def test_kinds_offer_every_registered_type(self):
        kinds = loaded_service().kinds()

        self.assertEqual({"one_time", "repeat", "controlled"} - set(kinds), set())


class SaveTest(unittest.TestCase):
    def test_saved_changes_are_seen_by_another_service(self):
        repository = ListRepository(stored_recipes())
        service = loaded_service(repository)
        service.dispense("RX-0002")
        service.cancel("RX-0003")
        service.add("one_time", "RX-0004", "Ібупрофен 200 мг")

        count = service.save()

        self.assertEqual(count, 4)
        reloaded = loaded_service(repository)
        self.assertEqual(
            [(r.recipe_id, r.status) for r in reloaded.recipes()],
            [
                ("RX-0001", RecipeStatus.ACTIVE),
                ("RX-0002", RecipeStatus.ACTIVE),
                ("RX-0003", RecipeStatus.CANCELLED),
                ("RX-0004", RecipeStatus.ACTIVE),
            ],
        )
        self.assertEqual(repository.records[1]["refills_left"], "1")

    def test_unsaved_flag_follows_changes_and_saves(self):
        service = loaded_service()
        self.assertFalse(service.has_unsaved_changes)

        service.dispense("RX-0001")
        self.assertTrue(service.has_unsaved_changes)

        service.save()
        self.assertFalse(service.has_unsaved_changes)

    def test_rejected_change_does_not_mark_registry_unsaved(self):
        service = loaded_service()

        with self.assertRaises(RecipeNotFoundError):
            service.dispense("RX-4040")

        self.assertFalse(service.has_unsaved_changes)

    def test_failed_save_keeps_changes_marked_unsaved(self):
        repository = ListRepository(stored_recipes())
        service = loaded_service(repository)
        service.dispense("RX-0001")
        repository.available = False

        with self.assertRaises(StorageError):
            service.save()

        self.assertTrue(service.has_unsaved_changes)


class SlowStorageTest(unittest.TestCase):
    """Поки сховище працює, реєстр має лишатися доступним для читання."""

    def run_in_thread(self, target):
        errors = []

        def guarded():
            try:
                target()
            except BaseException as exc:  # передаємо помилку в основний потік
                errors.append(exc)

        thread = threading.Thread(target=guarded, daemon=True)
        thread.start()
        return thread, errors

    def test_registry_is_readable_while_save_is_in_progress(self):
        repository = GatedRepository(stored_recipes())
        repository.gate.set()
        service = loaded_service(repository)
        repository.gate.clear()
        repository.started.clear()

        thread, errors = self.run_in_thread(service.save)
        self.assertTrue(repository.started.wait(2))
        reader_done = threading.Event()
        reader, reader_errors = self.run_in_thread(
            lambda: (service.recipes(), reader_done.set())
        )
        readable = reader_done.wait(2)
        repository.gate.set()
        thread.join(2)
        reader.join(2)

        self.assertTrue(readable, "читання реєстру чекало на завершення збереження")
        self.assertEqual(errors + reader_errors, [])

    def test_registry_is_readable_while_load_is_in_progress(self):
        repository = GatedRepository(stored_recipes())
        service = RegistryService(repository)

        thread, errors = self.run_in_thread(service.load)
        self.assertTrue(repository.started.wait(2))
        reader_done = threading.Event()
        reader, reader_errors = self.run_in_thread(
            lambda: (service.recipes(), reader_done.set())
        )
        readable = reader_done.wait(2)
        repository.gate.set()
        thread.join(2)
        reader.join(2)

        self.assertTrue(readable, "читання реєстру чекало на завершення завантаження")
        self.assertEqual(errors + reader_errors, [])
        self.assertEqual(len(service.recipes()), 3)


if __name__ == "__main__":
    unittest.main()
