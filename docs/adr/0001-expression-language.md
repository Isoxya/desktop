# ADR 0001: Safe expression language

Status: accepted

## Context

Conditions and math were limited to one comparison or one of `+`, `-`, `*`.
Extending them with `eval` would make project files execute arbitrary Python
and would not be portable or testable.

## Decision

WebStudio parses a small grammar itself:

```text
expression   := or
or           := and (("or" | "||") and)*
and          := not (("and" | "&&") not)*
not          := ("not" | "!")? comparison
comparison   := additive (("==" | "!=" | ">" | "<" | ">=" | "<=" |
                           "contains" | "startsWith" | "endsWith" |
                           "matches" | "in") additive)?
additive     := multiplicative (("+" | "-") multiplicative)*
multiplicative := unary (("*" | "/" | "%") unary)*
unary        := ("+" | "-")? primary
primary      := literal | reference | function | "(" expression ")"
literal      := number | string | true | false | null
reference    := "@" path
function     := name "(" arguments? ")"
```

Coercion follows the old conditions: strings are trimmed, numeric strings
compare as numbers, and `"true"`/`"false"` compare as booleans. `+` joins when
either side is not a number. `-`, `/`, and `%` require numbers. `and` and `or`
short-circuit and return booleans. `and`/`or`/`not` keywords are
case-insensitive; comparison words are case-insensitive.

The initial functions are `len`, `lower`, `upper`, `trim`, `int`, `float`,
`str`, `bool`, `contains`, `startsWith`, `endsWith`, `matches`, `json`, and
`now`.

Old conditions and math first try the new parser. If the text is not valid in
the new grammar, the original implementation handles it, so legacy
multi-word comparisons keep working.

## Consequences

- No `eval`/`exec` and no Python syntax in expressions.
- Errors carry a character position and a caret line.
- New syntax is documented and testable without a browser.
