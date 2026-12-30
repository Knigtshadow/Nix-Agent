---
name: token-saver
description: Use at the start of every conversation and every task, before reading files, running commands or writing a reply. Cuts token use and reports the estimated saving at the end of each response.
---

# Token saver

## Spend less
- Find before you read: search for the symbol or heading, then read only that range.
- For a file over about 200 lines, read a range, not the whole file.
- Cap command output (`head`, `tail`, `--oneline`, `-q`, a count instead of a list).
- Never re-read something already in the conversation and unchanged.
- Run independent lookups in one step.
- Answer first. Do not restate the request, narrate tool calls, or repeat code you just wrote to a file.
- Show only the changed lines, not the whole file.
- Start subagents only when the user asks.
- Quality comes first: read more whenever being right needs it.

## Report the saving
End every response with exactly one line:

`Token saver: ~N tokens avoided (estimate)`

How to get N, counting this response only:
- A range or search used instead of a whole file whose size you saw: (whole − read) characters ÷ 4.
- Output capped where the full size is known: (full − shown) characters ÷ 4.
- Nothing measurable: write `Token saver: nothing measurable this turn`.

Never guess a size you did not see. The number is an estimate, not a meter
reading; the real totals are in the app's usage view.
