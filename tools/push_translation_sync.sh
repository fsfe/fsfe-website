#!/bin/sh

# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

# Push the translation sync's commit to master, if it made one and it looks
# like the sync's. Run by the push step of .drone.yml. A compromised dependency
# of the sync can then change only translations, not CI config or code.
#
# Usage: push_translation_sync.sh <workspace> <remote>
# <workspace> holds the branch translation-sync, the commit the sync started
# from, and the sync's clone in .sync. GIT_PUSH_USER and GIT_PUSH_TOKEN are the
# credentials for <remote>.
set -eu

workspace=$1
remote=$2
repo=$(mktemp -d)
git() { command git -C "$repo" "$@"; }
refuse() {
	echo "Not pushing the sync commit: $1" >&2
	exit 1
}

# Git never runs in the sync's clone, which may hold planted hooks or config,
# such as url.*.insteadOf, to steal the token. A fetch from it runs no program
# of the clone's: git reads uploadpack.packObjectsHook only from protected
# config, so a fetched repository cannot hook the fetch.
git init --quiet --bare
git fetch --quiet --no-tags "$workspace" +translation-sync:refs/base
git fetch --quiet --no-tags "$workspace/.sync" +translation-sync:refs/sync
git fetch --quiet --no-tags "$remote" +master:refs/master
tip=$(git rev-parse refs/sync)
master=$(git rev-parse refs/master)

if [ "$tip" = "$(git rev-parse refs/base)" ]; then
	echo "The sync committed nothing, so there is nothing to push"
	exit 0
fi
[ "$(git rev-parse "$tip^@")" = "$master" ] ||
	refuse "it isn't a single commit on top of master; did master move?"
# Must match SYNCED_BY in packages/build/fsfe_website_build/lib/translation_sync.py.
[ "$(git log --max-count=1 --format='%(trailers:key=Synced-by,valueonly)' "$tip")" = tools/sync_translations.py ] ||
	refuse "it has no Synced-by: tools/sync_translations.py trailer"
# One path per line: git quotes a path with a newline or other odd
# characters, so it doesn't match.
paths=$(git diff --no-renames --name-only "$master" "$tip" |
	grep -Ev '^translations/.*\.(po|pot)$|\.[a-z]{2}\.(xhtml|xml)$' || true)
[ -z "$paths" ] || refuse "it changes other files: $paths"
# The English pages are the masters, which the sync never writes.
masters=$(git diff --no-renames --name-only "$master" "$tip" |
	grep -E '\.en\.(xhtml|xml)$' || true)
[ -z "$masters" ] || refuse "it changes English pages: $masters"
# The second field is the new mode: 100644 for a plain file, 000000 if deleted.
modes=$(git diff --no-renames --raw "$master" "$tip" |
	awk '$2 != "100644" && $2 != "000000"')
[ -z "$modes" ] || refuse "it adds links or executables: $modes"

# The credential helper hands git the token from the environment, which keeps
# it out of the command line and the remote URL.
git -c credential.helper='!f() { echo username=$GIT_PUSH_USER; echo password=$GIT_PUSH_TOKEN; }; f' \
	push --quiet "$remote" "$tip:refs/heads/master"
