# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

from pathlib import Path

import polib
import pytest
from fsfe_website_build.lib.misc import run_command
from fsfe_website_build.lib.translation_files import (
    BrokenFilesError,
    commit_sync,
    find_publish_error,
    sync_all_translations,
)
from fsfe_website_build.lib.translation_sync import SYNCED_BY, build_template
from fsfe_website_build.lib.translation_units import parse_page

MASTER = """<html>
  <version>1</version>
  <body><p>Free Software</p></body>
  <translator/>
</html>
"""
GERMAN = MASTER.replace("Free", "Freie")
MASTER_PATH = Path("fsfe.org/index.en.xhtml")
DE = Path("fsfe.org/index.de.xhtml")
FR = Path("fsfe.org/index.fr.xhtml")
POT = Path("translations/fsfe.org/index.xhtml.pot")


def _po_path(language: str) -> Path:
    return POT.with_name(f"index.xhtml.{language}.po")


def git(*args: str) -> str:
    return run_command(["git", *args])


@pytest.fixture(autouse=True)
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Work in a repository with a committed master and a German translation."""
    monkeypatch.chdir(tmp_path)
    git("init", "-q")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    git("config", "commit.gpgsign", "false")
    Path("global/languages").mkdir(parents=True)
    for language in ["de", "en", "fr"]:
        Path("global/languages", language).write_text("")
    MASTER_PATH.parent.mkdir()
    MASTER_PATH.write_text(MASTER)
    DE.write_text(GERMAN)
    git("add", ".")
    git("commit", "-qm", "init")


def _weblate(language: str) -> None:
    """Translate every string of the master as Weblate would."""
    po = build_template(parse_page(MASTER_PATH))
    for entry in po:
        entry.msgstr = "Logiciel libre"
    _po_path(language).write_text(str(po))


def sync_test() -> None:
    assert sync_all_translations() == ([], [])
    assert POT.exists()
    po = polib.pofile(str(_po_path("de")))
    assert po.find("Free Software").msgstr == "Freie Software"


def long_lines_unwrapped_test() -> None:
    long = " ".join(["Freie Software"] * 10)
    DE.write_text(MASTER.replace("Free Software", long))
    sync_all_translations()
    assert f'msgstr "{long}"' in _po_path("de").read_text().splitlines()
    sync_all_translations()
    assert f'msgstr "{long}"' in _po_path("de").read_text().splitlines()


def untracked_master_test() -> None:
    Path("fsfe.org/freesoftware").mkdir()
    Path("fsfe.org/freesoftware/freesoftware.en.xhtml").write_text(MASTER)
    sync_all_translations()
    assert sorted(Path("translations").rglob("*.pot")) == [POT]


def new_language_test() -> None:
    sync_all_translations()
    _weblate("fr")
    pages, _ = sync_all_translations()
    assert pages == [FR]
    assert parse_page(FR).findtext("body/p") == "Logiciel libre"


def orphans_test() -> None:
    commit_sync(sync_all_translations()[0])
    stale = [POT.with_name("gone.xhtml.pot"), POT.with_name("gone.xhtml.de.po")]
    for path in stale:
        path.write_text("")
    DE.unlink()
    sync_all_translations()
    assert not any(path.exists() for path in stale)
    assert not _po_path("de").exists()
    assert POT.exists()


def commit_test() -> None:
    sync_all_translations()
    _weblate("fr")
    commit_sync(sync_all_translations()[0])
    assert SYNCED_BY in git("log", "-1", "--format=%B")
    assert not git("status", "--porcelain")
    head = git("rev-parse", "HEAD")
    commit_sync([])
    assert git("rev-parse", "HEAD") == head


def warning_test() -> None:
    FR.write_text(MASTER.replace("p>", "h2>"))
    _, warnings = sync_all_translations()
    assert len(warnings) == 1
    assert str(FR) in warnings[0]


@pytest.mark.parametrize(
    "path", [POT.with_name("index.xhtml.pt_BR.po"), Path("fsfe.org/index.xx.xhtml")]
)
def unsupported_language_test(path: Path) -> None:
    sync_all_translations()
    path.write_text("")
    _, warnings = sync_all_translations()
    assert warnings == [f"Skipped {path}: {path.name.split('.')[-2]} isn't supported"]
    assert path.exists()
    assert not _po_path("xx").exists()


@pytest.mark.parametrize(
    ("path", "text"),
    [
        (FR, "<html>"),
        (_po_path("fr"), "msgid"),
        # polib takes a duplicate, msgmerge doesn't.
        (_po_path("fr"), 'msgid "a"\nmsgstr ""\n\nmsgid "a"\nmsgstr ""\n'),
        # polib drops the unterminated entry, msgfmt doesn't.
        (_po_path("fr"), 'msgid "Free Software\nmsgstr "Logiciel libre"\n'),
    ],
)
def broken_pair_test(path: Path, text: str) -> None:
    FR.write_text(GERMAN)
    sync_all_translations()
    path.write_text(text)
    files = {f: f.read_bytes() for f in [FR, _po_path("fr")]}
    with pytest.raises(BrokenFilesError, match=str(FR)):
        sync_all_translations()
    assert {f: f.read_bytes() for f in files} == files
    assert _po_path("de").exists()


def broken_master_test() -> None:
    sync_all_translations()
    MASTER_PATH.write_text("<html>")
    with pytest.raises(BrokenFilesError, match=str(MASTER_PATH)):
        sync_all_translations()
    assert POT.exists()
    assert _po_path("de").exists()


def edits_since_last_sync_test() -> None:
    DE.write_text(GERMAN.replace("<translator/>", "<translator>Anna</translator>"))
    git("commit", "-qam", "credit")
    commit_sync(sync_all_translations()[0])
    po = polib.pofile(str(_po_path("de")), wrapwidth=0)
    po.find("Free Software").msgstr = "Weblate"
    po.save(str(_po_path("de")))
    DE.write_text(DE.read_text().replace("Anna", "Ben"))
    pages, warnings = sync_all_translations()
    assert (pages, warnings) == ([DE], [])
    assert parse_page(DE).findtext("body/p") == "Weblate"
    assert parse_page(DE).findtext("translator") == "Ben"


@pytest.mark.parametrize(
    ("flags", "unsafe"), [([], True), (["fuzzy"], False)], ids=["translated", "fuzzy"]
)
def unpublishable_test(flags: list[str], *, unsafe: bool) -> None:
    sync_all_translations()
    po = polib.pofile(str(_po_path("de")), wrapwidth=0)
    entry = po.find("Free Software")
    entry.msgstr, entry.flags = '<a href="javascript:x">Freie</a> Software', flags
    po.save(str(_po_path("de")))
    assert ("Unsafe link" in (find_publish_error(_po_path("de")) or "")) is unsafe


def unpublishable_broken_test() -> None:
    sync_all_translations()
    _po_path("de").write_text("msgid")
    assert find_publish_error(_po_path("de"))


def dotted_name_test() -> None:
    master = Path("fsfe.org/activities/x.1.en.xhtml")
    master.parent.mkdir()
    master.write_text(MASTER)
    git("add", ".")
    git("commit", "-qm", "dotted")
    sync_all_translations()
    po = build_template(parse_page(master))
    for entry in po:
        entry.msgstr = "Logiciel libre"
    Path("translations/fsfe.org/activities/x.1.xhtml.fr.po").write_text(str(po))
    pages, _ = sync_all_translations()
    assert pages == [Path("fsfe.org/activities/x.1.fr.xhtml")]
