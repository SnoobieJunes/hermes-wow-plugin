"""Pack installation into an installed addon (created 2026-11-19, T-070).

Invariants owned by this file (SPEC-PLUGIN §3 write rules, amended by T-068):
- Writes ONLY Data/*.lua inside <addons_dir>/<addon>, and only for an addon that is
  already installed (its TOC exists). wow_install owns whole-addon installs.
- The addon name passes the same regex as install.py; traversal and absolute names
  are refused before any read or write.
- A pack file the installed TOC already lists is a replacement (/reload suffices);
  a new file needs a client restart, and the result says which.
- Replaced files are backed up into the plugin data directory, never the game folder.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from wow_addon_forge.env import FileSystem
from wow_addon_forge.gamedata.client import GameDataError
from wow_addon_forge.tocfile import parse_toc

# [2026-11-19 T-070] Same name rule as install.py (_NAME_RE); duplicated as a literal
# so this module does not import a private symbol. The install tests pin both.
_ADDON_RE = re.compile(r"^[A-Za-z0-9_!-]+$")


class PackWriter(Protocol):
    """The mutating seam for pack installs; tests inject a fake."""

    def write_file(self, path: str, text: str) -> None:
        """Write UTF-8 text, creating parent directories as needed."""
        ...


class RealPackWriter:
    """Production PackWriter over pathlib (the only OS-write adapter here)."""

    def write_file(self, path: str, text: str) -> None:
        """Create parents and write the file as UTF-8."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")


def install_pack(
    fs: FileSystem,
    writer: PackWriter,
    *,
    pack_dir: str,
    addons_dir: str,
    addon: str,
    data_dir: str,
    clock: Callable[[], float],
    dry_run: bool,
) -> dict[str, Any]:
    """Copy the pack's Data/*.lua into an installed addon, with backups.

    Returns ``addon``, ``dest``, per-file ``files`` (file, action, listed), the overall
    ``action`` (reload or restart), ``note``, ``backup`` and ``dry_run``.

    Failure modes: GameDataError for a bad name, a traversal destination, a missing
    pack, or an addon that is not installed. OSError from the writer propagates so
    the tool reports install-failed.
    """
    if not _ADDON_RE.match(addon):
        raise GameDataError(
            "bad-argument",
            f"Refused addon name {addon!r}: only letters, digits, _, ! and - are allowed.",
            "Pass the installed addon's folder name, e.g. Guildhall.",
        )
    dest = fs.join(addons_dir, addon)
    prefix = addons_dir.rstrip("/\\") + "/"
    if not dest.replace("\\", "/").startswith(prefix.replace("\\", "/")):
        raise GameDataError(
            "bad-argument",
            f"Refused destination {dest!r}: it is not inside AddOns.",
            "Pass the addon folder name, not a path.",
        )
    if not fs.is_dir(pack_dir):
        raise GameDataError(
            "bad-path",
            f"Pack directory does not exist: {pack_dir}",
            "Run wow_data sync (or build) first.",
        )
    toc_path = fs.join(dest, f"{addon}.toc")
    if not fs.is_file(toc_path):
        raise GameDataError(
            "not-installed",
            f"{addon} is not installed under {addons_dir}.",
            "Install the addon with wow_install first; wow_data only updates its Data files.",
        )
    toc = parse_toc(fs.read_text(toc_path))
    listed = {name.replace("\\", "/") for name in toc.files}
    pack_files = sorted(name for name in fs.list_dir(pack_dir) if name.endswith(".lua"))
    if not pack_files:
        raise GameDataError(
            "bad-path",
            f"No .lua pack files in {pack_dir}.",
            "Run wow_data sync (or build) first.",
        )
    backup_dir = fs.join(data_dir, "pack-backups", f"{addon}-{int(clock())}")
    files: list[dict[str, Any]] = []
    any_new = False
    backed_up = False
    for name in pack_files:
        rel = f"Data/{name}"
        is_listed = rel in listed
        if not is_listed:
            any_new = True
        target = fs.join(dest, "Data", name)
        if not dry_run and fs.is_file(target):
            writer.write_file(fs.join(backup_dir, name), fs.read_text(target))
            backed_up = True
        if not dry_run:
            writer.write_file(target, fs.read_text(fs.join(pack_dir, name)))
        files.append(
            {
                "file": rel,
                "action": "reload" if is_listed else "restart",
                "listed": is_listed,
            }
        )
    action = "restart" if any_new else "reload"
    note = (
        "New Data files are not in the installed TOC: restart the WoW client once."
        if any_new
        else "All pack files are TOC-listed replacements: /reload suffices."
    )
    return {
        "addon": addon,
        "dest": dest,
        "files": files,
        "action": action,
        "note": note,
        "backup": backup_dir if backed_up else None,
        "dry_run": dry_run,
    }
