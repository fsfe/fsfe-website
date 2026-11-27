# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Keep a page's translations and their gettext files in step, one file at a time.

The localized file is the source of truth. Its PO file takes the strings it changed
since the last sync, and it is only ever overwritten from a PO file ready to
publish that says something it doesn't.
"""

import copy
import itertools
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import polib
from lxml import etree

from fsfe_website_build.lib.misc import lang_from_filename, run_command
from fsfe_website_build.lib.translation_units import (
    TRANSLATOR_UNIT,
    Unit,
    extract_units,
    is_keyed,
    page_version,
    pair_translations,
    parse_page,
    render_page,
    translation_fits,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

# Marks the sync's commits, so the next sync can compare with the last one.
SYNCED_BY = "Synced-by: tools/sync_translations.py"
READ_ONLY = "read-only"
FUZZY = "fuzzy"
# Weblate's flag that skips its "Unchanged translation" check.
IGNORE_SAME = "ignore-same"
HEADER = {
    "Report-Msgid-Bugs-To": "translators@lists.fsfe.org",
    "MIME-Version": "1.0",
    "Content-Type": "text/plain; charset=UTF-8",
    "Content-Transfer-Encoding": "8bit",
}
# Must match Weblate's po_line_wrap of 65535, which wraps only at newlines, or
# every PO file is rewrapped on each sync.
WRAP_WIDTH = 0
# Weblate shows it with each string of a placeholder.
PLACEHOLDER_NOTE = (
    "Read-only: {path} doesn't line up with the English page. Fix it in git, and "
    "this opens again: https://git.fsfe.org/FSFE/fsfe-website/src/branch/master/"
    "docs/translating.md#read-only-placeholder-files"
)
# The same as xsltproc's, so the pre-commit XSL pass leaves published pages alone.
XML_DECLARATION = b'<?xml version="1.0" encoding="utf-8"?>\n'


class MisalignedError(ValueError):
    """A translation that doesn't line up with any state of its master."""


@dataclass(frozen=True)
class Synced:
    """A pair's page and master as the last sync left them, None if absent."""

    page: bytes | None = None
    master: bytes | None = None


def find_last_sync_commit() -> str | None:
    """Return the last sync commit, None if there is none."""
    # A whole line, as the trailer is, not the text quoted inside a message.
    trailer = SYNCED_BY.replace(".", "[.]")
    log = ["git", "log", "--max-count=1", "--format=%H", f"--grep=^{trailer}$"]
    return run_command(log) or None


def _read_file_at_commit(commit: str | None, path: Path) -> bytes | None:
    """Return the file at the commit, None if it isn't there."""
    if commit is None:
        return None
    show = subprocess.run(  # noqa: S603
        ["git", "show", f"{commit}:{path}"],  # noqa: S607
        capture_output=True,
        check=False,
    )
    return show.stdout if show.returncode == 0 else None


def read_pair_at_commit(commit: str | None, master: Path, path: Path) -> Synced:
    """Return the pair as the sync commit left it."""
    return Synced(
        page=_read_file_at_commit(commit, path),
        master=_read_file_at_commit(commit, master),
    )


@dataclass
class Outcome:
    """What syncing a pair produced: its PO file, a page to write, and a warning."""

    po: polib.POFile | None
    page: bytes | None = None
    warning: str | None = None


def _flag_values_ignore_same(po: polib.POFile) -> polib.POFile:
    """Flag every value attribute as fine unchanged.

    A new one starts as the master's value, and msgmerge drops the flag from the
    others on every merge.
    """
    for entry in po:
        if Unit(entry.msgid, entry.msgctxt).is_value and IGNORE_SAME not in entry.flags:
            entry.flags.append(IGNORE_SAME)
    return po


def _build_po(entries: Iterable[polib.POEntry]) -> polib.POFile:
    po = polib.POFile(wrapwidth=WRAP_WIDTH)
    po.metadata = dict(HEADER)
    po.extend(entries)
    return _flag_values_ignore_same(po)


