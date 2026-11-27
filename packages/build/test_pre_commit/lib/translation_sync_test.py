# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

from pathlib import Path

import polib
import pytest
from fsfe_website_build.lib import translation_sync
from fsfe_website_build.lib.misc import run_command
from fsfe_website_build.lib.translation_sync import (
    IGNORE_SAME,
    READ_ONLY,
    SYNCED_BY,
    Outcome,
    build_template,
    find_last_sync_commit,
    is_placeholder,
    read_pair_at_commit,
    sync_pair,
)
from fsfe_website_build.lib.translation_units import parse_page
from lxml import etree

MASTER = """<html>
  <version>{version}</version>
  <body>
    <h1>Free Software</h1>
    <p>{paragraph}</p>
  </body>
  <translator/>
</html>
"""
V1 = "Free Software is software that respects your freedom."
V2 = "Free Software is software that respects your freedom and community."
GERMAN = """<html>
  <version>{version}</version>
  <body>
    <h1>Freie Software</h1>
    <p>Freie Software respektiert deine Freiheit.</p>
  </body>
  <translator>{translator}</translator>
</html>
"""


@pytest.fixture(autouse=True)
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Work in a repository whose master went from version 1 to 2."""

    def git(*args: str) -> None:
        run_command(["git", *args])

    monkeypatch.chdir(tmp_path)
    git("init", "-q")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    git("config", "commit.gpgsign", "false")
    for version, paragraph in [(1, V1), (2, V2)]:
        Path("page.en.xhtml").write_text(
            MASTER.format(version=version, paragraph=paragraph)
        )
        git("add", "page.en.xhtml")
        git("commit", "-qm", f"version {version}")


MASTER_PATH = Path("page.en.xhtml")
DE = Path("page.de.xhtml")


def history_test() -> None:
    def git(*args: str) -> None:
        run_command(["git", *args])

    page = Path("old page.en.xhtml")
    for content in [
        "<html><version>1</version><p>one</p></html>",
        "<html><version>2</version><p>two</p></html>",
        "<html><version>2</version><p>broken</html>",
        "<html><version>2</version><p>deux</p></html>",
        "<html><version>3</version><p>three</p></html>",
    ]:
        page.write_text(content)
        git("add", page.name)
        git("commit", "-qm", content)
    git("mv", page.name, "new pâge.en.xhtml")
    git("commit", "-qm", "rename")
    history = translation_sync._master_history(Path("new pâge.en.xhtml"))
    found = [etree.tostring(m) for m in history]
    assert found == [
        b"<html><version>3</version><p>three</p></html>",
        b"<html><version>3</version><p>three</p></html>",
        b"<html><version>2</version><p>deux</p></html>",
        b"<html><version>2</version><p>two</p></html>",
        b"<html><version>1</version><p>one</p></html>",
    ]


def _sync(
    po: polib.POFile | None = None, *, master: Path = MASTER_PATH, page: Path = DE
) -> Outcome:
    """Sync the German page and commit the result, as the tool does."""
    po_path = page.with_suffix(".po")
    outcome = sync_pair(
        master, page, po, read_pair_at_commit(find_last_sync_commit(), master, page)
    )
    if outcome.page is not None:
        page.write_bytes(outcome.page)
    po_path.unlink(missing_ok=True)
    if outcome.po is not None:
        outcome.po.save(str(po_path))
        outcome.po = polib.pofile(str(po_path), wrapwidth=0)
    run_command(["git", "add", "--all"])
    run_command(
        ["git", "commit", "-q", "--allow-empty", "-m", "sync", "--trailer", SYNCED_BY]
    )
    return outcome


def up_to_date_translation_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    outcome = _sync()
    assert outcome.po is not None
    assert all(entry.translated() for entry in outcome.po)
    # The xhtml already says everything the PO file does.
    assert outcome.page is None


def outdated_translation_test() -> None:
    DE.write_text(GERMAN.format(version=1, translator="Anna"))
    po = _sync().po
    assert po is not None
    assert po.find("Free Software").msgstr == "Freie Software"
    assert po.find(V2).fuzzy
    assert po.find(V2).previous_msgid == V1


def _translate_v2(po: polib.POFile | None, msgstr: str) -> polib.POFile:
    assert po is not None
    entry = po.find(V2)
    entry.flags.remove("fuzzy")
    entry.msgstr = msgstr
    return po


def publish_test() -> None:
    DE.write_text(GERMAN.format(version=1, translator="Anna"))
    po = _translate_v2(_sync().po, "Neu.")
    page = _sync(po).page
    assert page is not None
    assert parse_page(page).findtext("version") == "2"
    assert parse_page(page).findtext("body/p") == "Neu."
    assert parse_page(page).findtext("translator") == "Anna"


def credit_optional_test() -> None:
    DE.write_text(GERMAN.format(version=1, translator=""))
    outcome = _sync(_translate_v2(_sync().po, "Neu."))
    assert outcome.page is not None
    assert parse_page(outcome.page).findtext("version") == "2"
    assert not parse_page(outcome.page).findtext("translator")
    # The empty credit doesn't count as news, so the page settles.
    assert _sync(outcome.po).page is None


def whitespace_only_change_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    po = _sync().po
    assert po is not None
    po.find("Free Software").msgstr = "Freie\n  Software "
    assert _sync(po).page is None


def broken_markup_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    po = _sync().po
    assert po is not None
    po.find("Free Software").msgstr = "Freie <b>Software"
    outcome = _sync(po)
    assert outcome.page is None
    assert outcome.warning
    assert "well-formed" in outcome.warning


def misaligned_translation_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna").replace("h1>", "h2>"))
    placeholder = _sync().po
    assert placeholder is not None
    assert is_placeholder(placeholder)
    # It is retried on every sync, so fixing the xhtml lifts it.
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    fixed = _sync(placeholder).po
    assert fixed is not None
    assert not is_placeholder(fixed)


def misaligning_edit_keeps_weblate_test() -> None:
    DE.write_text(GERMAN.format(version=1, translator="Anna"))
    po = _translate_v2(_sync().po, "Neu.")
    misaligned = GERMAN.format(version=1, translator="Anna").replace("h1>", "h2>")
    DE.write_text(misaligned)
    outcome = _sync(po)
    assert outcome.po is not None
    assert is_placeholder(outcome.po)
    assert all(READ_ONLY in entry.flags for entry in outcome.po)
    assert outcome.po.find(V2).msgstr == "Neu."
    assert outcome.page is None
    assert DE.read_text() == misaligned
    # Once the xhtml lines up again, the strings it lacks come back from Weblate.
    DE.write_text(GERMAN.format(version=1, translator="Anna"))
    restored = _sync(outcome.po).po
    assert restored is not None
    assert not is_placeholder(restored)
    assert restored.find(V2).msgstr == "Neu."


def complete_placeholder_unpublished_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    po = _sync().po
    DE.write_text(GERMAN.format(version=1, translator="Anna").replace("h1>", "h2>"))
    placeholder = _sync(po).po
    assert placeholder is not None
    assert all(entry.translated() for entry in placeholder)
    assert _sync(placeholder).page is None


def changed_master_retries_placeholder_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna").replace("h1>", "h2>"))
    placeholder = _sync().po
    MASTER_PATH.write_text(MASTER.format(version=2, paragraph=V2).replace("h1>", "h2>"))
    retried = _sync(placeholder).po
    assert retried is not None
    assert not is_placeholder(retried)


def new_language_test() -> None:
    po = build_template(parse_page(MASTER_PATH))
    for entry in po:
        entry.msgstr = "Neu"
    page = _sync(po).page
    assert page is not None
    assert parse_page(page).findtext("translator") == "Neu"


def removed_string_test() -> None:
    po = build_template(parse_page(MASTER_PATH))
    po.append(polib.POEntry(msgid="Gone", msgstr="Weg"))
    merged = _sync(po).po
    assert merged is not None
    assert merged.find("Gone", include_obsolete_entries=True) is None


def deleted_translation_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    po = _sync().po
    DE.unlink()
    assert _sync(po).po is None


def both_changed_test() -> None:
    DE.write_text(GERMAN.format(version=1, translator="Anna"))
    po = _translate_v2(_sync().po, "Neu.")
    po.find("Free Software").msgstr = "Weblate"
    DE.write_text(GERMAN.format(version=1, translator="Anna").replace("Freie", "Frei"))
    outcome = _sync(po)
    assert outcome.po is not None
    # The xhtml wins where both translate a string, Weblate fills in the rest.
    assert outcome.po.find("Free Software").msgstr == "Frei Software"
    assert outcome.po.find(V2).msgstr == "Neu."
    assert outcome.warning
    assert "both changed" in outcome.warning


def unsafe_po_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    po = _sync().po
    assert po is not None
    po.find("Your name").msgstr = '<a href="javascript:evil()">Anna</a>'
    outcome = _sync(po)
    assert outcome.page is None
    assert outcome.warning
    assert "Unsafe link" in outcome.warning


def new_header_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    po = _sync().po
    assert po is not None
    assert po.metadata["Language"] == "de"
    assert po.metadata["Report-Msgid-Bugs-To"] == "translators@lists.fsfe.org"
    assert po.metadata["Content-Type"] == "text/plain; charset=UTF-8"


@pytest.mark.parametrize("xhtml", [False, True])
def kept_header_test(*, xhtml: bool) -> None:
    DE.write_text(GERMAN.format(version=1, translator="Anna"))
    po = _sync().po
    assert po is not None
    po.metadata["Last-Translator"] = "Anna <anna@example.org>"
    po.metadata["Language"] = "de_AT"
    if xhtml:
        DE.write_text(GERMAN.format(version=1, translator="Ben"))
    synced = _sync(po).po
    assert synced is not None
    assert synced.metadata["Last-Translator"] == "Anna <anna@example.org>"
    assert synced.metadata["Language"] == "de_AT"


def quiet_sync_test() -> None:
    # A sync that changes nothing still records the state, so later edits count.
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    po = _sync(_sync().po).po
    assert po is not None
    po.find("Free Software").msgstr = "Freie Software!"
    outcome = _sync(po)
    assert outcome.warning is None
    assert outcome.page is not None
    assert parse_page(outcome.page).findtext("body/h1") == "Freie Software!"


def rewrapped_po_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    po = _sync().po
    assert po is not None
    po.wrapwidth = 20
    po.metadata["PO-Revision-Date"] = "2026-11-03 12:00+0000"
    DE.write_text(GERMAN.format(version=2, translator="Ben"))
    outcome = _sync(polib.pofile(str(po)))
    # Only the xhtml changed, so there is no conflict to warn of.
    assert outcome.warning is None
    assert outcome.po is not None
    assert outcome.po.find("Your name", msgctxt="translator").msgstr == "Ben"


def unchanged_pair_skips_history_test(monkeypatch: pytest.MonkeyPatch) -> None:
    def walk(*_: object) -> None:
        raise AssertionError

    DE.write_text(GERMAN.format(version=1, translator="Anna"))
    po = _sync().po
    with monkeypatch.context() as patch:
        patch.setattr(translation_sync, "_master_history", walk)
        assert _sync(po).warning is None
    DE.write_text(GERMAN.format(version=1, translator="Anna").replace("h1>", "h2>"))
    placeholder = _sync().po
    monkeypatch.setattr(translation_sync, "_master_history", walk)
    outcome = _sync(placeholder)
    assert outcome.po is not None
    assert is_placeholder(outcome.po)
    assert outcome.warning


IMAGE = '<img src="{src}" alt="{alt}"/>'


def _with_image() -> polib.POFile:
    """Sync a German page whose master gained an image, its src a value attribute."""
    master = MASTER.format(version=2, paragraph=V2)
    MASTER_PATH.write_text(
        master.replace("</h1>", "</h1>" + IMAGE.format(src="/a.png", alt="A"))
    )
    german = GERMAN.format(version=2, translator="Anna")
    DE.write_text(
        german.replace("</h1>", "</h1>" + IMAGE.format(src="/a.de.png", alt="B"))
    )
    po = _sync().po
    assert po is not None
    return po


def value_attributes_ignore_same_test() -> None:
    po = _with_image()
    assert IGNORE_SAME in po.find("/a.png", msgctxt="@src").flags
    assert [entry.msgid for entry in po if IGNORE_SAME in entry.flags] == ["/a.png"]
    pot = build_template(parse_page(MASTER_PATH))
    assert [entry.msgid for entry in pot if IGNORE_SAME in entry.flags] == ["/a.png"]
    # A value attribute starts as the master's, which suits most languages.
    assert [entry.msgstr for entry in pot if entry.msgid in {"/a.png", "A"}] == [
        "/a.png",
        "",
    ]


def ignore_same_is_stable_test() -> None:
    po = _with_image()
    text = str(po)
    outcome = _sync(po)
    assert outcome.page is None
    assert outcome.po is not None
    assert str(outcome.po) == text


def ignore_same_on_placeholder_test() -> None:
    po = _with_image()
    DE.write_text(DE.read_text().replace("h1>", "h2>"))
    placeholder = _sync(po).po
    assert placeholder is not None
    assert is_placeholder(placeholder)
    entry = placeholder.find("/a.png", msgctxt="@src")
    assert {IGNORE_SAME, READ_ONLY} <= set(entry.flags)
    assert entry.msgstr == "/a.de.png"
    again = _sync(placeholder).po
    assert again is not None
    assert str(again) == str(placeholder)


TEXTS_MASTER = """<data>
  <version>{version}</version>
  <text id="hello">Hello</text>
  <text id="news">{news}</text>
  <text id="bye">Bye</text>
