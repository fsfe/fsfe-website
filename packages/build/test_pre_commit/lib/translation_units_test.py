# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

from typing import TYPE_CHECKING

import pytest
from fsfe_website_build.lib.translation_units import (
    TRANSLATOR_UNIT,
    Unit,
    align,
    extract,
    misalignment,
    parse,
    render,
    same_markup,
    version,
)
from lxml import etree

if TYPE_CHECKING:
    from pathlib import Path

MASTER = b"""<html>
  <version>2</version>
  <head><title>Hello</title></head>
  <body>
    <p>Read
       <a href="/a.html">this</a> now.</p>
    <div><img src="/x.png" alt="An image"/></div>
    <ul><li><a href="/b.html">Link</a></li></ul>
    <p class="note">Hello</p>
    <!-- not a string -->
  </body>
  <followup>no</followup>
  <translator/>
</html>"""

GERMAN = b"""<html>
  <version>2</version>
  <head><title>Hallo</title></head>
  <body>
    <p>Lies <a href="/a.html">das</a> jetzt.</p>
    <div><img src="/x.de.png" alt="Ein Bild"/></div>
    <ul><li><a href="/b.de.html">Verweis</a></li></ul>
    <p>Hallo!</p>
  </body>
  <followup>nein</followup>
  <translator>Anna &amp; Ben</translator>
</html>"""

PAIRS = {
    Unit("Hello"): "Hallo",
    Unit('Read <a href="/a.html">this</a> now.'): (
        'Lies <a href="/a.html">das</a> jetzt.'
    ),
    Unit("/x.png", "@src"): "/x.de.png",
    Unit("An image"): "Ein Bild",
    Unit('<a href="/b.html">Link</a>'): '<a href="/b.de.html">Verweis</a>',
    Unit("Hello", "2"): "Hallo!",
    TRANSLATOR_UNIT: "Anna &amp; Ben",
}


def align_test() -> None:
    assert align(parse(MASTER), parse(GERMAN)) == PAIRS


def align_extra_text_test() -> None:
    # Text where the master has none would be lost on rendering.
    localized = GERMAN.replace(b"<div>", b"<div>Text")
    assert isinstance(align(parse(MASTER), parse(localized)), str)


def render_test() -> None:
    page = render(parse(MASTER), PAIRS)
    assert page.findtext("translator") == "Anna & Ben"
    assert page.xpath("string(body/p)") == "Lies das jetzt."
    assert page.xpath("string(body/ul/li/a/@href)") == "/b.de.html"
    assert page.xpath("string(body/div/img/@alt)") == "Ein Bild"
    assert page.xpath("string(body/div/img/@src)") == "/x.de.png"
    # Everything outside the strings comes from the master.
    assert page.xpath("string(body/p[2]/@class)") == "note"
    assert page.findtext("followup") == "no"
    assert page.findtext("version") == "2"


def render_changed_markup_test() -> None:
    with pytest.raises(ValueError, match="children"):
        render(parse(MASTER), {**PAIRS, Unit("Hello"): "<strong>Hallo</strong>"})


@pytest.mark.parametrize(
    ("link", "safe"),
    [
        ("https://fsfe.org", True),
        ("https://example.org/de/", True),  # a localised outside page
        ("mailto:a@fsfe.org", True),
        ("../a.html#top", True),
        ("#top", True),
        ("//fsfe.org/a.html", True),
        ("irc://irc.libera.chat", True),  # the master's own
        ("javascript:alert(1)", False),
        (" JavaScript:alert(1)", False),
        ("data:text/html,x", False),
        ("irc://evil.example", False),
        ("//evil.example", False),
        ("\\\\evil.example", False),
        ("/\\evil.example", False),
        ("https://[::1", False),
    ],
)
def render_link_test(link: str, *, safe: bool) -> None:
    chat = '<a href="irc://irc.libera.chat">Chat</a>'
    master = parse(f"<html><p>{chat}</p></html>".encode())
    pairs = {Unit(chat): f'<a href="{link}">C</a>'}
    if safe:
        assert render(master, pairs).xpath("string(p/a/@href)") == link
    else:
        with pytest.raises(ValueError, match="Unsafe link"):
            render(master, pairs)


