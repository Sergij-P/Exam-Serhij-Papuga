"""Адаптери сховища: спільна поведінка порту і формати файлів."""
import json
import tempfile
import unittest
from pathlib import Path

from prescriptions.adapters.storage.delayed import DelayedRepository
from prescriptions.adapters.storage.json_file import JsonFileRecipeRepository
from prescriptions.adapters.storage.text_file import TextFileRecipeRepository
from prescriptions.core.errors import StorageError
from prescriptions.core.recipes import (
    ControlledRecipe,
    OneTimeRecipe,
    RecipeStatus,
    RepeatRecipe,
)
from prescriptions.core.service import RegistryService
from tests.fakes import ListRepository


def sample_recipes():
    """Усі типи в різних статусах."""
    repeat = RepeatRecipe("RX-0002", "Метформін 850 мг", refills_left=3)
    repeat.dispense()
    cancelled = ControlledRecipe("RX-0003", "Морфін 10 мг/мл")
    cancelled.cancel()
    closed = OneTimeRecipe("RX-0004", "Ібупрофен 200 мг")
    closed.dispense()
    return [OneTimeRecipe("RX-0001", "Амоксицилін 500 мг"), repeat, cancelled, closed]


class FileRepositoryContract:
    """Перевірки, які має проходити будь-який файловий адаптер порту."""

    file_name = ""

    def make_repository(self, path):
        raise NotImplementedError

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.path = self.directory / self.file_name
        self.repository = self.make_repository(self.path)

    def test_missing_file_means_empty_registry(self):
        self.assertEqual(self.repository.load_all(), [])

    def test_saved_recipes_are_loaded_back_in_order(self):
        self.repository.save_all(sample_recipes())

        loaded = self.make_repository(self.path).load_all()

        self.assertEqual(loaded, sample_recipes())
        self.assertEqual(
            [r.status for r in loaded],
            [
                RecipeStatus.ACTIVE,
                RecipeStatus.ACTIVE,
                RecipeStatus.CANCELLED,
                RecipeStatus.DISPENSED,
            ],
        )

    def test_save_replaces_previous_contents(self):
        self.repository.save_all(sample_recipes())

        self.repository.save_all([OneTimeRecipe("RX-0009", "Парацетамол 500 мг")])

        self.assertEqual(
            self.repository.load_all(), [OneTimeRecipe("RX-0009", "Парацетамол 500 мг")]
        )

    def test_save_creates_missing_directory(self):
        path = self.directory / "архів" / "2026" / self.file_name
        repository = self.make_repository(path)

        repository.save_all(sample_recipes())

        self.assertEqual(repository.load_all(), sample_recipes())

    def test_save_leaves_only_the_registry_file(self):
        self.repository.save_all(sample_recipes())
        self.repository.save_all(sample_recipes())

        self.assertEqual([p.name for p in self.directory.iterdir()], [self.file_name])

    def test_interrupted_save_keeps_previous_file(self):
        self.repository.save_all(sample_recipes())
        before = self.path.read_bytes()

        def recipes_then_failure():
            yield OneTimeRecipe("RX-0009", "Парацетамол 500 мг")
            raise RuntimeError("збій посеред збереження")

        with self.assertRaises(RuntimeError):
            self.repository.save_all(recipes_then_failure())

        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([p.name for p in self.directory.iterdir()], [self.file_name])

    def test_unusable_location_is_reported_as_storage_error(self):
        self.path.mkdir()

        with self.assertRaises(StorageError):
            self.repository.load_all()
        with self.assertRaises(StorageError):
            self.repository.save_all(sample_recipes())

    def test_registry_service_works_on_top_of_the_adapter(self):
        self.repository.save_all(sample_recipes())
        service = RegistryService(self.repository)
        service.load()
        service.dispense("RX-0001")
        service.add("repeat", "RX-0005", "Еналаприл 10 мг")
        service.save()

        reopened = RegistryService(self.make_repository(self.path))
        reopened.load()

        self.assertEqual(
            [(r.recipe_id, r.kind, r.status.value) for r in reopened.recipes()],
            [
                ("RX-0001", "one_time", "dispensed"),
                ("RX-0002", "repeat", "active"),
                ("RX-0003", "controlled", "cancelled"),
                ("RX-0004", "one_time", "dispensed"),
                ("RX-0005", "repeat", "active"),
            ],
        )


