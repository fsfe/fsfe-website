# Translating with Weblate

The priority pages of the website, and the texts all pages share, can be translated online on [Weblate](https://hosted.weblate.org/projects/fsfe/), one component per page, as well as by editing the `.xx.xhtml` and `texts.xx.xml` files by hand. The [Weblate documentation](https://docs.weblate.org/en/latest/index.html) explains how to use Weblate, and the [translators team page](https://fsfe.org/contribute/translators/) explains how translation at the FSFE is organised. Report problems with a source string to <translators@lists.fsfe.org>. How the setup works on our side is in [weblate.md](./weblate.md).

## How Weblate and the hand-written pages stay in step

Each page has a gettext template, `translations/<site>/<path>/<page>.<ext>.pot`, and a PO file per language, `<page>.<ext>.<lang>.po`, next to it. A job that runs on every change to the website keeps these in step with the hand-written translations in both directions:

- When you edit a `.xx.xhtml` translation by hand, its PO file is rebuilt from it, so Weblate shows your work.
- When a PO file is ready to publish, as below, the job renders it into the `.xx.xhtml` page.
- When both the page and its PO file changed since the last sync, each keeps the strings it changed. If both changed the same string, the hand-written page wins, so coordinate with whoever else is translating the page.

Strings in Weblate are XHTML fragments: keep the markup intact, and write `&amp;` for `&`. Weblate checks this for you. HTML entities such as `&nbsp;` work too, and the website shows their characters. Some tags are the website's own, such as `<email>` and `<image>`; keep them as they are.

A link inside a sentence is part of that sentence's string, so you can point it at the translated version of a page there. Other values a translation may change, such as an image's `src` or a link around an image, are strings of their own. They start as the English page's value, which is right unless your language has its own version of the page or image, so Weblate doesn't report them as unchanged. When the English page changes such a value, its string becomes fuzzy and keeps your old value: check it, and confirm or update it. Images must be relative or on fsfe.org, and links must be relative or use `http`, `https` or `mailto`; the sync enforces these rules, and reviewers check every changed link and image before merging. `<email>` addresses can't be changed through Weblate.

Crediting yourself as the translator is optional.

## Languages

The website supports the 2-letter language codes in `global/languages/`, such as `pt` or `nl`. Weblate refuses to create a file for any other code, so regional variants such as `pt_BR` aren't available, and the sync skips such files with a warning.

## A translation publishes only when it is complete

A page is written from Weblate only once every string in its PO file is translated (100%). Until then the published page stays as it was, either the previous translation or the English fallback. Weblate doesn't write to the website directly either: it pushes your work to a branch, and maintainers review and merge it into master, as [weblate.md](./weblate.md) describes; the next sync picks it up from there.

The shared texts are the exception, as the website shows English for each text a language lacks. A `texts.xx.xml` file is written once none of its strings are fuzzy, without the untranslated ones. Until then, it stays as it was.

## When the English page changes

The page's `<version>` says whether a change matters for translators: editors raise it when translations must follow. So the job treats a change by its version:

| English change                                      | In Weblate                                 | On the website                       |
| --------------------------------------------------- | ------------------------------------------ | ------------------------------------ |
| New version, string changed                         | Fuzzy, showing the old English             | The old translation, marked outdated |
| Same version, text changed, such as a typo fix      | Still translated, with the old translation | Unchanged, up to date                |
| Same version, markup changed, such as an added link | Fuzzy                                      | Unchanged                            |
| An image or link value that was the English one     | Takes the new English value                | The new value                        |

A new string is untranslated. A fuzzy or untranslated string stops the page from updating until you finish it. When the English page only gets a new version, with no string changes, the job brings the translation up to the new version by itself, so it stays up to date without any work from you.

If an editor changes the meaning of the English without a new version, Weblate doesn't show the change. Ask them to raise the version.

A hand-written translation is compared with the English page at its own version. If it lines up only with another version, its strings come in fuzzy, for you to check against the current English.

## Read-only placeholder files

If a hand-written translation doesn't match the structure of its English page, for example because a paragraph is missing or was moved, the job can't split it into strings. The same happens if one of its strings can't be published, for example because it has markup the English doesn't have, such as a misspelt attribute. Its PO file then becomes a placeholder: every string is read-only in Weblate, and its description names the file to fix. If the PO file had translations, it keeps them, so nothing is lost while the page is fixed. The job logs a warning in the `translation-sync` build log on Drone, saying where the page doesn't line up with its master, or why a string can't be published. For the shared texts, this happens when one text's markup differs from the English one, such as an added or missing link.

This often happens when someone edits a hand-written translation without following the English page. It can't be fixed in Weblate. Fix the `.xx.xhtml` file by hand so its structure matches the English page, or bring it up to date with the English page, and the next sync turns it back into a normal PO file.
