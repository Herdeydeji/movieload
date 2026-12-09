# MovieLoad — "Cinematic Obsidian Glass" design system

> **Source of truth for every MovieLoad web surface.**
> Generated with the Stitch MCP (project `12493634357858923549`, design system
> `assets/22d3ec451eb84864b419305ab72322b7`, v1). Do not drift from these values
> without regenerating the Stitch screens and re-syncing `frontend/src/index.css`.

---

## 1. Brand & style

Quiet luxury and theatrical precision, tailored for cinephiles and collectors.
The interface reads as a private screening room — calm, focused, tactile — where
film artwork commands attention against deep obsidian surfaces.

- **Frosted glassmorphism** — translucent panels (`rgba(255,255,255,0.06)`) with
  `backdrop-filter: blur(24px)`, framed by crisp `1px solid rgba(255,255,255,0.09)`
  hairline borders.
- **Cinematic restraint** — generous negative space, deliberate hierarchy, and a
  restrained champagne-gold accent instead of loud neon chrome.
- **Tactile motion** — cards enter on a spring curve, controls give soft press
  feedback, loading states use a smooth shimmer.

## 2. Colour tokens

| Token | Value | Role |
| --- | --- | --- |
| Canvas | `#0A0A0A` | Obsidian page background (dark) |
| Surface | `#121212` | Elevated panels, modals, dropdowns |
| Surface container | `rgba(255,255,255,0.06)` @ 80% | Primary glass panel fill |
| Hairline | `rgba(255,255,255,0.09)` | 1px panel borders |
| Hairline strong | `rgba(255,255,255,0.16)` | Hover border of a glass card |
| Primary (gold) | `#D6AE63` | Champagne accent, active nav, primary CTA |
| Primary deep | `#BD914A` | Gradient end of the metallic CTA |
| On primary | `#0A0A0A` | Text/icons on gold surfaces |
| Text | `#FFFFFF` | Headings and primary copy |
| Muted text | `#9A9A9A` | Secondary copy, placeholders |
| Gold rule | `rgba(214,174,99,0.35)` | Section dividers |
| Success | `#10B981` | Saved / downloaded |
| Pending | `#F59E0B` | Paused / in progress |
| Failure | `#F43F5E` | Failed transfer |

**Dark mode is strictly neutral.** No blue/indigo/cyan/violet cast anywhere —
those Tailwind ramps collapse to grayscale. Champagne gold and the three
semantic status colours are the only chromatic accents, because they report
truth rather than decorate.

## 3. Typography

- **Plus Jakarta Sans** — all UI copy (body, labels, headings).
- **Playfair Display** — *only* the `MovieLoad` wordmark.
- **Wordmark treatment** — `Movie` in white, `Load` in a champagne-gold metallic
  gradient (`#D6AE63 → #BD914A`), never a flat single colour.

## 4. Layout & spacing

- Desktop-first, fluid container centred on the obsidian canvas, max `1440px`.
- Desktop `≥1024px`: 12-column grid, `24px` gutters, `32px` outer margins;
  poster cards span 2–3 columns (6–4 cards per row).
- Tablet `640–1023px`: 8-column grid, `20px` gutters, `24px` outer margins;
  detail panels stack below media previews.
- Mobile `360–639px`: 4-column grid, `16px` gutters, `16px` outer margins.
- Section bands separated by a `1px` champagne-gold hairline with `40px`
  vertical breathing room above and below.
- App shell: fixed `256px` frosted-glass left rail (desktop), bottom glass
  navigation bar with safe-area padding (mobile), glass top header (mobile).

## 5. Elevation & depth

- **Glass panels** — `background: rgba(255,255,255,0.06)`,
  `backdrop-filter: blur(24px)`, `1px solid rgba(255,255,255,0.09)` hairline.
- **Overlays** — modals and command palettes sit on `#121212` /
  `rgba(18,18,18,0.85)` with `24px` blur and
  `0 20px 40px -12px rgba(0,0,0,0.65)`.
- **Hover** — glass card border lifts to `rgba(255,255,255,0.16)` and gains a
  champagne outer glow `0 8px 24px -8px rgba(214,174,99,0.18)`.

## 6. Component recipes

| Component | Recipe |
| --- | --- |
| Primary button | Champagne gradient `#D6AE63 → #BD914A`, `#0A0A0A` bold text, `14px` radius, press `scale(0.97)` |
| Secondary / glass button | `rgba(255,255,255,0.06)` fill, `1px solid rgba(255,255,255,0.09)` border, `#FFFFFF` text, `14px` radius |
| Chips & badges | Compact pills, `11px` uppercase labels; muted glass or semantic tints |
| Input / search | `16px` radius glass container, `24px` blur, `#9A9A9A` placeholder, `#D6AE63` focus ring |
| Movie cards | `20–24px` radius glass frame, `2:3` poster, spring entrance, bottom-anchored frosted metadata bar |
| Queue rows | `1px rgba(255,255,255,0.06)` separators, tabular-numeral progress, semantic status dots, `12px` radius actions |
| Checkboxes / radios | `12–16px` tactile controls, `#D6AE63` active fill, `#0A0A0A` checkmark |
| Skeletons | `20px` radius glass placeholders with a diagonal white `4%` shimmer sweep |

