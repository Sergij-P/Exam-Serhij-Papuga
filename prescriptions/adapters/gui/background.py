"""Запуск довгих дій поза циклом подій інтерфейсу."""
from __future__ import annotations

import queue
import threading
from typing import Callable, Tuple, TypeVar

T = TypeVar("T")
Schedule = Callable[[int, Callable[[], None]], object]


class BackgroundRunner:
    """Виконує роботу у фоновому потоці, а результат віддає в потоці інтерфейсу.

    Tkinter не можна чіпати з інших потоків, тому робочий потік лише кладе
    результат у чергу. Чергу розбирає функція, яку цикл подій викликає через
    ``schedule`` (для Tkinter це ``widget.after``), тож ``on_done`` і
    ``on_error`` завжди виконуються в потоці інтерфейсу.
    """

    def __init__(self, schedule: Schedule, poll_ms: int = 40) -> None:
        self._schedule = schedule
        self._poll_ms = poll_ms
        self._finished: "queue.Queue[Tuple[Callable[[object], None], object]]" = queue.Queue()
        self._pending = 0
        self._polling = False

    @property
    def busy(self) -> bool:
        """Чи є робота, результат якої ще не доставлено."""
        return self._pending > 0

    def submit(
        self,
        work: Callable[[], T],
        on_done: Callable[[T], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        """Запустити ``work`` у фоні й одразу повернути керування."""

        def run() -> None:
            try:
                result = work()
            except Exception as exc:
                self._finished.put((on_error, exc))
            else:
                self._finished.put((on_done, result))

        self._pending += 1
        threading.Thread(target=run, daemon=True).start()
        if not self._polling:
            self._polling = True
            self._schedule(self._poll_ms, self._poll)

    def _poll(self) -> None:
        self._polling = False
        try:
            while True:
                try:
                    callback, payload = self._finished.get_nowait()
                except queue.Empty:
                    break
                self._pending -= 1
                callback(payload)
        finally:
            # Навіть якщо обробник результату впав, решту робіт треба доставити.
            if self._pending and not self._polling:
                self._polling = True
                self._schedule(self._poll_ms, self._poll)
