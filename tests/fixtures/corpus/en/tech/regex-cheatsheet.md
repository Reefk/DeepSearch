# Regex cheat sheet

## Character classes

- `\d` a digit, `\w` a letter, digit or underscore, `\s` whitespace.
- `[abc]` one of a, b or c. `[a-z]` a lowercase letter. `[^0-9]` anything but a digit.
- `.` any character except a newline.

## Quantifiers

- `*` zero or more, `+` one or more, `?` zero or one.
- `{3}` exactly three, `{2,5}` between two and five.

## Greedy versus lazy

Quantifiers are greedy by default: they match as much as they can. Adding `?` makes them lazy. On the text `<b>one</b><b>two</b>`, the pattern `<b>.*</b>` matches the whole line, but `<b>.*?</b>` matches only `<b>one</b>`.

## Anchors

- `^` start of the line, `$` end of the line.
- `\b` a word boundary.

## Groups

- `(abc)` a capturing group, `(?:abc)` a group that does not capture.
- Named groups: `(?P<year>\d{4})` in Python, and then `match.group("year")`.

## Lookahead

`foo(?=bar)` matches "foo" only when "bar" follows. `foo(?!bar)` matches "foo" when "bar" does not follow.

## Examples

- An ISO date such as 2025-03-14: `\d{4}-\d{2}-\d{2}`
- An email-like address such as name@example.com: `[\w.+-]+@[\w-]+\.[\w.]+`

Both are only approximations. Real emails and real dates have rules that a short pattern cannot check, for example that month 13 does not exist.
