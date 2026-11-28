# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
from typing import TYPE_CHECKING

import pytest
from fsfe_website_hooks.checks.stage1_general.check_xml_structure import check

if TYPE_CHECKING:
    from multiprocessing.pool import ThreadPool
    from pathlib import Path

ENGLISH = "<html><version>1</version><p>A</p><div><p>B</p></div></html>"


@pytest.mark.parametrize(
    ("translation", "passed"),
    [
        ("<html><version>1</version><p>C</p><div><p>D</p></div></html>", True),
        ("<html><version>1</version><div>C</div><div><p>D</p></div></html>", False),
        ("<html><version>1</version><p>C</p><div>E <p>D</p></div></html>", False),
        ("<html><version>0</version><div>Hallo</div></html>", True),
        ("<html><version>one</version></html>", False),
    ],
    ids=["same", "different", "misplaced-text", "outdated", "unreadable"],
)
def xml_structure_test(
    tmp_path: Path,
    pool: ThreadPool,
    translation: str,
    passed: bool,
) -> None:
    (tmp_path / "page.en.xhtml").write_text(ENGLISH)
    german = tmp_path / "page.de.xhtml"
    german.write_text(translation)
    assert check([german], pool)[0] is passed


def no_english_skips_test(tmp_path: Path, pool: ThreadPool) -> None:
    german = tmp_path / "page.de.xhtml"
    german.write_text("<html/>")
    assert check([german], pool)[0]


def texts_subset_passes_test(tmp_path: Path, pool: ThreadPool) -> None:
    (tmp_path / "texts.en.xml").write_text(
        "<textset><version>1</version>"
        '<text id="a">A</text><text id="b">B</text></textset>'
    )
    german = tmp_path / "texts.de.xml"
    german.write_text('<textset><version>1</version><text id="b">Be</text></textset>')
    assert check([german], pool)[0]