class TextFileRepositoryTest(FileRepositoryContract, unittest.TestCase):
    file_name = "recipes.txt"

    def make_repository(self, path):
        return TextFileRecipeRepository(path)

    def test_reads_file_edited_by_an_operator(self):
        self.path.write_text(
            "# Реєстр рецептів складу\n"
            "id=RX-0001|kind=one_time|status=active|drug=Амоксицилін 500 мг\n"
            "\n"
            "   # наступний уже відпускали\n"
            "id=RX-0002|kind=repeat|status=active|drug=Метформін 850 мг|refills_left=2\n",
            encoding="utf-8",
        )

        self.assertEqual(
            self.repository.load_all(),
            [
                OneTimeRecipe("RX-0001", "Амоксицилін 500 мг"),
                RepeatRecipe("RX-0002", "Метформін 850 мг", refills_left=2),
            ],
        )

    def test_reads_file_saved_by_windows_notepad(self):
        text = "id=RX-0001|kind=one_time|status=cancelled|drug=Амоксицилін 500 мг\r\n"
        self.path.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))

        (recipe,) = self.repository.load_all()

        self.assertEqual(recipe.recipe_id, "RX-0001")
        self.assertEqual(recipe.drug, "Амоксицилін 500 мг")
        self.assertIs(recipe.status, RecipeStatus.CANCELLED)

    def test_writes_one_readable_line_per_recipe(self):
        self.repository.save_all(
            [
                OneTimeRecipe("RX-0001", "Амоксицилін 500 мг"),
                RepeatRecipe("RX-0002", "Метформін 850 мг", refills_left=2),
            ]
        )

        self.assertEqual(
            self.path.read_bytes().decode("utf-8"),
            "id=RX-0001|kind=one_time|status=active|drug=Амоксицилін 500 мг\n"
            "id=RX-0002|kind=repeat|status=active|drug=Метформін 850 мг|refills_left=2\n",
        )

    def test_special_characters_in_values_survive(self):
        for drug in (
            "Розчин 5% | 10 мл",
            "A=B",
            "C:\\склад\\полиця",
            "закінчується на \\",
            "два\nрядки",
            "старий\rперенос",
            "\\p та \\n як текст",
            "# не коментар",
        ):
            with self.subTest(drug=drug):
                self.repository.save_all([OneTimeRecipe("RX-0001", drug)])

                (recipe,) = self.repository.load_all()

                self.assertEqual(recipe.drug, drug)

    def test_broken_line_is_reported_with_its_number(self):
        self.path.write_text(
            "id=RX-0001|kind=one_time|status=active|drug=Амоксицилін 500 мг\n"
            "\n"
            "RX-0002 Метформін\n",
            encoding="utf-8",
        )

        with self.assertRaises(StorageError) as caught:
            self.repository.load_all()

        self.assertIn("рядок 3", str(caught.exception))

    def test_broken_lines_are_rejected(self):
        broken = {
            "no field names": "RX-0001 Амоксицилін",
            "empty field name": "id=RX-0001|=one_time|status=active|drug=Амоксицилін",
            "missing drug": "id=RX-0001|kind=one_time|status=active",
            "repeated field": "id=RX-0001|id=RX-0002|kind=one_time|status=active|drug=А",
            "unknown kind": "id=RX-0001|kind=homeopathic|status=active|drug=Кульки",
            "unknown status": "id=RX-0001|kind=one_time|status=lost|drug=Амоксицилін",
            "unknown escape": "id=RX-0001|kind=one_time|status=active|drug=А\\x",
            "dangling backslash": "id=RX-0001|kind=one_time|status=active|drug=А\\",
        }
        for name, line in broken.items():
            with self.subTest(case=name):
                self.path.write_text(line + "\n", encoding="utf-8")
                with self.assertRaises(StorageError):
                    self.repository.load_all()

    def test_file_in_wrong_encoding_is_reported(self):
        self.path.write_bytes("id=RX-0001|kind=one_time|status=active|drug=Амоксицилін".encode("cp1251"))

        with self.assertRaises(StorageError):
            self.repository.load_all()


