# -*- coding: utf-8 -*-
"""
planner.tools.fs_edit — edycja pliku z diffem i backupem (MVP)

Zakres:
- Symulacja (dry_run=True): pokaż unified diff pomiędzy obecną a nową treścią.
- Wykonanie (dry_run=False): zrób backup, zapisz nową treść atomowo, zachowaj tryb i właściciela.
- Snapshot: metadane pliku (size, mtime_ns, sha256) do wykazania `changes`.

Argumenty (args):
- path: str           (wymagane; ścieżka absolutna)
- content: str        (wymagane; docelowa treść pliku)
- create_dirs: bool   (domyślnie True; utwórz katalogi)
- ensure_nl: bool     (domyślnie True; upewnij się, że kończy się \n)
- backup: bool        (domyślnie True; wykonaj *.bak.TIMESTAMP przed zapisem)

Uwaga:
- Polityka allow/deny ścieżek jest egzekwowana w planner.guard.validate_plan (osobny etap).
- Ten tool nie wywołuje `sudo`; jeśli krok wymaga roota, ustaw `requires_root=True` w Step.
"""
from __future__ import annotations

import hashlib
import os
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .base import Tool, ToolResult

# Fallback na wbudowane difflib (nie wymagamy utils.diff)
import difflib


def _unified_diff(old_text: str, new_text: str, *, path: str) -> str:
    old_lines = old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    diff = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile=f"{path} (old)",
        tofile=f"{path} (new)",
        lineterm="",
        n=3,
    )
    return "\n".join(diff)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except Exception:
        # awaryjnie czytaj binarnie i dekoduj z zamianą
        try:
            return path.read_bytes().decode("utf-8", errors="replace")
        except Exception:
            return ""


def _sha256(txt: str) -> str:
    return hashlib.sha256(txt.encode("utf-8", errors="replace")).hexdigest()


@dataclass
class _FileMeta:
    exists: bool
    size: int
    mtime_ns: int
    mode: int
    owner_uid: int
    owner_gid: int
    sha256: str


def _stat_meta(path: Path) -> _FileMeta:
    try:
        st = path.stat()
        txt = _read_text(path)
        return _FileMeta(
            exists=True,
            size=int(st.st_size),
            mtime_ns=int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))),
            mode=stat.S_IMODE(st.st_mode),
            owner_uid=st.st_uid if hasattr(st, "st_uid") else -1,
            owner_gid=st.st_gid if hasattr(st, "st_gid") else -1,
            sha256=_sha256(txt),
        )
    except FileNotFoundError:
        return _FileMeta(False, 0, 0, 0o644, -1, -1, _sha256(""))
    except Exception:
        return _FileMeta(False, 0, 0, 0o644, -1, -1, _sha256(""))


