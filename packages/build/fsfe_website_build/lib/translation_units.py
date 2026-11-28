# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Split a page into translatable strings, and rebuild it from their translations.

A translation is the master's tree with only its text and some attributes, such as
links, changed. So a string is the inner markup of each element holding text
directly, plus the translatable attributes outside those elements. Nothing else is
ever taken from a translation.

A keyed file, such as global/data/texts/texts.en.xml, is a list of strings named by
id instead. Its translations hold any subset of them, in any order, as the build
falls back to the master for each missing one.
"""

import copy
import re
from collections import Counter
from dataclasses import dataclass
from html import unescape
from html.entities import html5
from typing import TYPE_CHECKING
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

from lxml import etree

from fsfe_website_build.lib.checks import compare_elements
from fsfe_website_build.lib.translation_structure import STRUCTURE_WHITELIST

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

TRANSLATOR = "translator"
# Must match the element gettext.xsl looks strings up in.
KEYED = "text"
EMAIL = "email"
UNTRANSLATED_ELEMENTS = {"version", "followup", "script", "style", EMAIL, TRANSLATOR}
# Must stay the master's, text and all, wherever they are: email-obfuscate.xsl
# outputs <email> unescaped, and the others run in the browser.
_KEPT_ELEMENTS = (EMAIL, "script", "style")
_ATTRIBUTE_XPATHS = {xpath for xpath in STRUCTURE_WHITELIST if "/@" in xpath}
_ATTRIBUTES = " | ".join(sorted(_ATTRIBUTE_XPATHS))
# Of the attributes translations may change, those holding text rather than a value
# such as a link.
_TEXT_ATTRIBUTES = {"alt", "aria-label", "label", "placeholder", "title", "value"}
# Only attributes: a whitelisted element is skipped whole, hiding markup a PO file
# adds. The credit is checked by _credit_errors instead.
_RENDER_WHITELIST = {*_ATTRIBUTE_XPATHS, f"/*/{TRANSLATOR}"}
_LINKS = "//@href | //@src"
# Attributes are often swept across a master and its translations with only the
# master's version bumped. Older masters predate <translator>, which was added
# without a version bump.
_ALIGN_WHITELIST = frozenset({"//*/@*", f"/*/{TRANSLATOR}"})


@dataclass(frozen=True)
class Unit:
    """One translatable string of a page.

    A value attribute, such as a link, is a string too, so that a translation can
    point at a localised page or image.
    """

    msgid: str
    msgctxt: str | None = None

    @property
    def is_value(self) -> bool:
        """Return whether the unit is a value attribute rather than text."""
        return (self.msgctxt or "").startswith("@")


TRANSLATOR_UNIT = Unit("Your name", TRANSLATOR)

_PARSER = etree.XMLParser(resolve_entities=False)
_WHITESPACE = " \t\r\n"
# XML's whitespace only: \s would also take in no-break spaces.
_SPACES = re.compile(f"[{_WHITESPACE}]+")
# HTML's named entities, such as &nbsp;, which Weblate accepts but XML lacks. The
# website writes their characters instead.
_ENTITY = re.compile(r"&([A-Za-z][A-Za-z0-9]*);")


def parse(source: Path | bytes) -> etree._Element:
    """Parse a page the way this module expects it.

    Comments and processing instructions are kept for rendering, but are no strings.
    """
    if isinstance(source, bytes):
        return etree.fromstring(source, _PARSER)
    return etree.parse(source, _PARSER).getroot()


def _bare(elem: etree._Element) -> etree._Element:
    """Return a copy of the element without comments and processing instructions."""
    bare = copy.deepcopy(elem)
    etree.strip_elements(
        bare, etree.Comment, etree.ProcessingInstruction, with_tail=False
    )
    return bare


def version(page: etree._Element) -> int:
    """Return the page's version, 0 if it has none."""
    return int(page.findtext("version") or 0)


