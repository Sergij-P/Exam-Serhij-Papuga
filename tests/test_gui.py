"""Вікно реєстру: таблиця рецептів і робота без зависань.

Потребує Tkinter і графічного дисплея; без них тести пропускаються.
"""
import gc
import time
import unittest
from unittest import mock

try:
    import tkinter as tk
except ImportError:  # Python без Tkinter
    tk = None

from prescriptions.core.recipes import (
    ControlledRecipe,
    OneTimeRecipe,
    Recipe,
    RecipeStatus,
    RepeatRecipe,
)
from prescriptions.core.service import RegistryService
from tests.fakes import GatedRepository, ListRepository


def stored_recipes():
    closed = ControlledRecipe("RX-0003", "Морфін 10 мг/мл")
    closed.dispense()
    return [
        OneTimeRecipe("RX-0001", "Амоксицилін 500 мг"),
        RepeatRecipe("RX-0002", "Метформін 850 мг", refills_left=2),
        closed,
    ]


@unittest.skipIf(tk is None, "Tkinter не встановлено")
class RegistryAppTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"немає графічного дисплея: {exc}")
        self.root.withdraw()
        self.addCleanup(self.close_window)
        for name, answer in (("showerror", None), ("askyesno", True), ("askokcancel", True)):
            patcher = mock.patch(
                f"prescriptions.adapters.gui.app.messagebox.{name}", return_value=answer
            )
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    # --- допоміжне --------------------------------------------------------

    def close_window(self):
        self.root.destroy()
        del self.root
        # Об'єкти Tk мають зникнути в цьому потоці, а не у фоновому потоці іншого тесту.
        gc.collect()

    def make_app(self, repository):
        from prescriptions.adapters.gui.app import RegistryApp

        self.service = RegistryService(repository)
        app = RegistryApp(self.root, self.service)
        app.pack(fill="both", expand=True)
        return app

    def loaded_app(self, repository=None):
        app = self.make_app(repository or ListRepository(stored_recipes()))
        app.load()
        self.pump_until(lambda: not app.busy)
        return app

    def pump_until(self, condition, timeout=3.0):
        deadline = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > deadline:
                self.fail("вікно не дочекалося завершення операції")
            self.root.update()
            time.sleep(0.002)

    def count_event_loop_ticks(self, seconds):
        """Скільки разів цикл подій встиг виконати таймер за ``seconds``."""
        ticks = []
        timer = [None]

        def tick():
            ticks.append(1)
            timer[0] = self.root.after(10, tick)

        timer[0] = self.root.after(10, tick)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.002)
        self.root.after_cancel(timer[0])
        return len(ticks)

    def rows(self, app):
        return [
            tuple(app.tree.set(item, column) for column in ("id", "kind", "status"))
            for item in app.tree.get_children()
        ]

    def select(self, app, recipe_id):
        app.tree.selection_set(recipe_id)
        self.root.update()

    def enabled(self, app, *names):
        return [not app.buttons[name].instate(["disabled"]) for name in names]

    # --- таблиця ----------------------------------------------------------

    def test_table_has_id_type_and_status_columns(self):
        app = self.make_app(ListRepository())

        headings = [app.tree.heading(column, "text") for column in app.tree["columns"]]

        self.assertEqual(headings, ["ID", "Тип", "Статус"])

    def test_load_shows_every_recipe_as_a_row(self):
        app = self.loaded_app()

        self.assertEqual(
            self.rows(app),
            [
                ("RX-0001", "Разовий", "Активний"),
                ("RX-0002", "Багаторазовий", "Активний"),
                ("RX-0003", "Підконтрольний", "Відпущено"),
            ],
        )

    def test_row_of_a_new_recipe_type_shows_its_title(self):
        with mock.patch.dict(Recipe._registry):

            class CourseRecipe(Recipe, kind="course", title="Курсовий"):
                def _on_dispense(self):
                    return RecipeStatus.DISPENSED

            app = self.loaded_app(ListRepository([CourseRecipe("RX-0500", "Азитроміцин 500 мг")]))

            self.assertEqual(self.rows(app), [("RX-0500", "Курсовий", "Активний")])

    # --- без зависань -----------------------------------------------------

    def test_window_keeps_running_while_recipes_are_loading(self):
        repository = GatedRepository(stored_recipes())
        self.addCleanup(repository.gate.set)
        app = self.make_app(repository)

        started = time.monotonic()
        app.load()
        returned_after = time.monotonic() - started
        self.assertTrue(repository.started.wait(2))
        ticks = self.count_event_loop_ticks(0.3)

        self.assertLess(returned_after, 0.5, "load() чекав на сховище")
        self.assertGreaterEqual(ticks, 5, "цикл подій стояв під час завантаження")
        self.assertTrue(app.busy)
        self.assertEqual(self.rows(app), [])
        self.assertEqual(self.enabled(app, "load", "save", "add"), [False, False, False])

        repository.gate.set()
        self.pump_until(lambda: not app.busy)

        self.assertEqual(len(self.rows(app)), 3)
        self.assertEqual(self.enabled(app, "load", "save", "add"), [True, True, True])

    def test_window_keeps_running_while_recipes_are_saving(self):
        repository = GatedRepository(stored_recipes())
        self.addCleanup(repository.gate.set)
        repository.gate.set()
        app = self.loaded_app(repository)
        self.assertIsNone(app.add_recipe("one_time", "RX-0004", "Ібупрофен 200 мг"))
        repository.gate.clear()
        repository.started.clear()

        started = time.monotonic()
        app.save()
        returned_after = time.monotonic() - started
        self.assertTrue(repository.started.wait(2))
        ticks = self.count_event_loop_ticks(0.3)

        self.assertLess(returned_after, 0.5, "save() чекав на сховище")
        self.assertGreaterEqual(ticks, 5, "цикл подій стояв під час збереження")
        self.assertTrue(app.busy)
        self.assertEqual(len(repository.records), 3)

        repository.gate.set()
        self.pump_until(lambda: not app.busy)

        self.assertEqual([r["id"] for r in repository.records][-1], "RX-0004")
        self.assertFalse(self.service.has_unsaved_changes)

    def test_second_load_is_ignored_while_the_first_is_running(self):
        repository = GatedRepository(stored_recipes())
        self.addCleanup(repository.gate.set)
        app = self.make_app(repository)
        app.load()
        self.assertTrue(repository.started.wait(2))

        app.load()
        app.save()
        repository.gate.set()
        self.pump_until(lambda: not app.busy)

        self.assertEqual(len(self.rows(app)), 3)
        self.showerror.assert_not_called()

    def test_storage_error_is_shown_and_window_stays_usable(self):
        repository = ListRepository(stored_recipes())
        app = self.loaded_app(repository)
        repository.available = False

        app.load()
        self.pump_until(lambda: not app.busy)

        self.showerror.assert_called_once()
        self.assertIn("сховище недоступне", self.showerror.call_args.args[1])
        self.assertEqual(len(self.rows(app)), 3)
        self.assertEqual(self.enabled(app, "load", "save", "add"), [True, True, True])

    # --- дії оператора ----------------------------------------------------

    def test_dispense_button_closes_the_selected_recipe(self):
        app = self.loaded_app()
        self.select(app, "RX-0001")

        app.buttons["dispense"].invoke()

        self.assertEqual(self.rows(app)[0], ("RX-0001", "Разовий", "Відпущено"))
        self.assertEqual(self.rows(app)[1], ("RX-0002", "Багаторазовий", "Активний"))
        self.assertEqual(app.tree.selection(), ("RX-0001",))

    def test_cancel_button_cancels_the_selected_recipe_after_confirmation(self):
        app = self.loaded_app()
        self.select(app, "RX-0002")

        app.buttons["cancel"].invoke()

        self.askyesno.assert_called_once()
        self.assertEqual(self.rows(app)[1], ("RX-0002", "Багаторазовий", "Скасовано"))

    def test_declined_confirmation_keeps_the_recipe_active(self):
        app = self.loaded_app()
        self.select(app, "RX-0002")
        self.askyesno.return_value = False

        app.buttons["cancel"].invoke()

        self.assertEqual(self.rows(app)[1], ("RX-0002", "Багаторазовий", "Активний"))
        self.assertFalse(self.service.has_unsaved_changes)

    def test_action_buttons_are_enabled_only_for_an_active_selection(self):
        app = self.loaded_app()
        without_selection = self.enabled(app, "dispense", "cancel")

        self.select(app, "RX-0002")
        with_active = self.enabled(app, "dispense", "cancel")
        self.select(app, "RX-0003")
        with_closed = self.enabled(app, "dispense", "cancel")

        self.assertEqual(without_selection, [False, False])
        self.assertEqual(with_active, [True, True])
        self.assertEqual(with_closed, [False, False])

    def test_added_recipe_appears_as_the_last_row(self):
        app = self.loaded_app()

        error = app.add_recipe("repeat", "RX-0004", "Еналаприл 10 мг")

        self.assertIsNone(error)
        self.assertEqual(self.rows(app)[-1], ("RX-0004", "Багаторазовий", "Активний"))
        self.assertEqual(app.tree.selection(), ("RX-0004",))

    def test_rejected_recipe_returns_the_reason_and_adds_no_row(self):
        app = self.loaded_app()

        error = app.add_recipe("one_time", "RX-0001", "Ібупрофен 200 мг")

        self.assertIn("RX-0001", error)
        self.assertEqual(len(self.rows(app)), 3)

    def test_id_that_looks_like_a_number_is_kept_as_text(self):
        app = self.loaded_app(ListRepository([OneTimeRecipe("0042", "Ібупрофен 200 мг")]))
        self.select(app, "0042")

        app.buttons["dispense"].invoke()

        self.assertEqual(self.rows(app), [("0042", "Разовий", "Відпущено")])

    def test_title_marks_unsaved_changes(self):
        app = self.loaded_app()
        clean_title = self.root.title()
        self.select(app, "RX-0001")

        app.buttons["dispense"].invoke()
        changed_title = self.root.title()
        app.save()
        self.pump_until(lambda: not app.busy)

        self.assertFalse(clean_title.endswith("*"))
        self.assertTrue(changed_title.endswith("*"))
        self.assertEqual(self.root.title(), clean_title)


if __name__ == "__main__":
    unittest.main()
