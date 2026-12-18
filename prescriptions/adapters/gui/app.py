"""Вікно реєстру рецептів.

Керуючий адаптер: перетворює дії оператора на виклики сервісу ядра і показує
результат. Правил предметної області тут немає. Звернення до сховища
(завантаження, збереження) ідуть через ``BackgroundRunner`` і не займають
цикл подій.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, Dict, Optional

from prescriptions.core.errors import RegistryError
from prescriptions.core.recipes import Recipe, RecipeStatus
from prescriptions.core.service import RegistryService

from .background import BackgroundRunner

TITLE = "Реєстр рецептів — Farma Inc."

_COLUMNS = (("id", "ID", 150), ("kind", "Тип", 190), ("status", "Статус", 150))
_ROW_COLOURS = {
    RecipeStatus.DISPENSED: "#6b7280",
    RecipeStatus.CANCELLED: "#b91c1c",
}


class RegistryApp(ttk.Frame):
    def __init__(self, master: tk.Misc, service: RegistryService) -> None:
        super().__init__(master, padding=10)
        self._service = service
        self._runner = BackgroundRunner(self.after)
        self._recipes: Dict[str, Recipe] = {}
        self.buttons: Dict[str, ttk.Button] = {}

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._build_toolbar()
        self._build_table()
        self._build_status_bar()
        self._update_controls()

    # --- побудова вікна ---------------------------------------------------

    def _build_toolbar(self) -> None:
        toolbar = ttk.Frame(self)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        actions = (
            ("load", "Завантажити", self.load),
            ("save", "Зберегти", self.save),
            ("add", "Додати…", self.ask_new_recipe),
            ("dispense", "Відпустити", self.dispense_selected),
            ("cancel", "Скасувати рецепт", self.cancel_selected),
        )
        for column, (name, text, command) in enumerate(actions):
            button = ttk.Button(toolbar, text=text, command=command)
            button.grid(row=0, column=column, padx=(0, 6))
            self.buttons[name] = button

    def _build_table(self) -> None:
        frame = ttk.Frame(self)
        frame.grid(row=1, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            frame,
            columns=[name for name, _, _ in _COLUMNS],
            show="headings",
            selectmode="browse",
        )
        for name, text, width in _COLUMNS:
            self.tree.heading(name, text=text, anchor="w")
            self.tree.column(name, width=width, anchor="w")
        for status, colour in _ROW_COLOURS.items():
            self.tree.tag_configure(status.value, foreground=colour)
        self.tree.bind("<<TreeviewSelect>>", lambda event: self._update_controls())
        self.tree.grid(row=0, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)

    def _build_status_bar(self) -> None:
        self._details = ttk.Label(self)
        self._details.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        bar = ttk.Frame(self)
        bar.grid(row=3, column=0, sticky="ew", pady=(4, 0))
        bar.columnconfigure(0, weight=1)
        self._status = ttk.Label(bar, text="Реєстр ще не завантажено")
        self._status.grid(row=0, column=0, sticky="w")
        self._progress = ttk.Progressbar(bar, mode="indeterminate", length=140)
        self._progress.grid(row=0, column=1, sticky="e")
        self._progress.grid_remove()

    # --- довгі дії: у фоні ------------------------------------------------

    @property
    def busy(self) -> bool:
        """Чи триває завантаження або збереження."""
        return self._runner.busy

    def load(self) -> None:
        if self.busy:
            return
        if self._service.has_unsaved_changes and not messagebox.askokcancel(
            TITLE,
            "Незбережені зміни буде втрачено. Перечитати реєстр зі сховища?",
            parent=self,
        ):
            return
        self._run_in_background("Завантаження рецептів…", self._service.load, self._on_loaded)

    def save(self, then: Optional[Callable[[], None]] = None) -> None:
        """Зберегти реєстр; ``then`` викликається після успішного збереження."""
        if self.busy:
            return

        def on_saved(count: int) -> None:
            self._update_controls()
            self._set_status(f"Збережено рецептів: {count}")
            if then is not None:
                then()

        self._run_in_background("Збереження рецептів…", self._service.save, on_saved)

    def _on_loaded(self, count: int) -> None:
        self._refresh()
        self._set_status(f"Завантажено рецептів: {count}")

    def _run_in_background(
        self, message: str, work: Callable[[], int], on_done: Callable[[int], None]
    ) -> None:
        def finished(result: int) -> None:
            self._hide_progress()
            on_done(result)

        self._runner.submit(work, on_done=finished, on_error=self._on_background_error)
        self._set_status(message)
        self._progress.grid()
        self._progress.start(12)
        self._update_controls()

    def _on_background_error(self, error: Exception) -> None:
        self._hide_progress()
        self._update_controls()
        self._set_status("Операцію не виконано")
        if isinstance(error, RegistryError):
            message = str(error)
        else:
            message = f"Неочікувана помилка: {error!r}"
        messagebox.showerror(TITLE, message, parent=self)

    def _set_status(self, text: str) -> None:
        self._status.configure(text=text)

    def _hide_progress(self) -> None:
        self._progress.stop()
        self._progress.grid_remove()

    # --- швидкі дії: одразу -----------------------------------------------

    def ask_new_recipe(self) -> None:
        if self.busy:
            return
        dialog = AddRecipeDialog(self, self._service.kinds(), self.add_recipe)
        self.wait_window(dialog)

    def add_recipe(self, kind: str, recipe_id: str, drug: str) -> Optional[str]:
        """Додати рецепт. Повертає текст помилки або ``None``, якщо додано."""
        try:
            recipe = self._service.add(kind, recipe_id, drug)
        except RegistryError as exc:
            return str(exc)
        self._refresh(select=recipe.recipe_id)
        self._set_status(f"Додано рецепт {recipe.recipe_id}")
        return None

    def dispense_selected(self) -> None:
        self._change_selected(self._service.dispense, "Відпущено за рецептом {}")

    def cancel_selected(self) -> None:
        recipe_id = self._selected_id()
        if recipe_id is None or self.busy or not messagebox.askyesno(
            TITLE, f"Скасувати рецепт {recipe_id}? Цю дію не можна відмінити.", parent=self
        ):
            return
        self._change_selected(self._service.cancel, "Скасовано рецепт {}")

    def _change_selected(self, action: Callable[[str], Recipe], done_message: str) -> None:
        recipe_id = self._selected_id()
        if recipe_id is None or self.busy:
            return
        try:
            action(recipe_id)
        except RegistryError as exc:
            messagebox.showerror(TITLE, str(exc), parent=self)
            return
        self._refresh(select=recipe_id)
        self._set_status(done_message.format(recipe_id))

    def on_close(self) -> None:
        """Закрити вікно, запропонувавши зберегти зміни."""
        window = self.winfo_toplevel()
        if self.busy:
            self._set_status("Зачекайте, операція ще триває…")
            return
        if self._service.has_unsaved_changes:
            answer = messagebox.askyesnocancel(
                TITLE, "Зберегти зміни перед виходом?", parent=self
            )
            if answer is None:
                return
            if answer:
                self.save(then=window.destroy)
                return
        window.destroy()

    # --- відображення -----------------------------------------------------

    def _selected_id(self) -> Optional[str]:
        selection = self.tree.selection()
        return selection[0] if selection else None

    def _refresh(self, select: Optional[str] = None) -> None:
        """Перемалювати таблицю за поточним станом реєстру."""
        selected = select or self._selected_id()
        self._recipes = {recipe.recipe_id: recipe for recipe in self._service.recipes()}
        self.tree.delete(*self.tree.get_children())
        for recipe in self._recipes.values():
            self.tree.insert(
                "",
                "end",
                iid=recipe.recipe_id,
                values=(recipe.recipe_id, recipe.title, recipe.status.label),
                tags=(recipe.status.value,),
            )
        if selected in self._recipes:
            self.tree.selection_set(selected)
            self.tree.see(selected)
        self._update_controls()

    def _update_controls(self) -> None:
        busy = self.busy
        selected = self._recipes.get(self._selected_id() or "")
        can_change = (
            not busy and selected is not None and selected.status is RecipeStatus.ACTIVE
        )
        enabled = {
            "load": not busy,
            "save": not busy,
            "add": not busy,
            "dispense": can_change,
            "cancel": can_change,
        }
        for name, is_enabled in enabled.items():
            self.buttons[name].state(["!disabled" if is_enabled else "disabled"])
        self._details.configure(text=selected.describe() if selected is not None else "")
        marker = " *" if self._service.has_unsaved_changes else ""
        self.winfo_toplevel().title(TITLE + marker)


class AddRecipeDialog(tk.Toplevel):
    """Форма нового рецепта. Типи бере зі списку ядра, тож нові типи з'являються самі."""

    def __init__(
        self,
        parent: tk.Misc,
        kinds: Dict[str, str],
        submit: Callable[[str, str, str], Optional[str]],
    ) -> None:
        super().__init__(parent)
        self.title("Новий рецепт")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self._submit = submit
        self._kinds = list(kinds)

        body = ttk.Frame(self, padding=12)
        body.grid(sticky="nsew")
        body.columnconfigure(1, weight=1)

        ttk.Label(body, text="ID рецепта").grid(row=0, column=0, sticky="w", pady=3)
        self._id_entry = ttk.Entry(body, width=32)
        self._id_entry.grid(row=0, column=1, sticky="ew", padx=(8, 0), pady=3)

        ttk.Label(body, text="Препарат").grid(row=1, column=0, sticky="w", pady=3)
        self._drug_entry = ttk.Entry(body, width=32)
        self._drug_entry.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=3)

        ttk.Label(body, text="Тип").grid(row=2, column=0, sticky="w", pady=3)
        self._kind_box = ttk.Combobox(
            body, state="readonly", values=[kinds[kind] for kind in self._kinds]
        )
        if self._kinds:
            self._kind_box.current(0)
        self._kind_box.grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=3)

        self._error = ttk.Label(body, foreground="#b91c1c", wraplength=300)
        self._error.grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))

        buttons = ttk.Frame(body)
        buttons.grid(row=4, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(buttons, text="Скасувати", command=self.destroy).grid(row=0, column=0)
        ttk.Button(buttons, text="Додати", command=self._on_submit, default="active").grid(
            row=0, column=1, padx=(6, 0)
        )

        self.bind("<Return>", lambda event: self._on_submit())
        self.bind("<Escape>", lambda event: self.destroy())
        self._id_entry.focus_set()
        self.wait_visibility()
        self.grab_set()

    def _on_submit(self) -> None:
        index = self._kind_box.current()
        if index < 0:
            self._error.configure(text="Оберіть тип рецепта")
            return
        error = self._submit(self._kinds[index], self._id_entry.get(), self._drug_entry.get())
        if error is None:
            self.destroy()
        else:
            self._error.configure(text=error)


def run(service: RegistryService) -> None:
    """Відкрити вікно реєстру і працювати, доки його не закриють."""
    root = tk.Tk()
    root.geometry("660x420")
    root.minsize(560, 320)
    style = ttk.Style(root)
    if style.theme_use() == "default" and "clam" in style.theme_names():
        style.theme_use("clam")
    app = RegistryApp(root, service)
    app.pack(fill="both", expand=True)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.after(0, app.load)
    root.mainloop()