def _has_text(elem: etree._Element) -> bool:
    # A no-break space alone, as in an empty table cell, is not a string.
    return bool((elem.text or "").strip()) or any(
        (child.tail or "").strip() for child in elem
    )


def _is_unit(elem: etree._Element) -> bool:
    # A link that is all of its parent goes with the parent, to keep its href.
    return _has_text(elem) or (
        len(elem) == 1 and elem[0].tag == "a" and _has_text(elem[0])
    )


def _slots(root: etree._Element) -> Iterator[tuple[etree._Element, str | None]]:
    """Yield (element, attribute) for each string, attribute None for inner markup."""
    attributes = {(a.getparent(), a.attrname) for a in root.xpath(_ATTRIBUTES)}

    def walk(elem: etree._Element) -> Iterator[tuple[etree._Element, str | None]]:
        for name, value in elem.attrib.items():
            if value.strip(_WHITESPACE) and (elem, name) in attributes:
                yield elem, name
        if _is_unit(elem):
            yield elem, None
            return
        for child in elem.iterchildren(etree.Element):
            if child.tag not in UNTRANSLATED_ELEMENTS:
                yield from walk(child)

    return walk(root)


def _collapse(text: str | None) -> str | None:
    return text and _SPACES.sub(" ", text)


def _normalise(text: str) -> str:
    return _SPACES.sub(" ", text).strip(_WHITESPACE)


def _inner(elem: etree._Element) -> str:
    """Return the element's inner markup, verbatim if it is or holds a <pre>."""
    fragment = _bare(elem)
    verbatim = bool(elem.xpath("ancestor-or-self::pre | .//pre"))
    if not verbatim:
        for node in fragment.iter():
            node.text, node.tail = _collapse(node.text), _collapse(node.tail)
    markup = escape(fragment.text or "") + "".join(
        etree.tostring(child, encoding="unicode", with_tail=True) for child in fragment
    )
    return markup if verbatim else markup.strip(_WHITESPACE)


def _get(elem: etree._Element, attribute: str | None) -> str:
    if attribute is None:
        return _inner(elem)
    return _normalise(elem.get(attribute, ""))


def _credit(translator: etree._Element) -> str:
    """Return the credit's text, without any markup, which the footer would drop."""
    return escape(_normalise(str(translator.xpath("string()"))))


def _characters(markup: str) -> str:
    """Replace each HTML named entity with its character, escaped for XML."""

    def character(match: re.Match[str]) -> str:
        known = html5.get(f"{match[1]};")
        return match[0] if known is None else escape(known)

    return _ENTITY.sub(character, markup)


def _set(elem: etree._Element, attribute: str | None, value: str) -> None:
    if attribute is not None:
        text = attribute in _TEXT_ATTRIBUTES
        elem.set(attribute, unescape(value) if text else value)
        return
    try:
        fragment = etree.fromstring(f"<_>{_characters(value)}</_>", _PARSER)
    except etree.XMLSyntaxError as error:
        message = f"Not well-formed: {value!r}"
        raise ValueError(message) from error
    if fragment.xpath("//comment() | //processing-instruction()"):
        message = f"Comments and processing instructions aren't allowed: {value!r}"
        raise ValueError(message)
    elem.text = fragment.text
    elem[:] = list(fragment)


def _markup(string: str) -> etree._Element:
    try:
        return etree.fromstring(f"<_>{string}</_>", _PARSER)
    except etree.XMLSyntaxError:
        # A text attribute's string is unescaped, so an "&" in it is no markup.
        plain = etree.Element("_")
        plain.text = string
        return plain


def same_markup(ours: str, theirs: str) -> bool:
    """Return whether two strings have the same markup, attribute values aside."""
    return not compare_elements(_markup(ours), _markup(theirs), {"//*/@*"})


