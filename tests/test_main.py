"""Точка входу: вибір адаптера сховища за аргументами запуску."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import main
from prescriptions.core.recipes import OneTimeRecipe


class BuildRepositoryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "registry"
        self.recipes = [OneTimeRecipe("RX-0001", "Амоксицилін 500 мг")]

    def test_txt_storage_writes_one_line_per_recipe(self):
        main.build_repository("txt", self.path).save_all(self.recipes)

        self.assertEqual(
            self.path.read_text(encoding="utf-8"),
            "id=RX-0001|kind=one_time|status=active|drug=Амоксицилін 500 мг\n",
        )

    def test_json_storage_writes_json(self):
        main.build_repository("json", self.path).save_all(self.recipes)

        document = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual([item["id"] for item in document], ["RX-0001"])

    def test_delay_slows_the_chosen_storage_down(self):
        pauses = []
        repository = main.build_repository("txt", self.path, delay=1.5, sleep=pauses.append)

        repository.save_all(self.recipes)
        loaded = repository.load_all()

        self.assertEqual(pauses, [1.5, 1.5])
        self.assertEqual(loaded, self.recipes)

    def test_without_delay_storage_is_not_slowed_down(self):
        pauses = []
        repository = main.build_repository("txt", self.path, sleep=pauses.append)

        repository.save_all(self.recipes)

        self.assertEqual(pauses, [])


class ParseArgsTest(unittest.TestCase):
    def test_text_file_without_delay_is_the_default(self):
        args = main.parse_args([])

        self.assertEqual((args.storage, args.file, args.delay), ("txt", None, 0.0))

    def test_storage_file_and_delay_can_be_chosen(self):
        args = main.parse_args(["--storage", "json", "--file", "x.json", "--delay", "2.5"])

        self.assertEqual((args.storage, args.file, args.delay), ("json", Path("x.json"), 2.5))

    def test_invalid_arguments_are_rejected(self):
        for argv in (["--storage", "xml"], ["--delay", "-1"], ["--delay", "швидко"]):
            with self.subTest(argv=argv):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        main.parse_args(argv)


if __name__ == "__main__":
    unittest.main()
