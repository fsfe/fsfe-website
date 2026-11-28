# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Check that the translation sync can publish the passed PO files' strings."""

import logging
from typing import TYPE_CHECKING

from fsfe_website_build.lib.translation_files import TRANSLATIONS, find_publish_error

if TYPE_CHECKING:
    import multiprocessing.pool
    from pathlib import Path

logger = logging.getLogger(__name__)

CRITICAL = True
ALLOWED_EXTENSIONS = {".po"}


def check(files: list[Path], pool: multiprocessing.pool.Pool) -> tuple[bool, str]:  # noqa: ARG001
    """Check for translated strings the sync would refuse to publish."""
    failed_files = [
        f"{file} has strings the website can't publish:\n{error}"
        for file in files
        if file.is_relative_to(TRANSLATIONS) and (error := find_publish_error(file))
    ]
    return len(failed_files) == 0, (
        "\n".join(failed_files)
        + "\nFix these strings in Weblate. docs/translating.md says what they may hold."
    )
