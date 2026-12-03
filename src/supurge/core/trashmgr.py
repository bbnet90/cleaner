"""Çöp kutusu yöneticisi (FreeDesktop Trash kuralı, yalnızca ~/.local/share/Trash).

- Taşıma yalnızca `rename` ile yapılır. Farklı diskte kopyalayıp silme yoktur,
  bu durumda TrashError(cross_device=True) fırlatılır.
- Öğe önce `.trashinfo` kaydı (özel oluşturma) sonra dosya taşınarak çöp kutusuna girer.
- Temizlik yalnızca çalışma başında alınan TrashSnapshot listesindeki adlara yapılır.
"""

from __future__ import annotations

import errno
import os
import shutil
import stat
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote

from .models import TrashRecord, TrashSnapshot


class TrashError(RuntimeError):
    def __init__(self, message: str, cross_device: bool = False):
        super().__init__(message)
        self.cross_device = cross_device


def default_trash_dir(home: str | Path) -> str:
    return str(Path(home) / ".local" / "share" / "Trash")


def _valid_name(name: str) -> bool:
    return bool(name) and name not in (".", "..") and "/" not in name and "\x00" not in name


class TrashManager:
    def __init__(self, trash_dir: str | Path):
        self.dir = os.path.normpath(str(trash_dir))
        self.files = os.path.join(self.dir, "files")
        self.info = os.path.join(self.dir, "info")

    def _ensure(self) -> None:
        for d in (self.files, self.info):
            os.makedirs(d, mode=0o700, exist_ok=True)

    def trash(self, path: str, scope_root: str = "", now: float | None = None) -> TrashRecord:
        """Bir dosya ya da klasörü çöp kutusuna taşır."""
        path = os.path.normpath(path)
        if not os.path.lexists(path):
            raise TrashError("öğe yok")
        base = os.path.basename(path)
        if not _valid_name(base):
            raise TrashError("geçersiz ad")
        try:
            self._ensure()
        except OSError as e:
            raise TrashError(f"çöp kutusu hazırlanamadı: {e.strerror}") from e

        when = datetime.fromtimestamp(time.time() if now is None else now)
        content = (
            "[Trash Info]\n"
            f"Path={quote(path, safe='/')}\n"
            f"DeletionDate={when.strftime('%Y-%m-%dT%H:%M:%S')}\n"
        )
        info_path = name = None
        for n in range(1, 1000):
            cand = base if n == 1 else f"{base}.{n}"
            cand_info = os.path.join(self.info, cand + ".trashinfo")
            if os.path.lexists(os.path.join(self.files, cand)):
                continue
            try:
                fd = os.open(cand_info, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                continue
            except OSError as e:
                raise TrashError(f"kayıt oluşturulamadı: {e.strerror}") from e
            try:
                os.write(fd, content.encode("utf-8"))
            finally:
                os.close(fd)
            info_path, name = cand_info, cand
            break
        if name is None or info_path is None:
            raise TrashError("benzersiz ad bulunamadı")

        dest = os.path.join(self.files, name)
        try:
            os.rename(path, dest)
        except OSError as e:
            try:
                os.unlink(info_path)
            except OSError:
                pass
            if e.errno == errno.EXDEV:
                raise TrashError("farklı diskte, çöp kutusuna taşınamaz", cross_device=True) from e
            raise TrashError(f"taşınamadı: {e.strerror}") from e
        return TrashRecord(original_path=path, trashed_name=name, trashed_path=dest,
                           info_path=info_path, scope_root=scope_root)

    def restore(self, record: TrashRecord) -> str:
        """Çöp kutusundaki öğeyi özgün yerine geri koyar. Hedef doluysa reddeder."""
        src, dst = record.trashed_path, record.original_path
        if not os.path.lexists(src):
            raise TrashError("çöp kutusunda yok")
        if os.path.lexists(dst):
            raise TrashError("hedef zaten var")
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.rename(src, dst)
        except OSError as e:
            raise TrashError(f"geri konamadı: {e.strerror}") from e
        try:
            os.unlink(record.info_path)
        except OSError:
            pass
        return dst

    def snapshot(self, now: float | None = None) -> TrashSnapshot:
        try:
            names = frozenset(os.listdir(self.files))
        except OSError:
            names = frozenset()
        return TrashSnapshot(names=names, trash_dir=self.dir,
                             taken_at=time.time() if now is None else now)

    def remove_entry(self, name: str) -> None:
        """Çöp kutusundaki bir öğeyi ve kaydını kalıcı siler. Ad yalnızca dosya adı olabilir."""
        if not _valid_name(name):
            raise TrashError("geçersiz ad")
        target = os.path.join(self.files, name)
        try:
            st = os.lstat(target)
            if stat.S_ISDIR(st.st_mode):
                shutil.rmtree(target)
            else:
                os.unlink(target)
        except FileNotFoundError:
            pass
        except OSError as e:
            raise TrashError(f"silinemedi: {e.strerror}") from e
        try:
            os.unlink(os.path.join(self.info, name + ".trashinfo"))
        except OSError:
            pass


def read_original_path(info_path: str) -> str | None:
    """`.trashinfo` içindeki özgün yolu okur."""
    try:
        with open(info_path, encoding="utf-8") as f:
            in_section = False
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    in_section = line == "[Trash Info]"
                elif in_section and line.startswith("Path="):
                    return unquote(line.split("=", 1)[1])
    except (OSError, UnicodeDecodeError):
        return None
    return None
