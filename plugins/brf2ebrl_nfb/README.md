# brf2ebrl-nfb

brf2ebrl plugin for the NFB *Braille Monitor* newsletter. It converts the newsletter's compact BRF
layout to eBraille: no blank lines, article separator lines, bylines, photo captions, transcripts and
a TOC that links to the articles.

It reuses the BANA plugin's page and transcriber's note detectors. See
[nfb_plugin_newsletter_plan.md](../../nfb_plugin_newsletter_plan.md) for the design.

Use it from the CLI with `uv run --all-packages brf2ebrl --parser NFB -o out.ebrl bm*.brf`, or pick
"Convert NFB Braille Monitor BRF to eBraille" in the GUI's Converter box.

## Converting the print HTML instead of the BRFs

The plugin can also convert the issue's print HTML ("Complete Braille Monitor ....htm") on its own,
without any BRF. Choose only that file: in the GUI, pick "Print HTML" in the file dialog's type list;
on the CLI, give it as the only input:

    uv run --all-packages brf2ebrl --parser NFB -o out.ebrl "Complete Braille Monitor October 2026.htm"

The print's structure gives the formatting, and liblouis translates the text to contracted (grade 2)
UEB. The result uses the same markup and stylesheet as the BRF conversion (title page groups, the
contents linked to the articles, separators, bylines, transcripts, letters, lists and quotations), in
one volume. The print's links are kept, and addresses the print did not link are linked too. Because
there are no braille pages, the contents have no page numbers and the package no page list.

Choosing a folder or the BRFs works as before: the BRFs are converted, and the print HTML next to them
only refines links and headings. A print HTML mixed with BRFs is refused. The code is in
`html_source.py`.

### Words in capitals and names

Two files in `src/brf2ebrl_nfb/data` decide how some words are translated:

- `words.txt` is a list of English words of 3 to 6 letters, from SCOWL (see `words-LICENSE.txt`). A word
  in capitals that is not in it, such as KTAR, is spelled out without contractions. Words said as words
  but not in the list, such as QWERTY, are in `_SAID_AS_WORDS` in `html_source.py`.
- `nfb-names.ctb` holds liblouis rules for names in which the h of ch, gh, sh, th or wh is sounded, so the
  groupsign is not used (UEB 10.11.2), such as Langham.

The issue's title and copyright year are read from the print HTML, and the creator is NFB, unless they are
entered in the Metadata tab. The producer has to be entered there once.
