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

from fsfe_website_build.lib.translation_files import commit, sync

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
    pages, warnings = sync()
    for warning in warnings:
        logger.warning(warning)
    logger.info("Wrote %d pages, with %d warnings", len(pages), len(warnings))
    if args.commit:
        commit(pages)


if __name__ == "__main__":
    main()