## 7. Motion

- Spring curve `cubic-bezier(.2,.9,.25,1.2)` for entrances and press feedback.
- Standard easing `cubic-bezier(.22,.61,.36,1)` for colour/shadow transitions.
- Hover lift `translateY(-4px)` on cards; press `scale(.97)` on controls.
- Ambient aurora behind page headers drifts slowly (≈20s alternate loop).
- Everything collapses to no animation under `prefers-reduced-motion: reduce`.

## 8. Implementation map (React)

The Stitch screens are translated into the app through the shared utility
layer in `frontend/src/index.css`:

| Stitch intent | Class | Used by |
| --- | --- | --- |
| Glass panel | `.ml-glass` | headers, panels, inputs |
| Frosted card | `.ml-card` / `.ml-card-hover` | catalogue cards, episode rows |
| Glass pill | `.ml-chip` / `.ml-chip.ml-chip-active` | genre strip, theme tiles, filters |
| Selected tile | `.ml-tile-active` | theme pickers (gold border + check badge, no fill) |
| Primary CTA | `.ml-gold` | download, load-more, save-all, pin, dismiss |
| Active nav | `.ml-nav-active` | sidebar rows, mobile tab bar |
| Gold section rule | `.ml-rule` | section dividers on every page |
| Aurora wash | `.ml-aurora` | page heroes |
| Oversized heading | `.ml-large-title` | page titles |
| Press feedback | `.ml-press` | buttons |
| Shimmer | `.ml-skeleton` | loading placeholders |
| Frosted row | `.ml-row` | settings + detail rows |
| Gold icon tile | `.ml-icon-tile` | section headers |
| Page transition | `.ml-page-in` | tab switch |
| Staggered reveal | `.ml-stagger` | grid + episode lists |
| Gold glow | `.ml-glow-gold` | active focus states |
| Dark-only glass | `.ml-glass-dark` | cinema player, media modals |
| Glass menu | `.ml-menu` | playback speed / subtitle pickers |
| Modal backdrop | `.ml-overlay` | player + verification overlays |

> **CSS gotcha:** `rgba(var(--token), alpha)` is invalid in Chromium and drops the
> whole declaration. Always write `rgb(var(--token) / alpha)`.

## 9. Stitch screen inventory

Generated from this system; the code implementation is the live version of each.

| Screen | Stitch screen | HTML artefact | Screenshot artefact |
| --- | --- | --- | --- |
| Explore | `projects/12493634357858923549/screens/08b6247e09ad40c593d502cc2b239365` | `files/6585762a3d0746659e09c1b2b6bae6b9` | `files/bdded1ec3b084c7caae1eafb33aa8c8b` |
| Favourites | `projects/12493634357858923549/screens/0e3120bc88fc4c18b213ae9b05093bcd` | `files/9f031fe029a049c38b931b0d459b929f` | `files/ebe0bf6e7d0544ffbc0624e4a0779d76` |
| Movie Details | `projects/12493634357858923549/screens/9f4ba40908654fb7bb4150162f83e302` | `files/de08337e15f841bd9f3f2a976c67aa49` | `files/1a197fc018e24f278655f01e80d45590` |
| Downloads | `projects/12493634357858923549/screens/f88517f1781d49a09470ac361dfd20ee` | `files/53de82b526094cfa83fbd4b93c6bd300` | `files/d4eb25d395d14132bffef8a0cadb94cf` |
| Settings | `projects/12493634357858923549/screens/edce1537635045608941ebb946a8c615` | `files/3f122ebf532249d3ba8ec5a1763e1ee9` | `files/5342cd88eba344d78621e216b035d035` |
| Explore (Mobile) | `projects/12493634357858923549/screens/3de0c3c146a84d04889052b0181c29f0` | `files/b842bde70e75476cb90112fec245d8b9` | `files/cd5e0c49a9144995bde76ecdb4077f71` |
| Favourites (Mobile) | `projects/12493634357858923549/screens/f314f0dce8184b95875d58b176d57dbe` | `files/cf354c503e4d4cf1a3196abb448cffa9` | `files/ab7a7b92036d4fe8b35f35adbc341b36` |

Regenerate with `tools.stitch.generate_screen_from_text` using
`designSystem: "assets/22d3ec451eb84864b419305ab72322b7"`.

### Netflix-inspired refresh (current Explore direction)

Two newer reference screens layer Netflix's *patterns* onto this system — no
red brand, no neon; the champagne accent stays a rare signal:

