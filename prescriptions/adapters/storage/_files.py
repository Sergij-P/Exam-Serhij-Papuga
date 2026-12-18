"""Спільне для файлових адаптерів: читання і безпечний запис тексту."""
from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Optional

from prescriptions.core.errors import StorageError


def read_text(path: Path) -> Optional[str]:
    """Прочитати файл у UTF-8 (з BOM чи без). ``None``, якщо файла ще немає."""
    try:
        return path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError as exc:
        raise StorageError(f"{path}: файл не в кодуванні UTF-8") from exc
    except OSError as exc:
        raise StorageError(f"{path}: не вдалося прочитати файл ({exc.strerror or exc})") from exc


def write_text_atomically(path: Path, text: str) -> None:
    """Записати файл так, щоб збій не зіпсував попередню версію.

    Текст пишеться у тимчасовий файл поруч, який потім замінює основний.
    """
    temporary = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(temporary, path)
    except OSError as exc:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise StorageError(f"{path}: не вдалося записати файл ({exc.strerror or exc})") from exc