def _units(
    root: etree._Element,
) -> Iterator[tuple[Unit, etree._Element, str | None]]:
    """Yield each string's unit and slot.

    A value attribute's context is "@" and its name, and a repeated string is told
    apart by a count.
    """
    seen: Counter[tuple[str | None, str]] = Counter()
    for elem, attribute in _slots(root):
        msgid = _get(elem, attribute)
        is_value = attribute is not None and attribute not in _TEXT_ATTRIBUTES
        context = f"@{attribute}" if is_value else None
        seen[context, msgid] += 1
        if (count := seen[context, msgid]) > 1:
            context = f"{context} {count}" if context else str(count)
        yield Unit(msgid, context), elem, attribute


def _text_paths(root: etree._Element) -> set[str]:
    tree = root.getroottree()
    return {tree.getpath(elem) for elem, attribute in _slots(root) if not attribute}


def is_keyed(root: etree._Element) -> bool:
    """Return whether the file is a list of strings named by id, not a page.

    A page that holds texts for its XSL beside its body still counts as a
    page: the file counts as keyed only when it holds nothing but texts and
    a version.
    """
    children = {child.tag for child in root.iterchildren(etree.Element)}
    return KEYED in children and children <= {KEYED, "version"}


def _keyed(root: etree._Element) -> list[tuple[Unit, etree._Element]]:
    """Return each string of a keyed file, its id as its context."""
    return [(Unit(_inner(e), e.get("id")), e) for e in root.iterfind(f"{KEYED}[@id]")]


def _find_key(root: etree._Element, key: str) -> etree._Element | None:
    found = root.xpath(f"{KEYED}[@id=$key]", key=key)
    return found[0] if found else None


def extract(master: etree._Element) -> list[Unit]:
    """Return the master's strings in document order."""
    if is_keyed(master):
        return [unit for unit, _ in _keyed(master)]
    units = [unit for unit, _, _ in _units(master)]
    if master.find(TRANSLATOR) is not None:
        units.append(TRANSLATOR_UNIT)
    return units


def misalignment(
    master: etree._Element,
    localized: etree._Element,
    ignored: Iterable[str] = _ALIGN_WHITELIST,
) -> str | None:
    """Return why the translation doesn't line up with the master, or None if it does.

    A keyed file's strings are paired by id, and each must line up on its own.
    By default every attribute is ignored, as a page the sync publishes takes
    its attributes from the master. The structure check ignores fewer parts,
    as the website publishes a hand-written page with its own attributes.
    """
    if is_keyed(master):
        pairs = _align_keyed(master, localized, ignored)
        return pairs if isinstance(pairs, str) else None
    if errors := compare_elements(_bare(master), _bare(localized), ignored):
        return errors[0]
    if extra := _text_paths(localized) - _text_paths(master):
        return f"Text where the master has none: {min(extra)}"
    return None


def align(master: etree._Element, localized: etree._Element) -> dict[Unit, str] | str:
    """Pair each master string with its translation, or return why they don't line up.

    Strings the translation leaves empty are left out, as untranslated.
    """
    if is_keyed(master):
        return _align_keyed(master, localized, _ALIGN_WHITELIST)
    if reason := misalignment(master, localized):
        return reason
    tree = master.getroottree()
    pairs: dict[Unit, str] = {}
    for unit, elem, attribute in _units(master):
        if value := _get(localized.xpath(tree.getpath(elem))[0], attribute):
            pairs[unit] = value
    translator = localized.find(TRANSLATOR)
    if translator is not None and (name := _credit(translator)):
        pairs[TRANSLATOR_UNIT] = name
    return pairs


def _align_keyed(
    master: etree._Element, localized: etree._Element, ignored: Iterable[str]
) -> dict[Unit, str] | str:
    pairs: dict[Unit, str] = {}
    for unit, ours in _keyed(master):
        theirs = _find_key(localized, ours.get("id", ""))
        if theirs is None or not (value := _inner(theirs)):
            continue
        if errors := compare_elements(_bare(ours), _bare(theirs), ignored):
            return f"<{KEYED} id={ours.get('id')!r}>: {errors[0]}"
        pairs[unit] = value
    return pairs


