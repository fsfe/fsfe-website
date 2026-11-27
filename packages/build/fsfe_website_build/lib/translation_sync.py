# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Keep a page's translations and their gettext files in step, one file at a time.

The localized file is the source of truth. Its PO file takes the strings it changed
since the last sync, and it is only ever overwritten from a PO file ready to
publish that says something it doesn't.
"""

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
    align,
    extract,
    is_keyed,
    misalignment,
    parse,
    render,
    same_markup,
    version,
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


def last_sync() -> str | None:
    """Return the last sync commit, None if there is none."""
    # A whole line, as the trailer is, not the text quoted inside a message.
    trailer = SYNCED_BY.replace(".", "[.]")
    log = ["git", "log", "-1", "--format=%H", f"--grep=^{trailer}$"]
    return run_command(log) or None


def _show(commit: str | None, path: Path) -> bytes | None:
    """Return the file at the commit, None if it isn't there."""
    if commit is None:
        return None
    show = subprocess.run(  # noqa: S603
        ["git", "show", f"{commit}:{path}"],  # noqa: S607
        capture_output=True,
        check=False,
    )
    return show.stdout if show.returncode == 0 else None


def synced(commit: str | None, master: Path, path: Path) -> Synced:
    """Return the pair as the sync commit left it."""
    return Synced(
        page=_show(commit, path),
        master=_show(commit, master),
    )


@dataclass
class Outcome:
    """What syncing a pair produced: its PO file, a page to write, and a warning."""

    po: polib.POFile | None
    page: bytes | None = None
    warning: str | None = None


def _mark_values(po: polib.POFile) -> polib.POFile:
    """Flag the value attributes, which start as the master's, as fine unchanged."""
    for entry in po:
        if Unit(entry.msgid, entry.msgctxt).is_value and IGNORE_SAME not in entry.flags:
            entry.flags.append(IGNORE_SAME)
    return po


def _po(entries: Iterable[polib.POEntry]) -> polib.POFile:
    # wrapwidth=0 must match Weblate's po_line_wrap of 65535, which wraps only at
    # newlines; a PO file loaded with polib.pofile needs it too.
    po = polib.POFile(wrapwidth=0)
    po.metadata = dict(HEADER)
    po.extend(entries)
    return _mark_values(po)


def _entries(units: Iterable[Unit], msgstrs: dict[Unit, str]) -> list[polib.POEntry]:
    return [
        polib.POEntry(
            msgid=u.msgid,
            msgctxt=u.msgctxt,
            msgstr=msgstrs.get(u, u.msgid if u.is_value else ""),
        )
        for u in units
    ]


def template(master: etree._Element) -> polib.POFile:
    """Return the PO template of a master."""
    return _po(_entries(extract(master), {}))


def _set_fuzzy(entry: polib.POEntry, *, fuzzy: bool) -> None:
    # First, where msgmerge puts it, so the file doesn't change on the next merge.
    if fuzzy and not entry.fuzzy:
        entry.flags.insert(0, FUZZY)
    elif not fuzzy and entry.fuzzy:
        entry.flags.remove(FUZZY)
        entry.previous_msgid = entry.previous_msgctxt = None


def _placeholder(po: polib.POFile, path: Path) -> polib.POFile:
    """Make the PO file untranslatable, for a translation that can't be converted.

    Its existence stops Weblate from starting the language over from scratch, and
    its translations are kept for when the translation lines up again.
    """
    for entry in po:
        entry.comment = PLACEHOLDER_NOTE.format(path=path)
        if READ_ONLY not in entry.flags:
            entry.flags.append(READ_ONLY)
    return po


def is_placeholder(po: polib.POFile) -> bool:
    """Return whether the PO file is a placeholder."""
    return any(READ_ONLY in entry.flags for entry in po)


def _merge(
    po: polib.POFile, pot: polib.POFile, *, keyed: bool, bumped: bool
) -> polib.POFile:
    """Bring the PO file up to the template, keeping the old English of changes.

    A changed string is fuzzy only if the master's version was bumped or its
    markup changed. A keyed file's context names its string, so a changed string
    keeps its old translation even when msgmerge finds the texts too different.
    """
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
                "-o",
                *map(str, (out, old, new)),
            ]
        )
        merged = polib.pofile(str(out), wrapwidth=0)
    obsolete = merged.obsolete_entries()
    if keyed:
        _restore_by_key(merged, {entry.msgctxt: entry for entry in obsolete})
    # polib lists obsolete entries with the live ones, so they'd block publishing.
    for entry in obsolete:
        merged.remove(entry)
    _follow_values(merged)
    if not bumped:
        _keep_translated(merged, po)
    if not keyed:
        _recheck_repeats(merged, po)
    # msgmerge drops custom flags, such as ignore-same.
    return _mark_values(merged)


