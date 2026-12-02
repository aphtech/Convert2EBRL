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
