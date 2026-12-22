"""Datei-Ebene: strenge Dekodierung, atomares Schreiben, versionierte Namen,
Kollisionspruefung. Keine stillschweigende Zeichenersetzung, kein Ueberschreiben."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .errors import BusyError, InputError


# --------------------------------------------------------------------------- #
# Lesen
# --------------------------------------------------------------------------- #
def read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        raise InputError(f"Datei nicht gefunden: {path}") from None
    except IsADirectoryError:
        raise InputError(f"Pfad ist ein Verzeichnis, keine Datei: {path}") from None
    except OSError as exc:
        raise InputError(f"Datei nicht lesbar: {path} ({exc.strerror})") from None


def decode_strict(raw: bytes, path: Path) -> str:
    """UTF-8 (mit/ohne BOM) oder UTF-16/32 mit BOM - sonst Fehler.

    Bewusst kein 'errors=replace' und kein Latin-1-Fallback: eine falsch
    kodierte Datei soll auffallen, nicht stillschweigend verstuemmelt werden.
    """
    if raw.startswith(b"\xef\xbb\xbf"):
        body, enc = raw[3:], "utf-8"
    elif raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        body, enc = raw, "utf-32"
    elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        body, enc = raw, "utf-16"
    else:
        body, enc = raw, "utf-8"
    try:
        return body.decode(enc)
    except UnicodeDecodeError as exc:
        raise InputError(
            f"{path.name}: kein gueltiges {enc.upper()} ({exc.reason} bei Byte {exc.start}). "
            "Die Datei wird nicht ersetzt oder umkodiert."
        ) from None


def parse_json_bytes(raw: bytes, path: Path):
    text = decode_strict(raw, path)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise InputError(
            f"{path.name}: kein gueltiges JSON (Zeile {exc.lineno}, Spalte {exc.colno}: {exc.msg})"
        ) from None


def load_json(path: Path):
    return parse_json_bytes(read_bytes(path), path)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(read_bytes(path))


# --------------------------------------------------------------------------- #
# Schreiben
# --------------------------------------------------------------------------- #
def encode_json(obj) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def write_atomic(path: Path, data: bytes) -> None:
    """Schreibt ueber eine eindeutige Temp-Datei im Zielverzeichnis und ersetzt
    anschliessend atomar. Existiert das Ziel, wird es nur nach erfolgreichem
    Schreiben und fsync ersetzt."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def copy_atomic(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=str(dst.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(read_bytes(src))
            handle.flush()
            os.fsync(handle.fileno())
        shutil.copystat(src, tmp)
        os.replace(tmp, dst)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


# --------------------------------------------------------------------------- #
# Pfade
# --------------------------------------------------------------------------- #
def norm(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def same_target(a: Path, b: Path) -> bool:
    if norm(a) == norm(b):
        return True
    try:
        return a.exists() and b.exists() and os.path.samefile(a, b)
    except OSError:
        return False


def assert_no_collision(roles: dict[str, Path]) -> None:
    """Alle beteiligten Pfade muessen paarweise verschieden sein."""
    items = [(role, p) for role, p in roles.items() if p is not None]
    for i, (role_a, path_a) in enumerate(items):
        for role_b, path_b in items[i + 1:]:
            if same_target(path_a, path_b):
                raise InputError(
                    f"Pfadkollision: '{role_a}' und '{role_b}' zeigen auf dieselbe Datei ({path_a})."
                )


_VER_RE = re.compile(r"^(?P<stem>.+)\.(?P<tag>[a-z_-]+)-v(?P<num>\d{3,})\.(?P<ext>[A-Za-z0-9]+)$")


def existing_versions(directory: Path, stem: str, tag: str, ext: str) -> list[tuple[int, Path]]:
    found: list[tuple[int, Path]] = []
    if not directory.is_dir():
        return found
    for entry in directory.iterdir():
        match = _VER_RE.match(entry.name)
        if not match:
            continue
        if match["stem"] == stem and match["tag"] == tag and match["ext"].lower() == ext.lower().lstrip("."):
            found.append((int(match["num"]), entry))
    return sorted(found)


def next_versioned_path(directory: Path, stem: str, tag: str, ext: str = ".json") -> tuple[Path, int]:
    used = [num for num, _ in existing_versions(directory, stem, tag, ext.lstrip("."))]
    number = (max(used) if used else 0) + 1
    return directory / f"{stem}.{tag}-v{number:03d}{ext}", number


def base_stem(path: Path, tags: tuple[str, ...] = ()) -> str:
    """Stamm fuer versionierte Ausgaben. Ein eigener Versions-Tag (audit, compact)
    wird nicht mitgeschleppt: session.audit-v001.json kuerzen -> session.compact-v001.json."""
    match = _VER_RE.match(path.name)
    if match and match["tag"] in tags:
        return match["stem"]
    return path.stem


@contextmanager
def file_lock(path: Path):
    """Exklusive Sperre auf einer Datei - vom Betriebssystem verwaltet, also
    auch nach einem Absturz automatisch frei. Zweite Instanz erhaelt BusyError."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+b")
    try:
        _acquire(handle, path)
        yield handle
    finally:
        try:
            _release(handle)
        except OSError:
            pass
        handle.close()


def _acquire(handle, path: Path) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise BusyError(
                f"Eine andere Instanz arbeitet gerade an dieser Basis "
                f"(Sperre: {path.name}). Bitte warten und erneut starten."
            ) from exc
    else:  # pragma: no cover - Zielplattform ist Windows
        import fcntl

        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise BusyError(f"Eine andere Instanz arbeitet gerade an dieser Basis ({path.name}).") from exc


def _release(handle) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:  # pragma: no cover
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def write_new_exclusive(path: Path, data: bytes) -> None:
    """Legt eine neue Datei an und ueberschreibt nie. Existiert sie bereits,
    kommt FileExistsError - der Aufrufer waehlt dann die naechste Version."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    handle = os.open(str(path), flags)
    try:
        os.write(handle, data)
        os.fsync(handle)
    finally:
        os.close(handle)


def find_by_fingerprint(directory: Path, tag: str, fingerprint: str) -> Path | None:
    """Sucht ein bereits geschriebenes Delta mit identischem Fingerprint.

    Die Zuordnung leistet allein der Inhalt (Fingerprint ueber beide Datei-Hashes,
    Zaehler und Schluessel), nicht Ablage oder Dateiname: auch ein vorhandenes
    Delta unter fremdem Namen im Ordner der Basis wird gefunden.
    """
    if not directory.is_dir():
        return None
    for entry in sorted(directory.iterdir()):
        match = _VER_RE.match(entry.name)
        if not match or match["tag"] != tag or match["ext"].lower() != "json":
            continue
        try:
            doc = load_json(entry)
        except (InputError, OSError):
            continue
        if isinstance(doc, dict) and (doc.get("delta") or {}).get("fingerprint") == fingerprint:
            return entry
    return None
