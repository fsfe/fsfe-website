# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Check that each text of the passed files has its own id."""

import logging
from collections import Counter
from typing import TYPE_CHECKING

from lxml import etree

if TYPE_CHECKING:
    import multiprocessing.pool
    from pathlib import Path

logger = logging.getLogger(__name__)

CRITICAL = True
ALLOWED_EXTENSIONS = {".xml"}


def check(files: list[Path], pool: multiprocessing.pool.Pool) -> tuple[bool, str]:  # noqa: ARG001
    """Check for texts that share an id."""
    failed_files: list[str] = [
        f"{file} has more than one text with id {text_id!r}"
        for file in files
        for text_id, count in Counter(etree.parse(file).xpath("/*/text/@id")).items()
        if count > 1
    ]
    return len(failed_files) == 0, (
        "\n".join(failed_files)
        + "\nThe website outputs every text with the id, so keep only one."
    )