def _build_po_entries(
    units: Iterable[Unit], msgstrs: dict[Unit, str]
) -> list[polib.POEntry]:
    return [
        polib.POEntry(
            msgid=u.msgid,
            msgctxt=u.msgctxt,
            msgstr=msgstrs.get(u, u.msgid if u.is_value else ""),
        )
        for u in units
    ]


def build_template(master: etree._Element) -> polib.POFile:
    """Return the PO template of a master."""
    return _build_po(_build_po_entries(extract_units(master), {}))


def _set_fuzzy(entry: polib.POEntry, *, fuzzy: bool) -> None:
    # First, where msgmerge puts it, so the file doesn't change on the next merge.
    if fuzzy and not entry.fuzzy:
        entry.flags.insert(0, FUZZY)
    elif not fuzzy and entry.fuzzy:
        entry.flags.remove(FUZZY)
        entry.previous_msgid = entry.previous_msgctxt = None


def _make_placeholder(po: polib.POFile, path: Path) -> polib.POFile:
    """Return an untranslatable copy of the PO file.

    It stands in for a translation that can't be converted. Its existence stops
    Weblate from starting the language over from scratch, and its translations
    are kept for when the translation lines up again.
    """
    po = copy.deepcopy(po)
    for entry in po:
        entry.comment = PLACEHOLDER_NOTE.format(path=path)
        if READ_ONLY not in entry.flags:
            entry.flags.append(READ_ONLY)
    return po


def is_placeholder(po: polib.POFile) -> bool:
    """Return whether the PO file is a placeholder."""
    return any(READ_ONLY in entry.flags for entry in po)


def _merge_into_template(
    po: polib.POFile, pot: polib.POFile, *, keyed: bool, bumped: bool
) -> polib.POFile:
    """Merge the PO file into the template, recording the old English of changes.

    A changed string is fuzzy only if the master's version was bumped or its
    translation no longer fits. A keyed file's context names its string, so a
    changed string keeps its own old translation, never a similar string's.
    """
    options = ["--no-fuzzy-matching"] if keyed else []
    with tempfile.TemporaryDirectory() as tmp:
        old, new, out = (Path(tmp, name) for name in ("old.po", "new.pot", "out.po"))
        po.save(str(old))
        pot.save(str(new))
        run_command(
            [
                "msgmerge",
                "--quiet",
                "--previous",
                "--no-wrap",
                *options,
                f"--output-file={out}",
                str(old),
                str(new),
            ]
        )
        merged = polib.pofile(str(out), wrapwidth=WRAP_WIDTH)
    obsolete = merged.obsolete_entries()
    if keyed:
        _restore_translations_by_key(
            merged, {entry.msgctxt: entry for entry in obsolete}
        )
    # polib lists obsolete entries with the live ones, so they'd block publishing.
    for entry in obsolete:
        merged.remove(entry)
    _update_unlocalised_values(merged)
    if not bumped:
        _clear_fuzzy_if_still_fits(merged, po)
    if not keyed:
        _mark_changed_repeats_fuzzy(merged, po)
    # msgmerge drops custom flags, such as ignore-same.
    return _flag_values_ignore_same(merged)


def _restore_translations_by_key(
    po: polib.POFile, old: dict[str | None, polib.POEntry]
) -> None:
    """Give each untranslated string the obsolete translation of the same key."""
    for entry in po:
        theirs = old.get(entry.msgctxt)
        if entry.obsolete or entry.msgstr or theirs is None or not theirs.msgstr:
            continue
        entry.msgstr = theirs.msgstr
        entry.previous_msgid = theirs.previous_msgid or theirs.msgid
        _set_fuzzy(entry, fuzzy=True)


