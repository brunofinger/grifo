# Grifo design system — "Warm Fluent"

A mix of two directions: **Fluent native** (structure, type, Mica, Windows accent) and
**Ink and paper** (warm neutrals, borders instead of shadows, mono for small data).
The palette pops up over any program for a few seconds, so it must feel like part of
Windows while still having a recognizable look.

Source of truth in code: `src/grifo/ui/theme.py`. Change a value there and here together.

## Color

The accent comes from the Windows accent color (Settings → Personalization → Colors) and
follows it live. When Windows gives none (other systems), the fallback is brick red.

| Token          | Light     | Dark      | Use                                         |
| -------------- | --------- | --------- | ------------------------------------------- |
| `bg`           | `#F7F4EE` | `#1E1B18` | Window background ("paper")                 |
| `surface`      | `#FFFDF9` | `#29251F` | Fields, cards, result text                  |
| `hover`        | `#EDE8DF` | `#2E2A24` | Row and button hover                        |
| `border`       | `#DED7CA` | `#3A342D` | Field and card borders, window outline      |
| `divider`      | `#E7E0D2` | `#332E28` | Thin separators (footer)                    |
| `text`         | `#1F1C17` | `#F1ECE4` | Body text ("ink")                           |
| `muted`        | `#6E675B` | `#A89F91` | Descriptions, captions, icons               |
| `danger`       | `#C42B1C` | `#FF99A4` | Error text                                  |
| `accent`       | Windows   | Windows   | Selected row, primary button, check marks   |
| `on_accent`    | computed  | computed  | Text on `accent`: white or ink, best contrast |
| `accent_text`  | computed  | computed  | Links and focus: accent moved toward ink (light) or white (dark) until ≥ 4.5:1 on `bg` |

Fallback accent: `#B3361F`.

## Type

- **Segoe UI Variable** (Windows 11), then Segoe UI. Nothing bundled.
- **Cascadia Mono**, then Consolas, for small data: the character count and shortcut keys.
- Sizes: 13 px body, 12 px captions, 15 px titles (weight 600), 11 px tags.

## Shape and depth

- Radius: window 8 px, controls and rows 4 px, tags 3 px.
- Borders do the work (1 px). The only shadow is the palette's (blur 28, y 6, 24% black).
- Windows 11 (build 22621+): acrylic behind the palette and a dark title bar on Settings
  in dark mode; the palette's own background turns slightly see-through. Elsewhere it is solid.

## Spacing

4 px grid: 4 · 8 · 12 · 16 · 24. Palette padding 12, row padding 8 × 6, section gap 16.

## Motion

- Palette fade-in: `windowOpacity` 0 → 1 in 120 ms, ease-out. Nothing else animates.

## Components

- **Search field**: `surface` fill, 1 px `border`, 2 px bottom line in `accent_text` when focused.
- **Action row**: outline icon (Tabler, MIT) in `muted`, name 13 px, description 12 px `muted`.
  Selected: `accent` fill, all text and icon `on_accent`. "AI" tag: outlined chip.
- **Buttons**: secondary = `surface` + `border`; primary (default button) = `accent` + `on_accent`.
  Link buttons: no border, `accent_text`.
- **Settings sections**: cards (`surface`, 1 px `border`, 8 px radius) with a 600-weight title.
- **Errors**: `danger` text, never color alone (always a sentence).
