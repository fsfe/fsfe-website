# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Sync every translation in scope with its gettext files in translations/.

translations/ holds a <page>.<ext>.pot template for each master and a
<page>.<ext>.<lang>.po file for each language, <page> being the master's path
without its language and extension. Paths are relative to the repository root,
which must be the working directory.
"""

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import polib
from lxml import etree

from fsfe_website_build.lib.misc import get_basepath, run_command, update_if_changed
from fsfe_website_build.lib.translation_priorities import PRIORITIES_AND_SEARCHES
from fsfe_website_build.lib.translation_sync import (
    SYNCED_BY,
    WRAP_WIDTH,
    last_sync,
    render_error,
    sync_pair,
    synced,
    template,
)
from fsfe_website_build.lib.translation_units import parse

TRANSLATIONS = Path("translations")
# Synced too, but not a page, so not in the priorities the status page lists.
TEXTS = Path("global/data/texts/texts.en.xml")
# Must match the shop's item pages in PRIORITIES_AND_SEARCHES, which the status
# page still lists but are too many short pages for a component each.
UNSYNCED_PRIORITIES = {"5"}
# What a malformed page or PO file, or a failing git or msgmerge, raises.
_PAIR_ERRORS = (
    OSError,
    ValueError,
    etree.XMLSyntaxError,
    subprocess.CalledProcessError,
)


def _git(*args: str) -> str:
    return run_command(["git", *args])


def _masters() -> list[Path]:
    # Only tracked files: the globs also match build output and generated files.
    globs = [
        glob
        for priority, searches in PRIORITIES_AND_SEARCHES.items()
        if priority not in UNSYNCED_PRIORITIES
        for glob in searches
    ]
    tracked = map(Path, _git("ls-files", "-z").split("\0"))
    return [
        path
        for path in tracked
        if path == TEXTS or any(path.full_match(g) for g in globs)
    ]


def _supported() -> set[str]:
    # Must match how the build finds its languages.
    return {path.name for path in Path("global/languages").glob("??")}


def _load(path: Path) -> polib.POFile:
    # polib silently drops entries it can't parse, which msgfmt rejects.
    run_command(["msgfmt", "--output-file=/dev/null", str(path)])
    return polib.pofile(str(path), wrapwidth=WRAP_WIDTH)


def master_of(po_path: Path) -> Path:
    """Return the master a PO file in translations/ translates."""
    stem = get_basepath(po_path.relative_to(TRANSLATIONS))
    return stem.with_suffix(f".en{stem.suffix}")


def unpublishable(po_path: Path) -> str | None:
    """Return why the sync would refuse to publish the PO file's translations."""
    try:
        return render_error(parse(master_of(po_path)), _load(po_path))
    except _PAIR_ERRORS as error:
        return str(error)


def _save(path: Path, po: polib.POFile) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    update_if_changed(path, str(po))


def _language(path: Path, prefix: str, suffix: str) -> str:
    """Return the language of a file named <prefix>.<language><suffix>."""
    return path.name.removeprefix(f"{prefix}.").removesuffix(suffix)


def _write(path: Path, page: bytes) -> bool:
    """Write the page unless the file holds it already, returning whether it did."""
    if path.exists() and path.read_bytes() == page:
        return False
    path.write_bytes(page)
    return True


@dataclass
class _Run:
    """The state of one sync over every master."""

    supported: set[str]
    last: str | None
    pages: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    kept: set[Path] = field(default_factory=set)

    def master(self, master: Path) -> None:
        """Save the master's template and sync each of its translations."""
        base = get_basepath(master)
        stem = TRANSLATIONS / f"{base}{master.suffix}"
        try:
            pot = template(parse(master))
        except _PAIR_ERRORS as error:
            self.warnings.append(f"Skipped {master}: {error}")
            self.kept.update(stem.parent.glob(f"{stem.name}.*"))
            return
        pot_path = stem.with_name(f"{stem.name}.pot")
        _save(pot_path, pot)
        self.kept.add(pot_path)
        pages = master.parent.glob(f"{base.name}.*{master.suffix}")
        po_paths = stem.parent.glob(f"{stem.name}.*.po")
        found = [
            *((path, _language(path, base.name, master.suffix)) for path in pages),
            *((path, _language(path, stem.name, ".po")) for path in po_paths),
        ]
        languages: set[str] = set()
        for path, language in found:
            if language in self.supported:
                languages.add(language)
            else:
                self.warnings.append(f"Skipped {path}: {language} isn't supported")
                self.kept.add(path)
        for language in sorted(languages - {"en"}):
            self.pair(
                master,
                master.parent / f"{base.name}.{language}{master.suffix}",
                stem.with_name(f"{stem.name}.{language}.po"),
            )

    def pair(self, master: Path, path: Path, po_path: Path) -> None:
        try:
            po = _load(po_path) if po_path.exists() else None
            last = synced(self.last, master, path)
            outcome = sync_pair(master, path, po, last)
        except _PAIR_ERRORS as error:
            self.warnings.append(f"Skipped {path}: {error}")
            self.kept.add(po_path)
            return
        if outcome.warning:
            self.warnings.append(outcome.warning)
        if outcome.page is not None and _write(path, outcome.page):
            self.pages.append(path)
        if outcome.po is not None:
            _save(po_path, outcome.po)
            self.kept.add(po_path)

    def delete_orphans(self) -> None:
        """Delete the PO files and templates this run didn't keep."""
        for stale in [*TRANSLATIONS.rglob("*.po"), *TRANSLATIONS.rglob("*.pot")]:
            if stale not in self.kept:
                stale.unlink()


def sync() -> tuple[list[Path], list[str]]:
    """Sync every translation in scope, returning the pages written and warnings."""
    run = _Run(_supported(), last_sync())
    for master in _masters():
        run.master(master)
    run.delete_orphans()
    return run.pages, run.warnings


def commit(pages: list[Path]) -> None:
    """Commit what the sync wrote, if anything, marked as a sync commit."""
    paths = [str(TRANSLATIONS), *map(str, pages)]
    _git("add", "--all", "--", *paths)
    if _git("diff", "--cached", "--name-only", "--", *paths):
        message = "chore: sync translations with Weblate"
        _git("commit", "--quiet", "-m", message, "--trailer", SYNCED_BY, "--", *paths)
