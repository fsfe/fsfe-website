# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

from pathlib import Path

import polib
import pytest
from fsfe_website_build.lib import translation_files
from fsfe_website_build.lib.misc import run_command
from fsfe_website_build.lib.translation_files import (
    commit,
    master_of,
    sync,
    unpublishable,
)
from fsfe_website_build.lib.translation_sync import SYNCED_BY, Outcome, template
from fsfe_website_build.lib.translation_units import parse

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
    po = template(parse(MASTER_PATH))
    for entry in po:
        entry.msgstr = "Logiciel libre"
    _po_path(language).write_text(str(po))


def sync_test() -> None:
    assert sync() == ([], [])
    assert POT.exists()
    po = polib.pofile(str(_po_path("de")))
    assert po.find("Free Software").msgstr == "Freie Software"


def long_lines_unwrapped_test() -> None:
    long = " ".join(["Freie Software"] * 10)
    DE.write_text(MASTER.replace("Free Software", long))
    sync()
    assert f'msgstr "{long}"' in _po_path("de").read_text().splitlines()
    sync()
    assert f'msgstr "{long}"' in _po_path("de").read_text().splitlines()


def untracked_master_test() -> None:
    Path("fsfe.org/freesoftware").mkdir()
    Path("fsfe.org/freesoftware/freesoftware.en.xhtml").write_text(MASTER)
    sync()
    assert sorted(Path("translations").rglob("*.pot")) == [POT]


def new_language_test() -> None:
    sync()
    _weblate("fr")
    pages, _ = sync()
    assert pages == [FR]
    assert parse(FR).findtext("body/p") == "Logiciel libre"


def orphans_test() -> None:
    commit(sync()[0])
    stale = [POT.with_name("gone.xhtml.pot"), POT.with_name("gone.xhtml.de.po")]
    for path in stale:
        path.write_text("")
    DE.unlink()
    sync()
    assert not any(path.exists() for path in stale)
    assert not _po_path("de").exists()
    assert POT.exists()


def commit_test() -> None:
    sync()
    _weblate("fr")
    commit(sync()[0])
    assert SYNCED_BY in git("log", "-1", "--format=%B")
    assert not git("status", "--porcelain")
    head = git("rev-parse", "HEAD")
    commit([])
    assert git("rev-parse", "HEAD") == head


def warning_test() -> None:
    FR.write_text(MASTER.replace("p>", "h2>"))
    _, warnings = sync()
    assert len(warnings) == 1
    assert str(FR) in warnings[0]


@pytest.mark.parametrize(
    "path", [POT.with_name("index.xhtml.pt_BR.po"), Path("fsfe.org/index.xx.xhtml")]
)
def unsupported_language_test(path: Path) -> None:
    sync()
    path.write_text("")
    _, warnings = sync()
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
    sync()
    path.write_text(text)
    files = {f: f.read_bytes() for f in [FR, _po_path("fr")]}
    pages, warnings = sync()
    assert pages == []
    assert len(warnings) == 1
    assert warnings[0].startswith(f"Skipped {FR}: ")
    assert {f: f.read_bytes() for f in files} == files
    assert _po_path("de").exists()


def broken_master_test() -> None:
    sync()
    MASTER_PATH.write_text("<html>")
    _, warnings = sync()
    assert len(warnings) == 1
    assert warnings[0].startswith(f"Skipped {MASTER_PATH}: ")
    assert POT.exists()
    assert _po_path("de").exists()


def unchanged_page_not_written_test(monkeypatch: pytest.MonkeyPatch) -> None:
    sync()
    page = DE.read_bytes()
    monkeypatch.setattr(
        translation_files, "sync_pair", lambda *_: Outcome(None, page=page)
    )
    assert sync() == ([], [])


def edits_since_last_sync_test() -> None:
    DE.write_text(GERMAN.replace("<translator/>", "<translator>Anna</translator>"))
    git("commit", "-qam", "credit")
    commit(sync()[0])
    po = polib.pofile(str(_po_path("de")), wrapwidth=0)
    po.find("Free Software").msgstr = "Weblate"
    po.save(str(_po_path("de")))
    DE.write_text(DE.read_text().replace("Anna", "Ben"))
    pages, warnings = sync()
    assert (pages, warnings) == ([DE], [])
    assert parse(DE).findtext("body/p") == "Weblate"
    assert parse(DE).findtext("translator") == "Ben"


def master_of_test() -> None:
    assert master_of(_po_path("de")) == MASTER_PATH


@pytest.mark.parametrize(
    ("flags", "unsafe"), [([], True), (["fuzzy"], False)], ids=["translated", "fuzzy"]
)
def unpublishable_test(flags: list[str], *, unsafe: bool) -> None:
    sync()
    po = polib.pofile(str(_po_path("de")), wrapwidth=0)
    entry = po.find("Free Software")
    entry.msgstr, entry.flags = '<a href="javascript:x">Freie</a> Software', flags
    po.save(str(_po_path("de")))
    assert ("Unsafe link" in (unpublishable(_po_path("de")) or "")) is unsafe


def unpublishable_broken_test() -> None:
    sync()
    _po_path("de").write_text("msgid")
    assert unpublishable(_po_path("de"))


def dotted_name_test() -> None:
    master = Path("fsfe.org/activities/x.1.en.xhtml")
    master.parent.mkdir()
    master.write_text(MASTER)
    git("add", ".")
    git("commit", "-qm", "dotted")
    sync()
    po = template(parse(master))
    for entry in po:
        entry.msgstr = "Logiciel libre"
    Path("translations/fsfe.org/activities/x.1.xhtml.fr.po").write_text(str(po))
    pages, _ = sync()
    assert pages == [Path("fsfe.org/activities/x.1.fr.xhtml")]
