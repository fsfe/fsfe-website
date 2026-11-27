# Weblate and the translation sync

We translate the priority pages and the shared texts on [Hosted Weblate](https://hosted.weblate.org/projects/fsfe/). This page is for maintainers. Translators should read [translating.md](./translating.md).

1. `tools/sync_translations.py` splits each English page into strings. It writes them to `translations/` as a template (`.pot`) and a PO file per language.
2. Translators work on the PO files in Weblate, which pushes to the branch `weblate/translation`.
3. A maintainer opens a pull request from that branch, and another maintainer merges it.
4. The sync runs on master and writes the finished translations into the `.xx.xhtml` pages. It also copies hand edits of those pages back into the PO files.

To know which side changed a string, the sync compares with its own last commit, which it finds by the `Synced-by` trailer.

The pages in scope are those in `translation_priorities.py`, except priority 5. Those are the shop's many short item pages, which stay hand-translated.

## The sync job

The `translation-sync` pipeline in `.drone.yml` runs on each push to master and on each Drone cron job. The `sync` step runs the tool without network or secrets. The `push` step holds the credentials, and pushes only a commit that changes nothing but translations.

It needs two Drone secrets, `translation_sync_git_user` and `translation_sync_git_token`, for a git.fsfe.org user who can push to master. After you edit `.drone.yml`, sign it again with `drone sign FSFE/fsfe-website --save`.

To run the sync by hand, use the development shell:

```sh
uv run --locked --package fsfe-website-build tools/sync_translations.py
```

If a page or PO file is malformed, the job fails and commits nothing until someone fixes the file. A commit would become the baseline of the next sync, which could then overwrite a hand edit.

Renaming or moving an English page deletes its PO files, and the sync rebuilds them from the translated pages. Weblate work that isn't in a page yet is lost, so finish and merge it first.

## Reviewing Weblate pull requests

Anyone can translate, and this pull request is the only review. CI checks that the sync can publish each string. Check every changed link and image yourself, as a translation can point them elsewhere.

## Resolving a merge conflict

Weblate stops pushing when master and Weblate changed the same string. Merge its pull requests promptly to avoid this. To resolve it:

1. In the main component's repository maintenance, commit and push.
2. Check out `weblate/translation`, merge master, choose a translation for each conflict, and push.
3. Merge the pull request, then delete the branch `weblate/translation`.
4. In the repository maintenance, reset Weblate to master. Its work is on master by now, so nothing is lost.

## Setting up Weblate

Run the `translation-sync` pipeline once first, so the PO files are on master.

### 1. Remove the pilot components

The pilots `fsfe-website-global-text` and `fsfe-website-what-is-free-software` write the website's files directly, so they conflict with the sync.

1. Lock both, commit and push their work, and merge their pull requests.
2. Delete both components.
3. Delete the branches `weblate/translation/freesoftware` and `weblate/translation/global/text`. Git can't create `weblate/translation` while they exist.

### 2. Create the category

Create a category "Website" with the slug `website` in the `fsfe` project. Set these on the category, and let every component inherit them:

- Translation flags: `xml-text, ignore-safe-html, ignore-inconsistent`. The `safe-html` check rejects the website's own tags, such as `<email>`. The sync does its own safety checks.
- Enforced checks: `xml-tags` and `xml-invalid`.
- Adding new translation: "Create new language file".
- Licence: CC-BY-SA-4.0, as in `REUSE.toml`.

### 3. Create the main component

The shared texts are the main component. It owns the repository, and the page components link to it. Create it in the category:

- Name: `global/data/texts/texts.xml`
- File format: gettext PO file
- File mask: `translations/global/data/texts/texts.xml.*.po`
- Template for new translations: `translations/global/data/texts/texts.xml.pot`
- Branch: `master`
- Push branch: `weblate/translation`. Its credential must not be able to push to master.
- Merge style: "Merge". "Rebase" breaks Weblate's next push after we squash a pull request.
- Allow translation propagation: off, so a translation on one page doesn't replace the one on another.
- Long lines wrapping: "Only wrap lines at newlines", as the sync does. Any other value rewraps every file.
- Source string bug reports: `translators@lists.fsfe.org`

Add a Forgejo webhook for push events on git.fsfe.org, to `https://hosted.weblate.org/hooks/forgejo/`.

### 4. Discover the page components

Install the "Component discovery" add-on once on the main component. It creates a component for each template:

- Regular expression: `translations/(?P<component>.+)\.pot`
- File format: gettext PO file
- Component name: `{{ component }}`
- Monolingual base filename: empty
- Base file for new translations: `translations/{{ component }}.pot`
- File mask: `translations/{{ component }}.*.po`
- Language filter: `^[a-z]{2}$`, as the website has only 2-letter language codes
- Clone add-ons: off
- Remove components for inexistent files: on

The preview must list the main component as existing. If it reports "too many comparisons", Hosted Weblate runs a version older than 2027.1. Wait for the upgrade, as older versions count every file in the repository against every page.

Don't install the "Update PO files to match POT (msgmerge)" add-on. The sync does that merge itself.
