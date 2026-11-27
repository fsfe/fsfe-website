# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Store the xpaths that may legitimately differ between language variants.

Used by the xml structure check and the translation sync.
"""

STRUCTURE_WHITELIST = {
    "//a/@href",  # we often link to different languages
    "//*/@alt",  # alt text for a variety of elements
    "//a/@title",  # link titles can be translated
    "//discussion/@href",  # Mastodon links can be in different langs
    "//input[@name='language']",  # Input language types
    "//input[@name='language']/@value",  # the form's language, a string in PO files
    "//label[@for='address']",  # some input labels that need translating
    "//label[@for='email']",
    "//label[@for='name']",
    "//label[@for='phone']",
    "//label[@for='zip']",
    "//input/@placeholder",
    "//input[@type='submit' or @type='button']/@value",  # button labels
    "//*/@aria-label",
    "//img/@src",  # some images are localized, e.g. softwaremodels.de.png
    "//img/@title",  # image titles can be translated
    "//source/@src",  # videos can have different links
    "//track/@label",  # Language label, used in some track elements
    "//track/@srclang",  # Languages, used in some track elements
}
