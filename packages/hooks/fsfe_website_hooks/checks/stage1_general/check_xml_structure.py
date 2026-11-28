# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Check that the passed files match xml structure across languages."""

import logging
import re
from collections import defaultdict
from typing import TYPE_CHECKING

from fsfe_website_build.lib.misc import (
    get_basepath,
    get_version,
)
from fsfe_website_build.lib.translation_structure import STRUCTURE_WHITELIST
from fsfe_website_build.lib.translation_units import find_misalignments, parse_page

if TYPE_CHECKING:
    import multiprocessing.pool
    from pathlib import Path

logger = logging.getLogger(__name__)

CRITICAL = True
ALLOWED_EXTENSIONS = {".xhtml", ".xml"}


def _job(master: Path, other: Path) -> str | None:
    """Return a result string for starmap."""
    try:
        if get_version(master) != get_version(other):
            return None
        # The translation sync's own check, so CI catches what it can't sync.
        errs = find_misalignments(
            parse_page(master), parse_page(other), STRUCTURE_WHITELIST
        )
    except Exception as e:
        return f"Exception occurred comparing {master} and {other}: ERROR {e}"
    return (
        f"There were differences between {master} and {other}:\n{'\n'.join(errs)}"
        if errs
        else None
    )


def check(files: list[Path], pool: multiprocessing.pool.Pool) -> tuple[bool, str]:
    """Check for xml structure differences."""
    groups: defaultdict[tuple[Path, str], list[Path]] = defaultdict(list)
    forbidden_fileregex = re.compile(r"^fsfe\.org/news/([0-9]{4}|nl)/.*")
    for file in [file for file in files if not forbidden_fileregex.match(str(file))]:
        path = file.resolve()
        groups[(get_basepath(path), path.suffix)].append(path)

    tasks: list[tuple[Path, Path]] = []
    for path_data, paths in groups.items():
        basepath, suffix = path_data
        if (master := basepath.parent / f"{basepath.name}.en{suffix}").exists():
            translations = (
                basepath.parent.glob(f"{basepath.name}.??{suffix}")
                if master in paths
                else paths
            )
            tasks.extend((master, path) for path in translations if path != master)
        else:
            logger.warning(
                "No english translation of %s with suffix %s exists - skipping",
                basepath,
                suffix,
            )

    filtered_results = [
        result for result in pool.starmap(_job, tasks) if result is not None
    ]
    return len(filtered_results) == 0, "\n".join(filtered_results)
