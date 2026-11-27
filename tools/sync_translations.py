#!/usr/bin/env python3

# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Sync the website's translations with their PO files in translations/, for Weblate.

It compares each page and PO file with the last sync commit, and reads only the
working tree, so changes still in an unmerged Weblate pull request aren't seen.
"""

import argparse
import logging
import shutil
import sys

from fsfe_website_build.lib.translation_files import (
    BrokenFilesError,
    commit_sync,
    sync_all_translations,
)

logger = logging.getLogger(__name__)


def main() -> None:
    """Parse arguments and sync."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--commit", action="store_true", help="commit what it wrote")
    args = parser.parse_args()
    if not shutil.which("msgmerge"):
        parser.error("msgmerge not found: install gettext")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        pages, warnings = sync_all_translations()
    except BrokenFilesError as error:
        sys.exit(f"Fix these files, then sync again:\n{error}")
    for warning in warnings:
        logger.warning(warning)
    logger.info("Wrote %d pages, with %d warnings", len(pages), len(warnings))
    if args.commit:
        commit_sync(pages)


if __name__ == "__main__":
    main()
