# Weblate and the translation sync

The priority pages are translated on [hosted.weblate.org](https://hosted.weblate.org/projects/fsfe/), in the FSFE's `fsfe` project, set up like [Ada Zangemann](https://git.fsfe.org/FSFE/ada-zangemann): Weblate pushes to a `weblate/translation` branch, a maintainer opens a pull request from it, and another maintainer reviews and merges it. Hosted Weblate can open these pull requests itself only if its staff add git.fsfe.org to its `GITEA_CREDENTIALS`. Component settings and shared flags live in Weblate's web interface, not in this repository; only the per-string flags below are in the PO files. How translators see this is in [translating.md](./translating.md).

`tools/sync_translations.py` splits each priority page into strings, writes `translations/<site>/<path>/<page>.<ext>.pot` and a `<page>.<ext>.<lang>.po` per language, syncs them both ways with the hand-written `.xx.xhtml` translations, and renders PO files that are ready to publish into pages. It does the same for the shared texts, `global/data/texts/texts.en.xml`, whose strings it pairs by `id`. It leaves out priority 5, the shop's item pages: they are many short pages, so they stay hand-translated. A Drone pipeline runs it on master.

The sync keeps no state of its own. It compares each page and PO file with the last commit that has its `Synced-by` trailer, so it knows which side changed which string since then.

## Weblate setup

Each page is its own component, created by component discovery, and all of them sit in a "Website" category of the `fsfe` project, so the eighty page components don't clutter the project. Their web URLs are `https://hosted.weblate.org/projects/fsfe/website/<component>/`, and in the API a component is `/api/components/fsfe/website%252F<component>/`.

Set up Weblate only after the `translation-sync` pipeline has run once, so the PO files and templates are on master.

The shared texts' component is the main component: it owns the repository, and the page components link to it, sharing its repository, branch and push branch. Create it by hand, with the settings discovery would give it, so discovery sees it as already there:

- Name: `global/data/texts/texts.xml`
- File format: gettext PO file
- File mask: `translations/global/data/texts/texts.xml.*.po`
- Template for new translations: `translations/global/data/texts/texts.xml.pot`

### Replacing the pilot components

The pilot components `fsfe-website-global-text` (flat XML) and `fsfe-website-what-is-free-software` (HTML) write the website's files directly. Flat XML drops the markup inside a text and duplicates the text when it saves it. The HTML format rebuilds each page from the English one and never reads hand-written changes back. Replace them before setting up the components below:

1. Lock both components, so nobody adds work that would be lost.
2. In each component's repository maintenance, commit and push. Merge the pull requests from their branches.
3. Delete both components. Their translations are now in the hand-written files, and the sync builds the PO files from those. Weblate's translation memory keeps them as suggestions.
4. Delete the branches `weblate/translation/freesoftware` and `weblate/translation/global/text` on git.fsfe.org. Git can't hold a branch `weblate/translation` while a branch under `weblate/translation/` exists.

### The category

1. Create a category in the `fsfe` project, named "Website" with slug `website`, from the project's management menu or with `POST /api/categories/` and `{"name": "Website", "slug": "website", "project": "https://hosted.weblate.org/api/projects/fsfe/"}`.
2. Create the main component in it. Do this before installing the discovery add-on: discovered components are created in the main component's category.
3. Set the shared settings on the category, and leave the components inheriting them, so a change there reaches every page component. Discovery copies the main component's settings once, when it creates a component, so make the main component inherit them too:
   - Translation flags: `xml-text, ignore-safe-html, ignore-inconsistent`. `xml-text` turns on the "XML markup" and "XML syntax" checks, which catch broken markup. Weblate's `safe-html` check and its "Unsafe HTML cleanup" fix only know HTML, so they flag and would strip the website's own tags, such as `<email>` and `<image>`; the sync tool enforces the security rules itself, as below. `ignore-safe-html` keeps the check off even if a project-wide flag turns it on. `ignore-inconsistent` turns off the check that asks for the same translation of a sentence on every page, as context matters.
   - Enforced checks: `xml-tags` and `xml-invalid`, so broken markup can't be saved.
   - Adding new translation: "Create new language file".
   - Licence: CC-BY-SA-4.0, as `REUSE.toml` declares for `translations/**`, like the website's content.
   - Language code style: leave "Default based on the file format". No style drops a region, so a 2-letter file name comes from the language filter below, not from the style.

On the main component itself:

- Branch: `master`.
- Push branch: `weblate/translation`, as in Ada Zangemann, with a push URL that can push to it. Give that credential no right to push to master, and protect master on git.fsfe.org, so only a reviewed pull request gets Weblate's work there.
- Merge style: "Merge", for two reasons. Only then does Weblate's merge driver for PO files resolve a conflict string by string; with "Rebase", any change to the same lines conflicts. And we squash pull requests, which with "Rebase" drops Weblate's merged commits from its branch, so Git refuses its next push to `weblate/translation`. The driver rewraps a file it merged at 79 columns, and the next sync unwraps it.
- Allow translation propagation: off. Otherwise a translation saved on one page replaces the translation of the same English sentence on every other page. Discovery copies this setting to the page components.
- Report source string bugs to `translators@lists.fsfe.org`.
- A Forgejo webhook on git.fsfe.org for push events, to `https://hosted.weblate.org/hooks/forgejo/`, so Weblate pulls master after each sync.

### Component discovery

Install the "Component discovery" add-on on the main component three times, once for each regular expression below. They match the templates, so every page gets a component, even one no language has translated yet. Translators then start a language with "Create new language file".

Weblate stops a discovery when the repository's paths times the components it finds exceed 1,000,000. The repository has about 16,000 paths, so one add-on can find about 61 pages. Each regular expression below finds at most 31, which holds until the repository has 32,000 paths. If Weblate reports "too many comparisons", split an add-on's regular expression in two.

The regular expressions, which Weblate anchors at both ends:

1. Activities from 0 to l: `translations/(?P<component>fsfe\.org/activities/[0-9a-l][^/]*/activity\.xml)\.pot`
2. Activities from m to z: `translations/(?P<component>fsfe\.org/activities/[m-z][^/]*/activity\.xml)\.pot`
3. Every other page and the shared texts: `translations/(?P<component>(?!fsfe\.org/activities/[^/]+/activity\.xml).+\.(?:xhtml|xml))\.pot`

The same settings for each add-on:

- File format: gettext PO file
- Customize the component name: `{{ component }}`
- Define the monolingual base filename: empty
- Define the base file for new translations: `translations/{{ component }}.pot`
- Define the file mask: `translations/{{ component }}.*.po`. Setting it makes discovery match the templates, so the regular expression must not have a `language` group.
- Language filter: `^[a-z]{2}$`. The website only has 2-letter language codes, as in `global/languages/`. Discovered components keep this filter, which skips files such as `pt_BR` and stops "Create new language file" from adding them; [translating.md](./translating.md) explains the language rules.
- Clone add-ons from the main component to the newly created ones: off, as the main component has no add-ons the pages need.
- Remove components for inexistent files: on, so a page that leaves the priority list loses its component. It removes only components whose template is gone, so the add-ons leave each other's components alone.

Before saving each add-on, check its preview: the third lists the main component as existing, not as a new component.

Set "Long lines wrapping" to "Only wrap lines at newlines" (`po_line_wrap` 65535) on the main component before installing discovery, which copies it to each page component. This must match the sync tool, which writes with polib's `wrapwidth=0` and `msgmerge --no-wrap`; otherwise every Weblate commit rewraps the files.

Don't install the "Update PO files to match POT (msgmerge)" add-on: the sync tool does the merging, against the master at the version each translation was made from.

Weblate reads gettext flags and comments:

- Every string of a placeholder PO file is `#, read-only`, with a `#.` comment that names the hand-written file to fix. Weblate shows it as the string's description.
- Every value attribute, an `href`, `src` or `srclang` string whose context starts with `@`, is `#, ignore-same`. It starts out as the master's value, so the "Unchanged translation" check would flag them all. The sync re-adds the flag after each msgmerge, which drops it.

A value that is still the master's follows the master when the master changes it. A localised value becomes fuzzy, keeping the old value, and the page stops publishing until a translator confirms or updates it.

## Reviewing Weblate pull requests

The pull request is the only review: the `fsfe` project has Weblate's reviews off, and anyone can translate. So a maintainer other than the one who opened it reviews it. Weblate's checks only compare markup with the source. The sync tool enforces the rest when it renders a page, and CI runs the same checks on each changed PO file, so a pull request fails if it holds a translated string the sync couldn't publish. What a translation may contain is in [translating.md](./translating.md); beyond that, a reviewer checks every changed link and image in the pull request, as localised values can point them elsewhere.

## The sync job

The `translation-sync` pipeline in `.drone.yml` runs on every push to master, so English changes reach Weblate and merged Weblate work reaches the pages at once. It also runs on every Drone cron job for master, such as the nightly rebuild, which retries a run that failed. It never runs for pull requests, as its push step holds a credential that can push to master. The sync's own commit starts one more run, which commits nothing.

In order, it:

1. `sync`: clones the latest master, with the full history the sync needs to find the English page each translation was made from, into a throwaway `.sync`, and runs `uv run --locked --package fsfe-website-build tools/sync_translations.py --commit` there in the pre-commit image, with no network, no secrets and only the clone mounted. So the PyPI code it runs can't change what the push step runs with credentials. It then runs `run-checks` on the files the sync committed, in the same sandbox, so a faulty sync stops before the push.
2. `push`: runs `tools/push_translation_sync.sh`, which pushes the sync commit straight to master from a fresh bare repository. It pushes only a single commit on top of master, with the `Synced-by` trailer, that changes nothing but plain PO files and templates under `translations/` and translated pages, not English ones. A run that committed nothing pushes nothing.

Weblate isn't locked during a run: the sync only reads master, and Weblate only writes its `weblate/translation` branch. So the sync sees Weblate's work only once its pull request is merged, and the merge itself starts that run.

If a run changed a string that an open Weblate pull request also changes, Weblate can't merge master into `weblate/translation`. This happens when a hand-written page and Weblate changed the same string, or when the English changed a string Weblate translated meanwhile. Weblate then raises a merge conflict alert and stops pushing. To resolve it:

1. In the main component's repository maintenance, commit and push, so all of Weblate's work is on `weblate/translation`.
2. Check out `weblate/translation`, merge master, keep the translation you want for each conflicting string, and push.
3. Review and merge the pull request, then delete the branch `weblate/translation`. The reset below drops the commits it holds, so Git would refuse Weblate's next push to it.
4. In the repository maintenance, reset Weblate to master. Its work is on master now, so the reset loses nothing.

Merging Weblate's pull requests promptly, before the next run, avoids conflicts.

Renaming or moving an English page deletes its PO files along with its template, and with them any Weblate work not yet in a page; the next sync rebuilds them from the hand-written pages.

### Running it by hand

Run it from the repository root, inside the development shell, which supplies `msgmerge`:

```sh
uv run --locked --package fsfe-website-build tools/sync_translations.py
```

It writes pages and PO files into the working tree, and logs a warning for each file it skips. Add `--commit` to have it commit what it wrote, marked as a sync commit for the next run.

### Caching

The sync reuses the layers of the pre-commit image the `pre-commit` pipeline builds on the same host, so it normally downloads nothing.

### Secrets

The pipeline needs these Drone secrets, which a Drone admin adds in Drone's web interface:

- `translation_sync_git_user` and `translation_sync_git_token`: a git.fsfe.org user, and its access token, allowed to push to master.

Editing `.drone.yml` invalidates its signature, so re-sign it with `drone sign FSFE/fsfe-website --save` before merging.