def _update_unlocalised_values(po: polib.POFile) -> None:
    """Give each value attribute that was the master's the master's new value."""
    for entry in po:
        unit = Unit(entry.msgid, entry.msgctxt)
        if unit.is_value and entry.fuzzy and entry.msgstr == entry.previous_msgid:
            entry.msgstr = entry.msgid
            _set_fuzzy(entry, fuzzy=False)


def _clear_fuzzy_if_still_fits(merged: polib.POFile, po: polib.POFile) -> None:
    """Keep the translation of each string the master changed in place as translated.

    A string msgmerge only guessed from another one that is still there, or whose
    translation no longer fits, stays fuzzy. So does a localised value attribute.
    """
    old: dict[tuple[str | None, str | None], polib.POEntry] = {
        (e.msgctxt, e.msgid): e for e in po if not e.obsolete
    }
    live = {(e.msgctxt, e.msgid) for e in merged}
    for entry in merged:
        source = (entry.previous_msgctxt or entry.msgctxt, entry.previous_msgid)
        if (
            entry.fuzzy
            and not Unit(entry.msgid, entry.msgctxt).is_value
            and (entry.msgctxt, entry.msgid) not in old
            and source not in live
            and (theirs := old.get(source)) is not None
            and theirs.translated()
            and translation_fits(entry.msgid, theirs.msgstr)
        ):
            _set_fuzzy(entry, fuzzy=False)


def _mark_changed_repeats_fuzzy(merged: polib.POFile, po: polib.POFile) -> None:
    """Mark a repeated string fuzzy where it repeats a different number of times.

    Its repeats are told apart by a count, which then no longer names the same one.
    """
    before = Counter(entry.msgid for entry in po if not entry.obsolete)
    after = Counter(entry.msgid for entry in merged)
    for entry in merged:
        count = before[entry.msgid], after[entry.msgid]
        if count[0] != count[1] and max(count) > 1 and entry.translated():
            _set_fuzzy(entry, fuzzy=True)


def _master_history(path: Path) -> Iterator[etree._Element]:
    """Yield each committed state of the master, newest first.

    The path is relative to the repository root, which must be the working directory.
    """
    log = run_command(
        ["git", "log", "--follow", "-z", "--format=%H", "--name-only", "--", str(path)]
    )
    history: list[tuple[str, str]] = []
    # Each commit is "<hash>\0", then "\n<name>\0" unless git lists no files for it.
    for token in filter(None, log.split("\0")):
        if token.startswith("\n"):
            history[-1] = (history[-1][0], token[1:])
        else:
            history.append((token, history[-1][1] if history else str(path)))
    for commit, name in history:
        try:
            yield parse_page(_read_file_at_commit(commit, Path(name)) or b"")
        except etree.XMLSyntaxError:
            continue


def _mark_translations_fuzzy(po: polib.POFile) -> polib.POFile:
    """Mark every translation fuzzy, for a translator to check against the master."""
    for entry in po:
        unit = Unit(entry.msgid, entry.msgctxt)
        if entry.msgstr and unit != TRANSLATOR_UNIT and entry.msgstr != entry.msgid:
            _set_fuzzy(entry, fuzzy=True)
    return po


@dataclass(frozen=True)
class _Master:
    """A pair's master, parsed, with its template."""

    path: Path
    root: etree._Element
    pot: polib.POFile


def _build_po_from_page(master: _Master, localized: etree._Element) -> polib.POFile:
    """Return the PO file a translation amounts to.

    The translation is aligned against the master at its own version, then merged
    into the current template. Failing that, it is aligned against the master at
    any version, and each of its strings needs checking.

    Raises MisalignedError if it lines up with no state of the master.
    """
    wanted, current = page_version(localized), page_version(master.root)
    keyed = is_keyed(master.root)
    reason = None
    other_versions: list[etree._Element] = []
    for state in itertools.chain([master.root], _master_history(master.path)):
        if page_version(state) != wanted:
            other_versions.append(state)
        elif isinstance(pairs := pair_translations(state, localized), str):
            reason = reason or pairs
        else:
            po = _build_po(_build_po_entries(extract_units(state), pairs))
            return _merge_into_template(
                po, master.pot, keyed=keyed, bumped=wanted != current
            )
    for state in other_versions:
        if not isinstance(pairs := pair_translations(state, localized), str):
            po = _build_po(_build_po_entries(extract_units(state), pairs))
            return _mark_translations_fuzzy(
                _merge_into_template(po, master.pot, keyed=keyed, bumped=True)
            )
    msg = reason or f"no English page at version {wanted}"
    raise MisalignedError(msg)