def _is_safe(link: etree._ElementUnicodeResult) -> bool:
    """Return whether a link is safe to publish.

    A safe link is relative, on fsfe.org, or an outside page. Only an href may
    point outside, and never with a scheme that may run code.
    """
    # Browsers read a backslash as a slash, so "\\host" is "//host" and
    # "https://evil\@fsfe.org" goes to evil.
    try:
        url = urlsplit(link.replace("\\", "/"))
    except ValueError:  # Such as an unclosed IPv6 host, "https://[::1".
        return False
    host = url.hostname or ""
    relative = not url.scheme and not url.netloc
    on_fsfe = url.scheme in {"", "http", "https"} and (
        host == "fsfe.org" or host.endswith(".fsfe.org")
    )
    outside_page = link.attrname == "href" and url.scheme in {"http", "https", "mailto"}
    return relative or on_fsfe or outside_page


def _link_errors(master: etree._Element, page: etree._Element) -> list[str]:
    """Return an error for each unsafe link; the master's own links are trusted."""
    trusted = set(master.xpath(_LINKS))
    return [
        f"Unsafe link: {link!r}"
        for link in page.xpath(_LINKS)
        if link not in trusted and not _is_safe(link)
    ]


def _credit_errors(page: etree._Element) -> list[str]:
    """Return an error for any markup in the credit, which the footer prints as text."""
    return [
        f"Only text is allowed in <{TRANSLATOR}>: {etree.tostring(translator)!r}"
        for translator in page.iterfind(TRANSLATOR)
        if len(translator)
    ]


def _kept_errors(master: etree._Element, page: etree._Element) -> list[str]:
    """Return an error for each kept element that isn't the master's, text and all."""
    return [
        f"<{tag}> must stay as in the master: {etree.tostring(theirs)!r}"
        for tag in _KEPT_ELEMENTS
        for ours, theirs in zip(master.iter(tag), page.iter(tag), strict=False)
        if etree.tostring(ours, with_tail=False)
        != etree.tostring(theirs, with_tail=False)
    ]


def render(master: etree._Element, translations: dict[Unit, str]) -> etree._Element:
    """Return the master with every string replaced by its translation.

    A keyed file drops the strings it has no translation for. Raises KeyError for
    a page's missing translation, and ValueError if a translation is not
    well-formed, changes the structure or adds an unsafe link.
    """
    page = copy.deepcopy(master.getroottree()).getroot()
    fill = _fill_keyed if is_keyed(master) else _fill_page
    if errors := [*fill(master, page, translations), *_link_errors(master, page)]:
        raise ValueError("\n".join(errors))
    return page


def _fill_page(
    master: etree._Element, page: etree._Element, translations: dict[Unit, str]
) -> list[str]:
    """Translate the page in place, returning what it breaks."""
    for unit, elem, attribute in list(_units(page)):
        _set(elem, attribute, translations[unit])
    if (translator := page.find(TRANSLATOR)) is not None:
        _set(translator, None, translations[TRANSLATOR_UNIT])
    return [
        *compare_elements(_bare(master), _bare(page), _RENDER_WHITELIST),
        *_credit_errors(page),
        *_kept_errors(master, page),
    ]


def _fill_keyed(
    master: etree._Element, page: etree._Element, translations: dict[Unit, str]
) -> list[str]:
    """Translate the keyed file in place, returning what it breaks."""
    errors: list[str] = []
    for (unit, elem), (_, ours) in zip(_keyed(page), _keyed(master), strict=True):
        if unit not in translations:
            page.remove(elem)
            continue
        _set(elem, None, translations[unit])
        errors += compare_elements(_bare(ours), _bare(elem), _RENDER_WHITELIST)
        errors += _kept_errors(ours, elem)
    return errors
