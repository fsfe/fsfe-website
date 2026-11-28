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
    build_template,
    find_last_sync_commit,
    find_render_error,
    read_pair_at_commit,
    sync_pair,
)
from fsfe_website_build.lib.translation_units import parse_page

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


def _run_git(*args: str) -> str:
    return run_command(["git", *args])


def _find_masters() -> list[Path]:
    # Only tracked files: the globs also match build output and generated files.
    globs = [
        glob
        for priority, searches in PRIORITIES_AND_SEARCHES.items()
        if priority not in UNSYNCED_PRIORITIES
        for glob in searches
    ]
    tracked = map(Path, _run_git("ls-files", "-z").split("\0"))
    return [
        path
        for path in tracked
        if path == TEXTS or any(path.full_match(g) for g in globs)
    ]


def _supported_languages() -> set[str]:
    # Must match how the build finds its languages.
    return {path.name for path in Path("global/languages").glob("??")}


def _load_po(path: Path) -> polib.POFile:
    # polib silently drops entries it can't parse, which msgfmt rejects.
    run_command(["msgfmt", "--output-file=/dev/null", str(path)])
    return polib.pofile(str(path), wrapwidth=WRAP_WIDTH)


def master_path_for_po(po_path: Path) -> Path:
    """Return the master a PO file in translations/ translates."""
    stem = get_basepath(po_path.relative_to(TRANSLATIONS))
    return stem.with_suffix(f".en{stem.suffix}")


def find_publish_error(po_path: Path) -> str | None:
    """Return why the sync would refuse to publish the PO file's translations."""
    try:
        return find_render_error(
            parse_page(master_path_for_po(po_path)), _load_po(po_path)
        )
    except _PAIR_ERRORS as error:
        return str(error)


def _save_po(path: Path, po: polib.POFile) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    update_if_changed(path, str(po))


class BrokenFilesError(Exception):
    """Files the sync couldn't read, so nothing it wrote may be committed."""


@dataclass
class _Run:
    """The state of one sync over every master."""

    supported: set[str]
    last: str | None
    pages: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    kept: set[Path] = field(default_factory=set)

    def sync_master(self, master: Path) -> None:
        """Save the master's template and sync each of its translations."""
        base = get_basepath(master)
        stem = TRANSLATIONS / f"{base}{master.suffix}"
        try:
            pot = build_template(parse_page(master))
        except _PAIR_ERRORS as error:
            self.errors.append(f"{master}: {error}")
            return
        pot_path = stem.with_name(f"{stem.name}.pot")
        _save_po(pot_path, pot)
        self.kept.add(pot_path)
        pages = master.parent.glob(f"{base.name}.*{master.suffix}")
        po_paths = stem.parent.glob(f"{stem.name}.*.po")
        languages: set[str] = set()
        for path in [*pages, *po_paths]:
            language = path.with_suffix("").suffix.removeprefix(".")
            if language in self.supported:
                languages.add(language)
            else:
                self.warnings.append(f"Skipped {path}: {language} isn't supported")
                self.kept.add(path)
        for language in sorted(languages - {"en"}):
            self.sync_translation(
                master,
                master.parent / f"{base.name}.{language}{master.suffix}",
                stem.with_name(f"{stem.name}.{language}.po"),
            )

    def sync_translation(self, master: Path, path: Path, po_path: Path) -> None:
        try:
            po = _load_po(po_path) if po_path.exists() else None
            last = read_pair_at_commit(self.last, master, path)
            outcome = sync_pair(master, path, po, last)
        except _PAIR_ERRORS as error:
            self.errors.append(f"{path}: {error}")
            return
        if outcome.warning:
            self.warnings.append(outcome.warning)
        if outcome.page is not None:
            path.write_bytes(outcome.page)
            self.pages.append(path)
        if outcome.po is not None:
            _save_po(po_path, outcome.po)
            self.kept.add(po_path)

    def delete_orphans(self) -> None:
        """Delete the PO files and templates this run didn't keep."""
        for stale in [*TRANSLATIONS.rglob("*.po"), *TRANSLATIONS.rglob("*.pot")]:
            if stale not in self.kept:
                stale.unlink()


def sync_all_translations() -> tuple[list[Path], list[str]]:
    """Sync every translation in scope, returning the pages written and warnings.

    Raises BrokenFilesError, after syncing the rest, if any file is broken.
    """
    run = _Run(_supported_languages(), find_last_sync_commit())
    for master in _find_masters():
        run.sync_master(master)
    # A commit is the next sync's baseline, so it would hide edits to a broken pair.
    if run.errors:
        raise BrokenFilesError("\n".join(run.errors))
    run.delete_orphans()
    return run.pages, run.warnings


def commit_sync(pages: list[Path]) -> None:
    """Commit what the sync wrote, if anything, marked as a sync commit."""
    paths = [str(TRANSLATIONS), *map(str, pages)]
    _run_git("add", "--all", "--", *paths)
    if _run_git("diff", "--cached", "--name-only", "--", *paths):
        message = "chore: sync translations with Weblate"
        _run_git(
            "commit", "--quiet", "-m", message, "--trailer", SYNCED_BY, "--", *paths
        )