@pytest.mark.parametrize(
    ("src", "safe"),
    [
        ("/x.de.png", True),
        ("x.de.png", True),
        ("https://fsfe.org/x.png", True),
        ("https://pics.fsfe.org/x.png", True),
        ("//download.fsfe.org/x.webm", True),
        ("https://cdn.example/x.png", True),  # the master's own
        ("https://evil.example/x.png", False),
        ("https://fsfe.org.evil.example/x.png", False),
        ("https://evil.example\\@fsfe.org/x.png", False),
        ("//evil.example/x.png", False),
        ("\\\\evil.example/x.png", False),
        ("ftp://fsfe.org/x.png", False),
        ("data:image/png;base64,AAAA", False),
        ("mailto:a@fsfe.org", False),
    ],
)
def render_src_test(src: str, *, safe: bool) -> None:
    # Unlike a link, an image loads without a click, so it stays on fsfe.org.
    image = '<img src="https://cdn.example/x.png"/>'
    master = parse(f"<html><p>Look: {image}</p></html>".encode())
    pairs = {Unit(f"Look: {image}"): f'Schau: <img src="{src}"/>'}
    if safe:
        assert render(master, pairs).xpath("string(p/img/@src)") == src
    else:
        with pytest.raises(ValueError, match="Unsafe link"):
            render(master, pairs)


def render_whitelisted_element_test() -> None:
    # The structure check skips such an element whole, but a PO file mustn't.
    master = parse(b'<html><p>Your <label for="email">email</label></p></html>')
    pairs = {
        Unit('Your <label for="email">email</label>'): (
            'Deine <label for="email" onclick="evil()">E-Mail</label>'
        )
    }
    with pytest.raises(ValueError, match="onclick"):
        render(master, pairs)


@pytest.mark.parametrize(
    "credit",
    ['<a href="https://example.org">Anna</a>', "<script>evil()</script>"],
)
def render_credit_markup_test(credit: str) -> None:
    # The footer prints the credit with value-of, so markup would only be lost.
    master = parse(b"<html><p>Hello</p><translator/></html>")
    pairs = {Unit("Hello"): "Hallo", TRANSLATOR_UNIT: credit}
    with pytest.raises(ValueError, match="Only text is allowed in <translator>"):
        render(master, pairs)


def align_credit_markup_test() -> None:
    localized = GERMAN.replace(
        b"Anna &amp; Ben", b'\n  Anna (<a href="https://a.example">A&amp;B</a>)\n'
    )
    assert align(parse(MASTER), parse(localized)) == {
        **PAIRS,
        TRANSLATOR_UNIT: "Anna (A&amp;B)",
    }


def form_language_test() -> None:
    form = (
        b'<html><form><input type="hidden" name="language" value="%s"/></form></html>'
    )
    master, german = parse(form % b"en_GB"), parse(form % b"de_DE")
    assert extract(master) == [Unit("en_GB")]
    assert align(master, german) == {Unit("en_GB"): "de_DE"}


def no_break_space_test() -> None:
    page = '<html><div><img alt=" a\u00a0b "/></div><p>10\u00a0km\n  away</p></html>'
    master = parse(page.encode())
    assert extract(master) == [Unit("a\u00a0b"), Unit("10\u00a0km away")]


def pre_test() -> None:
    code = "<pre>\n  if x:\n      <b>y</b>\n</pre>"
    master = parse(f"<html><div>{code}</div></html>".encode())
    [unit] = extract(master)
    assert unit.msgid == "\n  if x:\n      <b>y</b>\n"
    assert etree.tostring(render(master, {unit: unit.msgid})[0][0]).decode() == code


def comments_test() -> None:
    master = parse(
        b"<?xml-stylesheet href='a.xsl'?><html><!-- note --><p>Hi<!-- x --> there</p>"
        b"<?pi?></html><!-- Local Variables: -->"
    )
    assert extract(master) == [Unit("Hi there")]
    page = render(master, {Unit("Hi there"): "Hallo"})
    assert etree.tostring(page.getroottree()) == (
        b"<?xml-stylesheet href='a.xsl'?><html><!-- note --><p>Hallo</p>"
        b"<?pi?></html><!-- Local Variables: -->"
    )


