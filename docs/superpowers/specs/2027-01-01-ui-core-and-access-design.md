# Orion UI: core fixes and access

Status: approved 2027-01-01 ("Core plus access", no load-time work).

## Why
The UI looks and moves well, but everyday use breaks in five places (drafts, failed chat opens, Arabic,
long replies, a silent lost connection) and is hard to use by keyboard, by touch and on a phone.

## Approaches
1. **Repair in place (chosen).** Small changes in the existing files. Keeps the look, no build step, low risk.
2. Move the chat view to a UI framework. Solves redraw cost for free, but rewrites working studios and approvals.
3. CSS-only pass. Quick, but leaves lost drafts and the wrong-chat risk.

## Core
| Part | Behaviour |
| --- | --- |
| Drafts | One draft per chat, plus one for a new chat. Text survives a reload; attachments and mentions survive a chat switch. A new chat's draft follows it when it gets its id. A queued message whose chat is no longer in view goes to that chat's draft. Chats with a draft say "Draft" in the sidebar. |
| Opening a chat | Slow: "Opening conversation". Failed: old messages go away and an error with Retry takes their place. |
| Direction | Each paragraph, heading, list, quote and table gets its own direction from its words (majority, or the first word). Code stays left to right. The message box follows what is typed. |
| Streaming | Blocks that can no longer change are kept; only the last ones are drawn again. |
| Connection | A failed request is confirmed by a second check, then a bar says Orion is reconnecting, with Try now. It goes away by itself and the lists reload. |

## Access
| Part | Behaviour |
| --- | --- |
| Menus | Opened by keyboard: focus moves in, arrows, Home, End, Esc. Focus returns to the button. |
| Dialogs | The page behind is inert; focus returns to where it was. |
| Chat rows | Pin and delete also by keyboard, right click or long press, and a visible button on touch. |
| Touch | 40 px controls and 16 px message text on coarse pointers. |
| Contrast | Text at 4.5:1 or better in both themes, the message box hint included. |
| Phone settings | One column: sections in a strip at the top, the page below at full width. |
| Screen readers | A short spoken line when a reply starts, ends or needs an answer. |

## Not in this change
Load time, caching, bundled fonts, renaming chats, searching inside messages, type sizes, the studios.

## Checks
`node tools/test_ui_core.mjs` for direction, streaming and drafts; the rest live at 375 px and 1440 px.
