# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

from fsfe_website_build.lib.translation_priorities import PRIORITIES_AND_SEARCHES


def priorities_match_only_masters_test() -> None:
    for searches in PRIORITIES_AND_SEARCHES.values():
        for search in searches:
            assert search.endswith((".en.xhtml", ".en.xml"))