@pytest.mark.parametrize(
    "unit", [Unit("Hello"), TRANSLATOR_UNIT], ids=["text", "credit"]
)
@pytest.mark.parametrize("node", ["<!--#include virtual='/x'-->", "<?php evil()?>"])
def render_comment_test(unit: Unit, node: str) -> None:
    master = parse(b"<html><p>Hello</p><translator/></html>")
    pairs = {Unit("Hello"): "Hallo", TRANSLATOR_UNIT: "Anna", unit: f"Hi {node}"}
    with pytest.raises(ValueError, match="Comments and processing instructions"):
        render(master, pairs)


@pytest.mark.parametrize(
    ("email", "allowed"),
    [
        ('<email mailto="yes">a@fsfe.org</email>', True),
        ('<email mailto="yes">x" ONMOUSEOVER="alert(1)</email>', False),
        ('<email mailto="yes" aria-label="x">a@fsfe.org</email>', False),
        ('<email mailto="yes">b@fsfe.org</email>', False),
    ],
)
def render_email_test(email: str, *, allowed: bool) -> None:
    # email-obfuscate.xsl outputs the address with disable-output-escaping.
    mail = '<email mailto="yes">a@fsfe.org</email>'
    master = parse(f"<html><p>Mail {mail}</p><li>{mail}</li></html>".encode())
    assert extract(master) == [Unit(f"Mail {mail}")]
    pairs = {Unit(f"Mail {mail}"): f"Schreib an {email}"}
    if allowed:
        assert render(master, pairs).findtext("p/email") == "a@fsfe.org"
    else:
        with pytest.raises(ValueError, match="<email> must stay"):
            render(master, pairs)


def render_script_test() -> None:
    master = parse(b"<html><p>Intro <script>count()</script></p></html>")
    pairs = {Unit("Intro <script>count()</script>"): "Hi <script>steal()</script>"}
    with pytest.raises(ValueError, match="<script> must stay"):
        render(master, pairs)


def value_attributes_test() -> None:
    master = parse(
        b'<html><discussion href="https://a.example/1"/>'
        b'<figure><img src="/a.png"/><img src="/a.png"/></figure>'
        b'<div><a href="/x.html">X</a><a href="/x.html">Y</a></div>'
        b'<video><track srclang="en" label="English"/></video></html>'
    )
    units = extract(master)
    assert units == [
        Unit("https://a.example/1", "@href"),
        Unit("/a.png", "@src"),
        Unit("/a.png", "@src 2"),
        Unit("/x.html", "@href"),
        Unit("X"),
        Unit("/x.html", "@href 2"),
        Unit("Y"),
        Unit("en", "@srclang"),
        Unit("English"),
    ]
    pairs = {unit: unit.msgid if unit.is_value else "T" for unit in units}
    page = render(master, {**pairs, Unit("/a.png", "@src 2"): "/a.it.png"})
    assert page.xpath("figure/img/@src") == ["/a.png", "/a.it.png"]
    assert align(master, page) == {**pairs, Unit("/a.png", "@src 2"): "/a.it.png"}


def render_unsafe_value_attribute_test() -> None:
    master = parse(b'<html><figure><img src="/a.png" alt="A"/></figure></html>')
    pairs = {Unit("/a.png", "@src"): "https://evil.example/a.png", Unit("A"): "B"}
    with pytest.raises(ValueError, match="Unsafe link"):
        render(master, pairs)


def normal_form_test() -> None:
    # A PO file's strings in the form align() gives, so the sync can compare them.
    sloppy = {
        **PAIRS,
        Unit("Hello"): "  Hallo\n",
        Unit("/x.png", "@src"): " /x.de.png",
        TRANSLATOR_UNIT: "Anna  &#38; Ben",
    }
    master = parse(MASTER)
    assert align(master, render(master, sloppy)) == PAIRS