def _take_weblate_translations(
    page: polib.POFile, weblate: polib.POFile, base: polib.POFile | None
) -> int:
    """Take Weblate's translations of the strings the page didn't change.

    The base is the page's PO file at the last sync, None if it had none. Returns
    the number of strings both changed, which keep the page's translation.
    """
    conflicts = 0
    # Both were merged into the same template, so they hold the same strings.
    weblates = {(entry.msgctxt, entry.msgid): entry for entry in weblate}
    for entry in page:
        theirs = weblates[entry.msgctxt, entry.msgid]
        ours = None if base is None else base.find(entry.msgid, msgctxt=entry.msgctxt)
        page_changed = ours is None or (ours.msgstr, ours.fuzzy) != (
            entry.msgstr,
            entry.fuzzy,
        )
        if (theirs.msgstr and not page_changed) or (
            theirs.translated() and not entry.translated()
        ):
            entry.msgstr, entry.previous_msgid = theirs.msgstr, theirs.previous_msgid
            _set_fuzzy(entry, fuzzy=theirs.fuzzy)
        elif (
            theirs.translated()
            and theirs.msgstr != entry.msgstr
            and (ours is None or theirs.msgstr != ours.msgstr)
        ):
            conflicts += 1
    return conflicts


def _publishable_translations(
    po: polib.POFile, *, keyed: bool
) -> dict[Unit, str] | None:
    """Return the translations of a PO file ready to publish, or None if it isn't.

    A page's must be complete. A keyed file's need only have no fuzzy strings, so
    an outdated string stays published until it is checked; the build falls back
    to the master for an untranslated one.
    """
    translations: dict[Unit, str] = {}
    for entry in po:
        unit = Unit(entry.msgid, entry.msgctxt)
        if entry.translated():
            translations[unit] = entry.msgstr
        elif unit == TRANSLATOR_UNIT:
            translations[unit] = ""
        elif entry.fuzzy or not keyed:
            return None
    return translations or None


def find_render_error(master: etree._Element, po: polib.POFile) -> str | None:
    """Return why the master can't render with the PO file's translations, if so.

    Fuzzy and untranslated strings stand in as the English, as the sync never
    publishes them. Raises what render_page raises: ValueError if a translation is
    not well-formed, changes the structure or adds an unsafe link.
    """
    translations = {unit: unit.msgid for unit in extract_units(master)}
    for entry in po.translated_entries():
        translations[Unit(entry.msgid, entry.msgctxt)] = entry.msgstr
    try:
        render_page(master, translations)
    except ValueError as error:
        return str(error)
    return None


def _render_page_if_changed(
    master: etree._Element, po: polib.POFile, path: Path
) -> bytes | None:
    """Return the page a PO file ready to publish amounts to, if it says something new.

    Raises ValueError if a translation is not well-formed or changes the structure.
    """
    if (translations := _publishable_translations(po, keyed=is_keyed(master))) is None:
        return None
    page = render_page(master, translations)
    # Compared as aligned, as both sides then have the same whitespace and markup.
    if path.exists():
        localized = parse_page(path)
        if page_version(localized) == page_version(master) and (
            pair_translations(master, localized) == pair_translations(master, page)
        ):
            return None
    return (
        XML_DECLARATION + etree.tostring(page.getroottree(), encoding="utf-8") + b"\n"
    )


