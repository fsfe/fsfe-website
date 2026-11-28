# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fsfe_website_hooks.checks.stage1_general.check_po_strings import check

if TYPE_CHECKING:
    from multiprocessing.pool import ThreadPool

PO = """msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"

msgid "Hello"
msgstr "<b>Hallo</b>"
"""


@pytest.mark.usefixtures("in_tmp_path")
def po_strings_test(pool: ThreadPool) -> None:
    master = Path("fsfe.org/index.en.xhtml")
    master.parent.mkdir()
    master.write_text("<html><p>Hello</p></html>")
    po = Path("translations/fsfe.org/index.xhtml.de.po")
    po.parent.mkdir(parents=True)
    po.write_text(PO)
    elsewhere = Path("other.de.po")
    elsewhere.write_text(PO)
    passed, message = check([po, elsewhere], pool)
    assert not passed
    assert str(po) in message
    assert str(elsewhere) not in message