TEXTS = b"""<data>
  <version>1</version>
  <!-- Footer -->
  <text id="hello">Hello</text>
  <text id="more">Read <a href="/a.html">more</a>.</text>
  <text id="bye">Bye</text>
</data>"""

TEXTS_DE = b"""<data>
  <version>1</version>
  <text id="more">Lies <a href="/a.de.html">mehr</a>.</text>
  <text id="gone">Weg</text>
  <text id="hello">Hallo</text>
  <text id="bye"></text>
</data>"""

TEXTS_PAIRS = {
    Unit("Hello", "hello"): "Hallo",
    Unit('Read <a href="/a.html">more</a>.', "more"): (
        'Lies <a href="/a.de.html">mehr</a>.'
    ),
}


def render_html_entities_test() -> None:
    master = parse(b"<html><p>Hello</p></html>")
    page = render(master, {Unit("Hello"): "A&nbsp;&AMP;&lt;&quot;"})
    assert page.findtext("p") == 'A\xa0&<"'


def render_attribute_entities_test() -> None:
    master = parse(b'<html><figure><img src="/a&amp;b.png" alt="A"/></figure></html>')
    pairs = {Unit("/a&b.png", "@src"): "/a&amp;b.png", Unit("A"): "B&nbsp;C"}
    page = render(master, pairs)
    assert page.xpath("string(figure/img/@alt)") == "B\xa0C"
    assert page.xpath("string(figure/img/@src)") == "/a&amp;b.png"


def page_with_texts_test() -> None:
    page = parse(b'<html><body><p>Hello</p></body><text id="a">A</text></html>')
    assert extract(page) == [Unit("Hello"), Unit("A")]


def align_keyed_test() -> None:
    assert extract(parse(TEXTS)) == [
        Unit("Hello", "hello"),
        Unit('Read <a href="/a.html">more</a>.', "more"),
        Unit("Bye", "bye"),
    ]
    assert align(parse(TEXTS), parse(TEXTS_DE)) == TEXTS_PAIRS


def align_keyed_changed_markup_test() -> None:
    changed = TEXTS_DE.replace(b"<a href", b"<strong>!</strong><a href")
    assert isinstance(align(parse(TEXTS), parse(changed)), str)


def render_keyed_test() -> None:
    page = render(parse(TEXTS), TEXTS_PAIRS)
    assert [e.get("id") for e in page.iterfind("text")] == ["hello", "more"]
    assert page.findtext("text[@id='hello']") == "Hallo"
    assert page.xpath("comment()")


def render_keyed_changed_markup_test() -> None:
    pairs = {**TEXTS_PAIRS, Unit("Bye", "bye"): "<strong>Tschüss</strong>"}
    with pytest.raises(ValueError, match="children"):
        render(parse(TEXTS), pairs)


def parse_file_test(tmp_path: Path) -> None:
    path = tmp_path / "page.en.xhtml"
    path.write_bytes(MASTER)
    assert etree.tostring(parse(path)) == etree.tostring(parse(MASTER))
    assert version(parse(b"<html/>")) == 0


def extract_test() -> None:
    units = extract(parse(MASTER))
    assert units[0] == Unit("Hello")
    assert units[-1] == TRANSLATOR_UNIT


def render_malformed_test() -> None:
    with pytest.raises(ValueError, match="Not well-formed"):
        render(parse(MASTER), {**PAIRS, Unit("Hello"): "Hallo <b>"})


def misalignment_test() -> None:
    localized = GERMAN.replace(b"<ul>", b"<ol>").replace(b"</ul>", b"</ol>")
    assert "ul" in str(misalignment(parse(MASTER), parse(localized)))
    assert misalignment(parse(MASTER), parse(GERMAN)) is None


@pytest.mark.parametrize(
    ("ours", "theirs", "same"),
    [
        ('A <a href="/a.html">b</a>', 'C <a href="/c.html">d</a>', True),
        ("A b", "A <b>b</b>", False),
        ("Tom & Jerry", "Tom and Jerry", True),
    ],
)
def same_markup_test(ours: str, theirs: str, *, same: bool) -> None:
    assert same_markup(ours, theirs) is same