def _restore_by_key(po: polib.POFile, old: dict[str | None, polib.POEntry]) -> None:
    """Give each untranslated string the obsolete translation of the same key."""
    for entry in po:
        theirs = old.get(entry.msgctxt)
        if entry.obsolete or entry.msgstr or theirs is None or not theirs.msgstr:
            continue
        entry.msgstr, entry.previous_msgid = theirs.msgstr, theirs.msgid
        _set_fuzzy(entry, fuzzy=True)


def _follow_values(po: polib.POFile) -> None:
    """Give each value attribute that was the master's the master's new value."""
    for entry in po:
        unit = Unit(entry.msgid, entry.msgctxt)
        if unit.is_value and entry.fuzzy and entry.msgstr == entry.previous_msgid:
            entry.msgstr = entry.msgid
            _set_fuzzy(entry, fuzzy=False)


def _keep_translated(merged: polib.POFile, po: polib.POFile) -> None:
    """Keep the translation of each string the master changed in place as translated.

    A string msgmerge only guessed from another one that is still there, or whose
    markup changed, stays fuzzy. So does a localised value attribute.
    """
    old = {(e.msgctxt, e.msgid): e for e in po if not e.obsolete}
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
            and same_markup(entry.msgid, theirs.msgid)
        ):
            _set_fuzzy(entry, fuzzy=False)


def _recheck_repeats(merged: polib.POFile, po: polib.POFile) -> None:
    """Mark a repeated string fuzzy where it repeats a different number of times.

    Its repeats are told apart by a count, which then no longer names the same one.
    """
    before = Counter(entry.msgid for entry in po if not entry.obsolete)
    after = Counter(entry.msgid for entry in merged)
    for entry in merged:
        count = before[entry.msgid], after[entry.msgid]
        if count[0] != count[1] and max(count) > 1 and entry.translated():
            _set_fuzzy(entry, fuzzy=True)


def _history(path: Path) -> Iterator[etree._Element]:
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
            yield parse(_show(commit, Path(name)) or b"")
        except etree.XMLSyntaxError:
            continue


def masters_at(path: Path, wanted: int) -> Iterator[etree._Element]:
    """Yield each committed state of the master at the version, newest first."""
    return (master for master in _history(path) if version(master) == wanted)


def _at_version(
    master_path: Path, current: etree._Element, wanted: int
) -> Iterator[etree._Element]:
    """Yield each state of the master at the version, the current one first."""
    return itertools.chain(
        [current] if version(current) == wanted else [],
        masters_at(master_path, wanted),
    )


def _unchecked(po: polib.POFile) -> polib.POFile:
    """Mark every translation fuzzy, for a translator to check against the master."""
    for entry in po:
        unit = Unit(entry.msgid, entry.msgctxt)
        if entry.msgstr and unit != TRANSLATOR_UNIT and entry.msgstr != entry.msgid:
            _set_fuzzy(entry, fuzzy=True)
    return po


def _from_translation(
    master_path: Path, localized: etree._Element, pot: polib.POFile
) -> polib.POFile:
    """Return the PO file a translation amounts to.

    The translation is aligned against the master at its own version, then merged
    into the current template. Failing that, it is aligned against the master at
    any version, and each of its strings needs checking.

    Raises MisalignedError if it lines up with no state of the master.
    """
    wanted, current = version(localized), parse(master_path)
    keyed = is_keyed(current)
    for master in _at_version(master_path, current, wanted):
        if (pairs := align(master, localized)) is not None:
            po = _po(_entries(extract(master), pairs))
            return _merge(po, pot, keyed=keyed, bumped=wanted != version(current))
    for master in itertools.chain([current], _history(master_path)):
        if (pairs := align(master, localized)) is not None:
            po = _po(_entries(extract(master), pairs))
            return _unchecked(_merge(po, pot, keyed=keyed, bumped=True))
    if (master := next(_at_version(master_path, current, wanted), None)) is None:
        msg = f"no English page at version {wanted}"
        raise MisalignedError(msg)
    raise MisalignedError(misalignment(master, localized))


