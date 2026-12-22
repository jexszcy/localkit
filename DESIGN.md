# ToolKits: design system

Source of truth is `src/project_hub/ui/theme.py`; this page explains the choices.

## Shell

- Sidebar (`ui/sidebar.py`): every tool, grouped. 232 px, collapsing to a 62 px icon rail below
  a 1180 px window. Ctrl+K or Alt+Left returns to "All tools".
- Page header (`widgets.project_bar`): title over one summary line, page actions on the right.
  No back button, pills, or small labels above headings.
- Home: search, then grouped two-column rows. The whole row opens the tool.

## Colour

| Role | Value |
|---|---|
| Ink | `#171A33` |
| Secondary text | `#4B5070`, `#5C6184` |
| Surface / sidebar / tonal | `#FFFFFF` / `#F4F5F9` / `#F7F8FB` |
| Hairline / field border | `#E6E8F0` / `#C7CBDC` |
| Primary action (yellow) | `#F5C518` |
| Selection and focus (indigo) | `#4A44D6`, tint `#ECEBFD` |
| Danger / success | `#B42318` on `#FEF0EE` / `#14703F` on `#E8F6EE` |

## Buttons

One shape (8 px radius, 2 px transparent border that turns indigo on focus). Fill shows weight:
`primary` yellow (one per view), default grey, `ghost`, `danger` tinted on a page,
`dangerSolid` only on the final confirmation.

## Type

Segoe UI. Page title 21/700, section 14 to 16/700, body 14, hint 12.

## Rules

- No shadows or gradients. No cards inside cards; a table's own frame is enough.
- Sentence case everywhere.
- Motion only through `ui/motion.py`.