| Screen | Stitch screen | HTML artefact | Screenshot artefact |
| --- | --- | --- | --- |
| Explore (Netflix-inspired) | `projects/12493634357858923549/screens/f38f9a800caf494a9687aec1c61addb0` | `files/87aa9b145a104ce8918cd37389b8c5fd` | `files/1efdac09c41c4b659226f2983db7768a` |
| Explore (Mobile, Netflix-inspired) | `projects/12493634357858923549/screens/d854fae8c87b493daf9e2ab1ada6366c` | `files/b8a900acf170456aac07f4bbb10441e0` | `files/32d0dcc06c974373a907e851c159a6f8` |

Pattern rules carried into `DiscoveryView.tsx`:
- **Full-bleed billboard** replaces the bordered glass header: edge-to-edge
  poster via `/api/image-proxy`, heavy black gradient scrims, ~42px mobile /
  60px desktop oversized title with tight tracking, minimal meta chips, one
  champagne CTA. A champagne radial fallback keeps it rich before artwork loads.
  On mobile it sits **flush under the 64px header** (`-mt-4` cancels page padding).
  The artwork layer is bottom-masked (`linear-gradient(#000 58%, transparent)`)
  so it dissolves into the page background in dark mode only. The billboard
  surface is obsidian in both themes — the earlier light-mode ivory blend was
  reverted.
  The artwork **follows the active genre** — `catalog[0]`/`newlyAdded[0]` for a
  genre, a ranked pool for "All" — using stacked `.ml-billboard-layer` images.
  **Rotation happens only on "All"**: up to 5 images crossfade every 6s with a
  slow scale push; genre pages render one static image. Rotation pauses when
  the tab is hidden and is disabled under `prefers-reduced-motion`.
- **Rails** use horizontal scroll with a peek of the next card (`pr-[22%]`
  mobile, `pr-[12%]` desktop), gold rank badges, and no divider rules — space
  separates sections, as in Netflix.
- **Compact catalogue grid**: `grid-cols-2 sm:grid-cols-3 md:grid-cols-4
  xl:grid-cols-5`, `aspect-[3/4]` posters on mobile, `line-clamp-2` titles,
  single-line meta. Two short cards per row instead of one tall card.
- **Minimal mobile header**: wordmark + theme toggle only (no status chip).

### Playback compatibility

Some hosts (notably Dramakey) embed a PNG banner as an extra, unmarked video
track. Players can select that still image and appear frozen for the whole
runtime. `prepare_episode` runs a lightweight ffprobe over the ticket URL; when
an extra artwork/video track is found, the relay stream-copies the file through
ffmpeg (`0:v:0` + audio, `-c copy`, Matroska) in memory, validates the result
with ffprobe, then serves it with a matching `.mkv` filename. Clean files pass
through untouched. No server disk writes; one remux at a time bounds memory.

### Mobile device downloads (interaction rule)

Browser-managed downloads (mobile / LAN) never offer a ZIP. Episodes are handed
to the browser **one at a time** in order (`Title - S01E01.mkv`, `...E02.mkv`),
with the remainder visibly queued. The first save needs a tap; after that,
auto-continue is enabled when `navigator.permissions.query` reports
`multiple-downloads: granted`, and the next episodes chain with a size-aware
pause. Denied/unsupported permissions fall back to a **Save Episode N** button
per episode. Pause/cancel/dismiss clear pending chain timers; the server route
`/api/device/zip` remains available but is not exposed in the UI.

### Two-tone refinement (current direction)

Gold was spread across kickers, chips, icons, tiles and CTAs. The refined
system reserves it as a **signal** and introduces a second accent:

| Role | Token | Use |
| --- | --- | --- |
| Primary — Champagne Gold | `--ml-gold` | active nav, primary CTA, rank badge, selected filter, active theme check |
| Secondary — Platinum Silver | `--ml-platinum: 200 208 214`, deep `143 154 165` | meta chips, section icon tiles, info panels, quiet dividers, unselected tiles, decorative icons |

Utilities: `.ml-platinum`, `.ml-platinum-surface`, `.ml-platinum-tile`.
`.ml-icon-tile` and `.ml-rule` now use platinum; gold no longer fills chrome.
Uppercase kickers, hero genre chips and decorative sparkle icons are removed.
Theme controls are real switches (`role="switch"`, sliding knob).

| Screen | Stitch screen |
| --- | --- |
| Explore (two-tone) | `projects/12493634357858923549/screens/8972406d9be44eb18950a3c53f1394bd` |
| Favourites (two-tone) | `projects/12493634357858923549/screens/863531708d7947cc9d891f29752d6b0d` |
| Downloads (two-tone) | `projects/12493634357858923549/screens/50822567516b4f91a72ecb5ef6758c2c` |
| Settings (two-tone) | `projects/12493634357858923549/screens/a7a779010d7b4eafb805e5995982c8ab` |

### Retrieving the artefacts

The Stitch file endpoint is MCP-authenticated, so artefacts are pulled through
the MCP tool rather than over plain HTTP:

```js
await tools["stitch"].download_file({ name: "projects/12493634357858923549/files/6585762a3d0746659e09c1b2b6bae6b9" });
```

`list_screens` currently returns an empty list for this project — resolve a
screen by name with `get_screen` and read `htmlCode.name` / `screenshot.name`
instead.
