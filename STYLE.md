# Personal style guide

Colors and rules for my personal projects: dashboards, the task tracker, the travel planner and anything else that isn't Avain work. The values live in `tokens.css`.

## Where it applies

- Personal projects use this palette. Avain work uses the Avain brand colors instead.
- Don't force the palette onto a project where it doesn't fit (my CV, for example).
- Copy `tokens.css` into each project rather than linking to a shared file. Theme changes are made one dashboard at a time, never across all of them at once.
- Existing dashboards are not retrofitted when these rules change.

## Themes

- Dashboards follow the system light/dark setting unless a page picks one theme on purpose.
- The film, book and music dashboards are deliberately dark, in a Letterboxd-like style.
- Light mode is warm cream, not white.

## Colors

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `--bg` | `#f5efe2` | `#14181c` | Page background |
| `--card` | `#fffdf7` | `#1e252d` | Cards and tiles |
| `--card-2` | `#ece5d4` | `#2c3440` | Raised elements: pill tracks, placeholders, hover |
| `--card-border` | transparent | `#3a4452` | Border on every card and tile |
| `--text` | `#1e1a13` | `#e6edf3` | Headings and body text |
| `--text-2` | `#5a5446` | `#99aabb` | Secondary text |
| `--text-3` | `#7d7668` | `#667788` | Large text and decoration only |
| `--accent` | `#00913a` | `#00e054` | Green accent for UI |
| `--accent-data` | `#00913a` | `#00a83f` | Green for data marks (light mode uses the same green for both) |
| `--series-2` | `#2a9dd1` | `#2a9dd1` | Second data series |
| `--warning` | `#ff8000` | `#ff8000` | Warnings and things that need attention |

- Light mode uses a single green, `#00913a`: a second, lighter green looked identical in use and fell under 3:1 against the cream.
- Green is the one accent. Blue and yellow are liked, but green stays because it is more unusual.
- Readability: `--text-3` is under 4.5:1 in both themes, so it isn't used for small text. In light mode the green, blue and orange are under 4.5:1 against the cream, so they are fills and data marks there, not small text.

## Cards and tiles

- Every card and tile: `border: 1px solid var(--card-border)`, `border-radius: var(--radius)` (12px).
- No shadows.
- Why: in dark mode, cards without a border are too close in darkness to the page background to tell apart.