class FsEditTool(Tool):
    name = "fs.edit"
    CAP = {"simulate": True, "rollback": True, "requires_tty": False}

    # --- przygotowanie ------------------------------------------------------

    def prepare(self, args: Dict[str, Any]) -> Dict[str, Any]:
        a = dict(args or {})
        path = Path(str(a.get("path") or a.get("file") or a.get("target") or "")).expanduser()
        if not str(path):
            raise ValueError("fs.edit: wymagany args.path (lub file/target)")
        if not str(path).startswith("/"):
            raise ValueError(f"fs.edit: ścieżka musi być absolutna: {path}")
        a["path"] = path
        content = a.get("content")
        if not isinstance(content, str):
            raise ValueError("fs.edit: wymagany args.content (str)")
        a["content"] = content
        a["create_dirs"] = bool(a.get("create_dirs", True))
        a["ensure_nl"] = bool(a.get("ensure_nl", True))
        a["backup"] = bool(a.get("backup", True))
        return a

    # --- snapshot -----------------------------------------------------------

    def snapshot(self, args: Dict[str, Any]) -> Dict[str, Any]:
        a = self.prepare(args)
        path: Path = a["path"]
        meta = _stat_meta(path)
        return {
            "path": str(path),
            "exists": meta.exists,
            "size": meta.size,
            "mtime_ns": meta.mtime_ns,
            "mode": meta.mode,
            "owner_uid": meta.owner_uid,
            "owner_gid": meta.owner_gid,
            "sha256": meta.sha256,
        }

    # --- simulate ------------------------------------------------------------

    def simulate(self, args: Dict[str, Any]) -> Tuple[str, int]:
        a = self.prepare(args)
        path: Path = a["path"]
        new = a["content"]
        if a["ensure_nl"] and not new.endswith("\n"):
            new += "\n"
        old = _read_text(path)

        if old == new:
            preview = f"[simulate] {path}: brak zmian\n"
            return (preview, 0)

        diff = _unified_diff(old, new, path=str(path))
        lines = [f"[simulate] {path}", diff or "(no diff)"]
        return ("\n".join(lines), 0)

    # --- execute -------------------------------------------------------------

    def execute(self, args: Dict[str, Any]) -> Tuple[str, int]:
        a = self.prepare(args)
        path: Path = a["path"]
        new = a["content"]
        if a["ensure_nl"] and not new.endswith("\n"):
            new += "\n"

        old = _read_text(path)
        if old == new:
            return (f"{path}: content already up-to-date", 0)

        # Przygotuj katalog
        if a["create_dirs"]:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
            except Exception as e:
                return (f"{path}: nie można utworzyć katalogu: {e}", 1)

        # Backup (jeśli istnieje plik)
        backup_path = None
        if a["backup"] and path.exists():
            ts = time.strftime("%Y%m%d%H%M%S", time.gmtime())
            backup_path = Path(str(path) + f".bak.{ts}")
            try:
                # prosta kopia – odczyt + zapis; dla plików dużych można użyć shutil.copy2
                data = path.read_bytes()
                backup_path.write_bytes(data)
                try:
                    st = path.stat()
                    os.chmod(backup_path, stat.S_IMODE(st.st_mode))
                except Exception:
                    pass
            except Exception as e:
                return (f"{path}: nie można wykonać backupu: {e}", 1)

        # Zapis atomowy: tmp + os.replace
        try:
            with tempfile.NamedTemporaryFile("w", delete=False, dir=str(path.parent), encoding="utf-8") as tf:
                tmp_name = tf.name
                tf.write(new)
            # Ustal tryb jak w istniejącym pliku (jeśli był), inaczej 0644
            mode = 0o644
            try:
                st = path.stat()
                mode = stat.S_IMODE(st.st_mode)
            except Exception:
                pass
            os.chmod(tmp_name, mode)
            os.replace(tmp_name, str(path))
        except Exception as e:
            # spróbuj posprzątać tmp
            try:
                if "tmp_name" in locals() and os.path.exists(tmp_name):
                    os.unlink(tmp_name)
            except Exception:
                pass
            return (f"{path}: błąd zapisu: {e}", 1)

        # Po zapisie – pokaż krótki diff i ścieżkę backupu (jeśli był)
        diff = _unified_diff(old, new, path=str(path))
        out_lines = [f"{path}: zapisano pomyślnie."]
        if backup_path:
            out_lines.append(f"backup: {backup_path}")
        if diff.strip():
            out_lines.append("diff:\n" + diff)
        return ("\n".join(out_lines), 0)

    # --- rollback ------------------------------------------------------------

    def rollback(self, snap: Dict[str, Any], args: Dict[str, Any]) -> Tuple[str, int]:
        """
        MVP: rollback polega na przywróceniu treści z backupu, jeśli istnieje najnowszy *.bak.*.
        Alternatywnie, jeśli w snapshot mamy sha256 poprzedniej wersji, ale nie mamy backupu,
        rollback jest „best-effort” (nie wykonujemy).
        """
        a = self.prepare(args)
        path: Path = a["path"]

        # znajdź najnowszy backup
        candidates = sorted(path.parent.glob(path.name + ".bak.*"), reverse=True)
        for cand in candidates:
            try:
                data = cand.read_bytes()
                # zapis atomowy
                with tempfile.NamedTemporaryFile("wb", delete=False, dir=str(path.parent)) as tf:
                    tmp = tf.name
                    tf.write(data)
                os.replace(tmp, str(path))
                return (f"{path}: przywrócono z {cand}", 0)
            except Exception:
                continue
        return (f"{path}: brak backupów do przywrócenia", 1)

    # --- run: uzupełnij commands i changes ----------------------------------

    def run(self, args: Dict[str, Any], *, dry_run: bool = True, take_snapshot: bool = False) -> ToolResult:
        a = self.prepare(args)
        result = super().run(a, dry_run=dry_run, take_snapshot=True)  # zawsze snapshotuj, żeby policzyć changes
        # commands – pseudo-komenda do audytu
        result.commands = [f"fs.edit write {a['path']}"]
        return result


__all__ = ["FsEditTool"]