def _publish_if_ready(
    master: etree._Element, po: polib.POFile, path: Path, warning: str | None = None
) -> Outcome:
    try:
        return Outcome(po, _render_page_if_changed(master, po, path), warning)
    except ValueError as error:
        return Outcome(po, warning=f"Can't publish {path}: {error}")


def sync_pair(
    master_path: Path, path: Path, po: polib.POFile | None, last: Synced
) -> Outcome:
    """Sync a translation and its PO file, either of which may not exist yet.

    A changed xhtml rebuilds the PO file, which keeps Weblate's translations of
    the strings the xhtml didn't change since the last sync. The PO file keeps its
    header.
    """
    outcome = _sync_pair_without_header(master_path, path, po, last)
    if outcome.po is not None:
        outcome.po.metadata = {
            **HEADER,
            "Language": lang_from_filename(path),
            **(po.metadata if po is not None else {}),
        }
    return outcome


def _sync_pair_without_header(
    master_path: Path, path: Path, po: polib.POFile | None, last: Synced
) -> Outcome:
    """Return the sync of one pair, from its state now and at the last sync.

    An unchanged page republishes Weblate's PO file. A placeholder stays one
    until its page or master changes. Anything else rebuilds the PO file from
    the page, keeping Weblate's work where the page didn't change the string.
    """
    root = parse_page(master_path)
    master = _Master(master_path, root, build_template(root))
    keyed = is_keyed(root)
    bumped = last.master is None or page_version(
        parse_page(last.master)
    ) != page_version(root)
    existing = (
        None
        if po is None
        else _merge_into_template(po, master.pot, keyed=keyed, bumped=bumped)
    )
    weblate = None if po is None or is_placeholder(po) else existing
    page = path.read_bytes() if path.exists() else None
    if page is None:
        if last.page is not None or weblate is None:
            return Outcome(None)
        return _publish_if_ready(root, weblate, path)
    if page == last.page and weblate is not None:
        return _publish_if_ready(root, weblate, path)
    # A placeholder only lines up again once its xhtml or master has changed.
    if (
        page == last.page
        and existing is not None
        and (master_path.read_bytes() == last.master)
    ):
        return Outcome(
            _make_placeholder(existing, path), warning=_misaligned_warning(path)
        )
    # A placeholder never took the page's last state, so the page wins it all.
    base = None if weblate is None else last.page
    return _rebuild_po_from_page(master, path, existing, base)


def _misaligned_warning(path: Path, reason: MisalignedError | None = None) -> str:
    warning = f"{path} doesn't line up with its master, so its PO file is read-only"
    return warning if reason is None else f"{warning}: {reason}"


def _rebuild_po_from_page(
    master: _Master, path: Path, existing: polib.POFile | None, base: bytes | None
) -> Outcome:
    """Rebuild the PO file from the page, which changed or didn't line up."""
    kept = master.pot if existing is None else existing
    try:
        rebuilt = _build_po_from_page(master, parse_page(path))
    except MisalignedError as error:
        return Outcome(
            _make_placeholder(kept, path), warning=_misaligned_warning(path, error)
        )
    if (reason := find_render_error(master.root, rebuilt)) is not None:
        placeholder = _make_placeholder(kept, path)
        warning = (
            f"{path} has strings the sync can't publish, so its PO file is "
            f"read-only: {reason}"
        )
        return Outcome(placeholder, warning=warning)
    warning = None
    if existing is not None and (
        conflicts := _take_weblate_translations(
            rebuilt, existing, _build_po_at_last_sync(master, base)
        )
    ):
        warning = f"{path} and its PO file both changed {conflicts} strings"
    return _publish_if_ready(master.root, rebuilt, path, warning)


def _build_po_at_last_sync(master: _Master, page: bytes | None) -> polib.POFile | None:
    """Return the PO file the page at the last sync amounted to, None if none.

    It lined up then, as its PO file wasn't a placeholder, so it lines up now.
    """
    return None if page is None else _build_po_from_page(master, parse_page(page))