def _combine(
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


def _translations(po: polib.POFile, *, keyed: bool) -> dict[Unit, str] | None:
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


def render_error(master: etree._Element, po: polib.POFile) -> str | None:
    """Return why the master can't render with the PO file's translations, if so.

    Fuzzy and untranslated strings stand in as the English, as the sync never
    publishes them.
    """
    translations = {unit: unit.msgid for unit in extract(master)}
    for entry in po.translated_entries():
        translations[Unit(entry.msgid, entry.msgctxt)] = entry.msgstr
    try:
        render(master, translations)
    except ValueError as error:
        return str(error)
    return None


def _page(master: etree._Element, po: polib.POFile, path: Path) -> bytes | None:
    """Return the page a PO file ready to publish amounts to, if it says something new.

    Raises ValueError if a translation is not well-formed or changes the structure.
    """
    if (translations := _translations(po, keyed=is_keyed(master))) is None:
        return None
    page = render(master, translations)
    # Compared as aligned, as both sides then have the same whitespace and markup.
    if path.exists():
        localized = parse(path)
        if version(localized) == version(master) and (
            align(master, localized) == align(master, page)
        ):
            return None
    return (
        XML_DECLARATION + etree.tostring(page.getroottree(), encoding="utf-8") + b"\n"
    )


def _publish(
    master: etree._Element, po: polib.POFile, path: Path, warning: str | None = None
) -> Outcome:
    try:
        return Outcome(po, _page(master, po, path), warning)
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
    outcome = _sync(master_path, path, po, last)
    if outcome.po is not None:
        outcome.po.metadata = {
            **HEADER,
            "Language": lang_from_filename(path),
            **(po.metadata if po is not None else {}),
        }
    return outcome


def _sync(
    master_path: Path, path: Path, po: polib.POFile | None, last: Synced
) -> Outcome:
    master = parse(master_path)
    pot = template(master)
    keyed = is_keyed(master)
    bumped = last.master is None or version(parse(last.master)) != version(master)
    existing = None if po is None else _merge(po, pot, keyed=keyed, bumped=bumped)
    weblate = None if po is None or is_placeholder(po) else existing
    page = path.read_bytes() if path.exists() else None
    if page is None:
        if last.page is not None or weblate is None:
            return Outcome(None)
        return _publish(master, weblate, path)
    if page == last.page and weblate is not None:
        return _publish(master, weblate, path)
    # A placeholder only lines up again once its xhtml or master has changed.
    if (
        page == last.page
        and existing is not None
        and (master_path.read_bytes() == last.master)
    ):
        return Outcome(_placeholder(existing, path), warning=_misaligned(path))
    # A placeholder never took the page's last state, so the page wins it all.
    base = None if weblate is None else last.page
    return _rebuild(master_path, path, existing, base)


def _misaligned(path: Path, reason: MisalignedError | None = None) -> str:
    warning = f"{path} doesn't line up with its master, so its PO file is read-only"
    return warning if reason is None else f"{warning}: {reason}"


def _rebuild(
    master_path: Path, path: Path, existing: polib.POFile | None, base: bytes | None
) -> Outcome:
    """Rebuild the PO file from the page, which changed or didn't line up."""
    master = parse(master_path)
    pot = template(master)
    try:
        rebuilt = _from_translation(master_path, parse(path), pot)
    except MisalignedError as error:
        placeholder = _placeholder(pot if existing is None else existing, path)
        return Outcome(placeholder, warning=_misaligned(path, error))
    if (reason := render_error(master, rebuilt)) is not None:
        placeholder = _placeholder(pot if existing is None else existing, path)
        warning = (
            f"{path} has strings the sync can't publish, so its PO file is "
            f"read-only: {reason}"
        )
        return Outcome(placeholder, warning=warning)
    warning = None
    if existing is not None and (
        conflicts := _combine(rebuilt, existing, _base(master_path, base, pot))
    ):
        warning = f"{path} and its PO file both changed {conflicts} strings"
    return _publish(master, rebuilt, path, warning)


def _base(
    master_path: Path, page: bytes | None, pot: polib.POFile
) -> polib.POFile | None:
    """Return the PO file the page at the last sync amounted to, None if none.

    It lined up then, as its PO file wasn't a placeholder, so it lines up now.
    """
    return None if page is None else _from_translation(master_path, parse(page), pot)
