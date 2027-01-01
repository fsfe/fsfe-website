# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
import shutil
from typing import TYPE_CHECKING

from fsfe_website_build.build import build
from fsfe_website_build.lib.misc import run_command

if TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from pytest_mock import MockFixture


def no_rebuild_twice_test(
    mocker: MockFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Build a copy, as --full runs git clean, which would delete untracked files.
    clone = ["git", "clone", "--quiet", "--shared", "--no-checkout"]
    run_command([*clone, ".", str(tmp_path)])
    shutil.copytree(
        ".",
        tmp_path,
        symlinks=True,
        ignore=shutil.ignore_patterns(".git", ".venv", "output"),
        dirs_exist_ok=True,
    )
    monkeypatch.chdir(tmp_path)
    run_command(["git", "add", "--all"])
    cli_args = ["--languages", "en", "--log-level", "CRITICAL"]
    # first, run a full build
    build([*cli_args, "--full"])

    # replace update_if_changed with
    # mocked one that exceptions if the file would be changed
    def fail_if_update(path: Path, content: str) -> None:
        if not path.exists() or path.read_text() != content:
            raise AssertionError(
                f"File {path} would have been updated on incremental build."
            )

    mocker.patch(
        "fsfe_website_build.lib.misc.update_if_changed", side_effect=fail_if_update
    )
    # now, run a normal build
    build(cli_args)
