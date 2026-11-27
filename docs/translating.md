# Translating with Weblate

You can translate the priority pages, and the texts all pages share, on [Weblate](https://hosted.weblate.org/projects/fsfe/). You can also still edit the `.xx.xhtml` and `texts.xx.xml` files by hand. A job keeps both in step. If both changed the same string, the hand-written file wins, so coordinate with others who translate the page.

See the [Weblate documentation](https://docs.weblate.org/en/latest/index.html) for how to use Weblate, and the [translators team page](https://fsfe.org/contribute/translators/) for how we work. Report a problem with an English string to <translators@lists.fsfe.org>. Maintainers should read [weblate.md](./weblate.md).

## Writing a translation

- Keep the markup as it is, including the website's own tags, such as `<email>` and `<image>`. Write `&amp;` for `&`.
- You can point a link or image at a version in your language. Links must be relative or use `http`, `https` or `mailto`. Images must be relative or on fsfe.org.
- Your name as the translator is optional.
- Only the 2-letter languages in `global/languages/` are available, so `pt` but not `pt_BR`.

## When a translation is published

A page is published once all its strings are translated, a maintainer has merged them, and the job has run. Until then, the website keeps the old translation, or shows English.

The shared texts are published once none of their strings are fuzzy. The website shows English for each missing one.

## When the English page changes

Editors raise the page's `<version>` when translations must follow. If the meaning changed but the version didn't, ask them to raise it.

| English change                                 | In Weblate                     | On the website                       |
| ---------------------------------------------- | ------------------------------ | ------------------------------------ |
| New version, string changed                    | Fuzzy, showing the old English | The old translation, marked outdated |
| Same version, text changed, such as a typo fix | Still translated               | Unchanged                            |
| Same version, markup changed                   | Fuzzy                          | Unchanged                            |
| Link or image changed, and you kept the old    | Takes the new one              | The new one                          |
| Link or image changed, and you have your own   | Fuzzy, keeping yours           | Unchanged                            |

Check each fuzzy string, then confirm or update it.

## Read-only placeholder files

If all strings of a page are read-only, its hand-written translation doesn't match the structure of the English page. For example, a paragraph is missing, or a tag differs. The description of each string names the file, and the `translation-sync` build log on Drone says what differs.

Fix that file by hand so its structure matches the English page. The next run of the job opens the strings again, with their translations kept.