</data>
"""
TEXTS_PATH = Path("texts.en.xml")
TEXTS_DE = Path("texts.de.xml")


def _keyed_repo() -> None:
    """Commit a keyed master whose "news" string changed from version 1 to 2."""
    for version, news in [(1, "News"), (2, "Latest news")]:
        TEXTS_PATH.write_text(TEXTS_MASTER.format(version=version, news=news))
        run_command(["git", "add", str(TEXTS_PATH)])
        run_command(["git", "commit", "-qm", f"texts {version}"])


def _sync_texts(po: polib.POFile | None = None) -> Outcome:
    return _sync(po, master=TEXTS_PATH, page=TEXTS_DE)


def keyed_partial_publish_test() -> None:
    _keyed_repo()
    TEXTS_DE.write_text(
        '<data><version>2</version><text id="hello">Hallo</text></data>'
    )
    po = _sync_texts().po
    assert po is not None
    po.find("Hello", msgctxt="hello").msgstr = "Hallo!"
    page = _sync_texts(po).page
    assert page is not None
    assert [e.get("id") for e in parse_page(page).iterfind("text")] == ["hello"]
    assert parse_page(page).findtext("text") == "Hallo!"


def keyed_outdated_string_waits_test() -> None:
    _keyed_repo()
    TEXTS_DE.write_text(
        '<data><version>1</version><text id="hello">Hallo</text>'
        '<text id="news">Neues</text></data>'
    )
    outcome = _sync_texts()
    assert outcome.po is not None
    assert outcome.po.find("Latest news", msgctxt="news").fuzzy
    # The outdated string stays published until it is checked.
    assert outcome.page is None
    entry = outcome.po.find("Latest news", msgctxt="news")
    entry.flags.remove("fuzzy")
    entry.msgstr = "Das Neueste"
    page = _sync_texts(outcome.po).page
    assert page is not None
    assert parse_page(page).findtext("version") == "2"
    assert parse_page(page).findtext("text[@id='news']") == "Das Neueste"


def page_edit_keeps_weblate_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    po = _sync().po
    assert po is not None
    po.find("Free Software").msgstr = "Weblate"
    DE.write_text(DE.read_text().replace("respektiert", "achtet"))
    outcome = _sync(po)
    assert outcome.warning is None
    assert outcome.page is not None
    assert parse_page(outcome.page).findtext("body/h1") == "Weblate"
    assert "achtet" in str(parse_page(outcome.page).findtext("body/p"))


def unbumped_change_stays_translated_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    po = _sync().po
    MASTER_PATH.write_text(MASTER.format(version=2, paragraph=V2 + " Really."))
    outcome = _sync(po)
    assert outcome.po is not None
    entry = outcome.po.find(V2 + " Really.")
    assert entry.msgstr == "Freie Software respektiert deine Freiheit."
    assert not entry.fuzzy
    assert outcome.page is None


def repeated_string_moved_test() -> None:
    twice = MASTER.format(version=2, paragraph="Donate").replace(
        "</body>", "<p>Donate</p></body>"
    )
    MASTER_PATH.write_text(twice)
    german = twice.replace("Donate</p></body>", "Unten</p></body>")
    DE.write_text(german.replace("Donate", "Oben"))
    po = _sync().po
    MASTER_PATH.write_text(twice.replace("<body>", "<body><p>Donate</p>"))
    outcome = _sync(po)
    assert outcome.po is not None
    donate = [entry for entry in outcome.po if entry.msgid == "Donate"]
    assert all(entry.fuzzy for entry in donate if entry.msgstr)


def other_version_needs_checking_test() -> None:
    DE.write_text(GERMAN.format(version=0, translator="Anna"))
    outcome = _sync()
    assert outcome.po is not None
    assert not is_placeholder(outcome.po)
    assert outcome.po.find("Free Software").msgstr == "Freie Software"
    assert all(entry.fuzzy for entry in outcome.po if entry.msgctxt != "translator")


def placeholder_tells_translators_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna").replace("h1>", "h2>"))
    outcome = _sync()
    assert outcome.po is not None
    assert all(str(DE) in entry.comment for entry in outcome.po)
    assert outcome.warning
    assert "h2" in outcome.warning


def unpublishable_page_test() -> None:
    paragraph = '<b class="x">Free</b> Software.'
    MASTER_PATH.write_text(MASTER.format(version=2, paragraph=paragraph))
    german = GERMAN.format(version=2, translator="Anna")
    DE.write_text(german.replace("<p>Freie", '<p><b klasse="x">Freie</b>'))
    outcome = _sync()
    assert outcome.po is not None
    assert is_placeholder(outcome.po)
    assert outcome.page is None
    assert outcome.warning
    assert "klasse" in outcome.warning


def no_master_at_version_test() -> None:
    DE.write_text(GERMAN.format(version=7, translator="Anna").replace("h1>", "h2>"))
    outcome = _sync()
    assert outcome.warning
    assert "no English page at version 7" in outcome.warning


def realigned_placeholder_keeps_page_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    po = _sync().po
    assert po is not None
    po.find("Free Software").msgstr = "Weblate"
    DE.write_text(DE.read_text().replace("h1>", "h2>"))
    placeholder = _sync(po).po
    MASTER_PATH.write_text(MASTER.format(version=2, paragraph=V2).replace("h1>", "h2>"))
    outcome = _sync(placeholder)
    assert outcome.po is not None
    assert outcome.po.find("Free Software").msgstr == "Freie Software"


def unbumped_markup_change_waits_test() -> None:
    DE.write_text(GERMAN.format(version=2, translator="Anna"))
    po = _sync().po
    linked = V2.replace("freedom", '<a href="/x.html">freedom</a>')
    MASTER_PATH.write_text(MASTER.format(version=2, paragraph=linked))
    outcome = _sync(po)
    assert outcome.po is not None
    assert outcome.po.find(linked).fuzzy


def unbumped_email_change_waits_test() -> None:
    # Kept as translated, it would never render, and fail every sync's checks.
    text = "Mail <email>{}@fsfe.org</email>"
    page = MASTER.format(version=2, paragraph=text)
    MASTER_PATH.write_text(page.format("old"))
    DE.write_text(page.format("old"))
    po = _sync().po
    MASTER_PATH.write_text(page.format("new"))
    outcome = _sync(po)
    assert outcome.warning is None
    assert outcome.po is not None
    assert outcome.po.find(text.format("new")).fuzzy


def keyed_change_keeps_own_translation_test() -> None:
    master = '<data><text id="a">{}</text><text id="b">Donate now to us</text></data>'
    TEXTS_PATH.write_text(master.format("Donate"))
    TEXTS_DE.write_text(
        '<data><text id="a">Spenden</text><text id="b">Spende uns jetzt</text></data>'
    )
    po = _sync_texts().po
    # Closer to the other string than to its own old text.
    TEXTS_PATH.write_text(master.format("Donate now to us!"))
    outcome = _sync_texts(po)
    assert outcome.po is not None
    entry = outcome.po.find("Donate now to us!", msgctxt="a")
    assert (entry.msgstr, entry.fuzzy) == ("Spenden", False)


def master_value_follows_master_test() -> None:
    po = _with_image()
    master = MASTER_PATH.read_text().replace("/a.png", "/b.png")
    MASTER_PATH.write_text(master.replace("<version>2", "<version>3"))
    DE.write_text(DE.read_text().replace("/a.de.png", "/a.png"))
    outcome = _sync(po)
    assert outcome.po is not None
    entry = outcome.po.find("/b.png", msgctxt="@src")
    assert entry.msgstr == "/b.png"
    assert not entry.fuzzy


def unbumped_localised_value_waits_test() -> None:
    po = _with_image()
    MASTER_PATH.write_text(MASTER_PATH.read_text().replace("/a.png", "/b.png"))
    outcome = _sync(po)
    assert outcome.po is not None
    entry = outcome.po.find("/b.png", msgctxt="@src")
    assert entry.msgstr == "/a.de.png"
    assert entry.fuzzy


def quoted_trailer_is_no_sync_test() -> None:
    message = f"docs: the sync adds the {SYNCED_BY} trailer"
    run_command(["git", "commit", "-q", "--allow-empty", "-m", message])
    assert find_last_sync_commit() is None