class JsonFileRepositoryTest(FileRepositoryContract, unittest.TestCase):
    file_name = "recipes.json"

    def make_repository(self, path):
        return JsonFileRecipeRepository(path)

    def test_reads_plain_json_list(self):
        self.path.write_text(
            '[{"id": "RX-0001", "kind": "controlled", "status": "dispensed",'
            ' "drug": "Морфін 10 мг/мл"},'
            ' {"id": "RX-0002", "kind": "repeat", "status": "active",'
            ' "drug": "Метформін 850 мг", "refills_left": "2"}]',
            encoding="utf-8",
        )

        first, second = self.repository.load_all()

        self.assertIs(type(first), ControlledRecipe)
        self.assertIs(first.status, RecipeStatus.DISPENSED)
        self.assertEqual(second, RepeatRecipe("RX-0002", "Метформін 850 мг", refills_left=2))

    def test_writes_json_other_tools_can_read(self):
        self.repository.save_all([RepeatRecipe("RX-0002", "Метформін 850 мг", refills_left=2)])

        text = self.path.read_text(encoding="utf-8")

        self.assertEqual(
            json.loads(text),
            [
                {
                    "id": "RX-0002",
                    "kind": "repeat",
                    "status": "active",
                    "drug": "Метформін 850 мг",
                    "refills_left": "2",
                }
            ],
        )
        self.assertIn("Метформін", text)

    def test_broken_documents_are_rejected(self):
        broken = {
            "not json": "id=RX-0001|kind=one_time",
            "not a list": '{"id": "RX-0001"}',
            "item is not an object": '["RX-0001"]',
            "value is not a string": '[{"id": 1, "kind": "one_time", "status": "active", "drug": "А"}]',
            "missing drug": '[{"id": "RX-0001", "kind": "one_time", "status": "active"}]',
            "unknown kind": '[{"id": "RX-0001", "kind": "x", "status": "active", "drug": "А"}]',
        }
        for name, document in broken.items():
            with self.subTest(case=name):
                self.path.write_text(document, encoding="utf-8")
                with self.assertRaises(StorageError):
                    self.repository.load_all()


class DelayedRepositoryTest(unittest.TestCase):
    def test_pauses_before_loading_from_the_wrapped_repository(self):
        pauses = []
        repository = DelayedRepository(
            ListRepository(sample_recipes()), seconds=2.5, sleep=pauses.append
        )

        loaded = repository.load_all()

        self.assertEqual(pauses, [2.5])
        self.assertEqual(loaded, sample_recipes())

    def test_pauses_before_saving_to_the_wrapped_repository(self):
        pauses = []
        inner = ListRepository()
        repository = DelayedRepository(inner, seconds=2.5, sleep=pauses.append)

        repository.save_all(sample_recipes())

        self.assertEqual(pauses, [2.5])
        self.assertEqual(inner.load_all(), sample_recipes())

    def test_errors_of_the_wrapped_repository_pass_through(self):
        inner = ListRepository()
        inner.available = False
        repository = DelayedRepository(inner, seconds=0, sleep=lambda seconds: None)

        with self.assertRaises(StorageError):
            repository.load_all()
        with self.assertRaises(StorageError):
            repository.save_all(sample_recipes())


if __name__ == "__main__":
    unittest.main()
