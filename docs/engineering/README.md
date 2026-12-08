# Engineering docs — editing conventions

## Line endings

All tracked text files use LF. `.editorconfig` and `.gitattributes` declare it,
and `tests/test_line_endings.py` fails CI when a CRLF regression appears.

`docs/engineering/issue-index.csv` is LF too: when editing it by hand with the
Python `csv` module, pass `lineterminator="\n"` (never `"\r\n"`).
