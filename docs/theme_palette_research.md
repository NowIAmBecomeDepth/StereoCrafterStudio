# New Studio themes from colour research

Research and proposals only: nothing in the code changed. Pick the ones you want and they go into
`_EXTRA_THEMES` in `studio/shell.py`, the way The Nile did. A new theme gets the default film grain until
it is tuned in `prototypes/grain_tuner`.

**Swatches:** open [theme_palette_swatches.html](theme_palette_swatches.html) in a browser. It draws each
proposal as a mock Studio section: tab strip, slider, field, muted/faint text, the Start button, and the
status colours. Ink, Nord, Warm Carbon and Frost are drawn beside them for comparison. Look at it on both
screens.

## 1. The roles a theme fills

Themes are `core/ui/theme_manager.THEMES` dicts. `Shell.palette_for_qml` turns each into Theme.qml's roles:

| theme_manager key | Theme.qml role | used for |
|---|---|---|
| `bg` | `bg` | the window's ground, tab strip, status bar |
| `fg` | `fg` | all text. `fgMuted` = 66 % fg over surface, `fgFaint` = 40 % |
| `panel_bg` | `surface` | the sections |
| `entry_bg` | `field` | fields, popups, dropdowns, buttons |
| `panel_trough` | `trough` | empty slider and progress tracks |
| `panel_bar` | `accent` | fills, the selected button, Start |
| `tab_accent` | `accentInk` | the selected stage tab's label (text, so it needs 4.5:1 on `bg`) |
| `section_border` | `outline` | View > Show Section Outlines |
| (derived) | `accentFg` | text on the accent: `#101010` if the accent's luminance > 0.36, else white |

`success` / `warning` / `danger` are fixed per light or dark (`#3fb950 #e3b341 #f85149` on dark themes),
so a new accent must stay clear of them.

## 2. What the research found

Strength ratings: **strong** = replicated, large samples. **moderate** = one solid study or a consistent
pattern. **weak** = a guideline or thin evidence.

1. **Similar hues go together; hue templates don't predict anything.** *(strong)*
   - Schloss & Palmer (2011), 48 observers, 992 figure-on-ground pairs:
     - Pair harmony and pair preference both rise as figure and ground get closer in hue.
     - Harmony ratings explained 62 % of the variance in preference.
     - The best 3-factor model (53.5 % of variance) was: cooler colours, similar hues, different
       lightness.
     - Paint complements (blue–orange, yellow–purple) were rated *less* harmonious than the same hue
       paired with the colours next to its complement. They found no harmony of contrasting hues, against
       Chevreul.
   - O'Donovan, Agarwala & Hertzmann (2011) tested Kuler, COLOURlovers and Mechanical Turk ratings
     (hundreds of thousands of themes):
     - They found "no evidence" that hue templates (complementary, triad, Matsuda's) predict better
       ratings. Themes that sat exactly on a template scored slightly *lower*.
     - The best-rated themes used 2–3 hues: not one hue, not many.
   - Ou & Luo (2006) and Szabó et al. (2010) also found that complementary and triadic pairs were not
     harmonious.
2. **A contrasting accent still works as a figure.** *(moderate)*
   - In Schloss & Palmer's Experiment 4, how much people liked the *figure* colour rose as its hue moved
     *away* from the ground's.
   - So the proven recipe for a UI is a hue-similar ground family (bg, surface, field, trough), plus one
     small accent that may differ in hue.
3. **Lighter figures on darker grounds, warm figures on cool grounds.** *(moderate, small effect)*
   - Schloss & Palmer: lighter-figure-on-darker-ground pairs were preferred to the reverse (r = +.14), and
     so were warmer-figure-on-cooler-ground pairs (r = +.13). Both were significant but small.
   - The only complementary pair liked more than its neighbours was orange with blue.
   - O'Donovan et al. also report that orange is often paired with cyan, its complement.
4. **Blues and cyans are liked; dark yellow, olive and brown are not.** *(strong for the average person,
   with big individual differences)*
   - Palmer & Schloss (2010), cited in the 2011 paper: people like bluer colours more than yellower ones,
     and saturated colours more than muted ones. Dark yellow and dark orange are the most disliked.
   - O'Donovan et al.: in multi-colour themes people favour warm hues and cyans, a different pattern from
     single-colour preference. Green and purple were the least popular theme hues.
5. **Ou & Luo's two-colour harmony model** *(moderate)*
   - Built from 1,431 colour pairs rated on a 10-point scale, and validated on an independent data set.
   - Harmony = chromatic difference (smaller is better) + lightness sum (lighter is better) + lightness
     difference (more is better) + a hue term (favours blues, and light yellows).
   - Caveats:
     - It was built on pairs of patches on a grey ground, not text on a UI. Its lightness-sum term marks
       *every* dark theme down, so use it to compare dark themes with each other, not dark against light.
     - I implemented it from its published form as commonly reproduced. I confirmed the four factors
       against the paper's abstract and figure captions, but not each coefficient against the paper's
       text. Treat the scores below as a ranking, not exact values.
6. **Polarity: dark text on light reads better, especially at a glance in a dark room.** *(strong)*
   - Piepenbrock et al. (2013), for younger and older adults alike.
   - Dobres, Chahine & Reimer (2017): legibility was worst for light-on-dark text in dark surroundings,
     and the gap closed in bright surroundings. They put it down to the pupil: a smaller pupil means fewer
     optical aberrations.
   - For Studio: dark themes suit a dim edit suite for *looking at video*, but long reading (logs, the
     manual) is easier on a light theme. That argues for keeping at least two strong light themes.
7. **Contrast standards.**
   - WCAG 2.x: 4.5:1 for body text, 3:1 for large text and for the parts a control needs to be seen
     (1.4.11).
   - APCA (the WCAG 3 candidate, not yet a standard) rates contrast by polarity and size. Lc 75 is the
     preferred body-text level, Lc 60 the minimum for content text, Lc 45 for large or bold labels, Lc 30
     for non-text.
   - WCAG 2's ratio is known to overrate mid-tones on dark grounds. That is why both numbers are given
     below.
   - The advice against pure white on pure black (halation) is designer guidance (for example Material's
     dark theme), *weak* as evidence. Every proposal keeps text off `#ffffff` and grounds off `#000000`
     anyway, which costs nothing.

### Rules taken from this for the proposals

- Ground family (bg / surface / field / trough) in **one hue**, low chroma, with lightness steps only.
  This follows findings 1 and 5.
- **One** accent, lighter than the ground on dark themes (finding 3), allowed to differ in hue
  (finding 2). Two to three hues in the whole theme, counting the status colours (finding 1).
- Prefer cool grounds. A warm accent on a cool ground is the one complementary pairing with support
  (findings 3 and 4). Keep yellows **light**, never olive or mustard (finding 4).
- The accent's luminance is either ≤ 0.18 (white text on it) or ≥ 0.36 (dark text on it). In between,
  `palette_for_qml`'s rule gives its button text under 4.5:1.
- Keep the accent ≥ ~14 ΔE00 from `success` / `warning` / `danger`.
- Dark grounds at L\* ≥ 7, with ≥ 3 ΔE00 between bg and surface, so the steps survive the 1080p SDR
  screen's crushed blacks as well as the 4K primary.

## 3. Proposals

Four dark themes and two light. Hex values are given per theme_manager key, so each drops straight into
`_EXTRA_THEMES`. Where `tab_accent` is absent, the accent itself already clears 4.5:1 as tab text.

### Dusk — dark, blue-violet ground with a periwinkle accent

```
"Dusk": {"is_dark": True, "bg": "#15172b", "fg": "#e4e6f5", "entry_bg": "#252946",
         "panel_bg": "#1c1f38", "panel_trough": "#0d0e1c", "panel_bar": "#9ba8ff",
         "section_border": "#363b60"}
```

- **Evidence:** this is the textbook case of the strongest findings. The accent is in the ground's own hue
  family (hue 290 vs 292 in CIELAB): similar hue, large lightness difference, light figure on a dark cool
  ground. Blue-violet is in the best-liked hue range.
- **Ou–Luo:** +0.04 accent on bg, +0.10 on surface. That beats every warm-accent dark theme in the table
  below.
- **Distinct from Ink and Nord:** it is violet, not navy or slate.

### Lagoon — dark, blue-black ground with a cyan accent

```
"Lagoon": {"is_dark": True, "bg": "#0c1820", "fg": "#dcebf0", "entry_bg": "#1a2d39",
           "panel_bg": "#12212b", "panel_trough": "#071017", "panel_bar": "#4cc9d6",
           "section_border": "#2a4450"}
```

- **Evidence:** cyan is liked both as a single colour and in themes (Palmer & Schloss 2010; O'Donovan et
  al.). It is an analogous pair: blue ground, cyan figure, about 45° apart.
- **Ou–Luo:** +0.14, the best of the dark proposals.
- **Distinct from Teal Slate:** that one has a green-grey ground and a greyed accent. Lagoon's ground is
  blue and its accent is clean.

### Harbour — dark navy ground with a warm orange accent

```
"Harbour": {"is_dark": True, "bg": "#111a2c", "fg": "#e6eaf2", "entry_bg": "#202d4a",
            "panel_bg": "#17223a", "panel_trough": "#0a1120", "panel_bar": "#f0975a",
            "section_border": "#2f3d5c"}
```

- **Evidence, and an honest split:**
  - **For:** Schloss & Palmer's three small but significant effects all point this way. Orange–blue is the
    only complementary pair liked above its neighbours. A warm figure on a cool ground is preferred. A
    contrasting figure is liked more. O'Donovan's data also pair orange with cyan.
  - **Against:** Ou–Luo scores it −0.51, the lowest of the six. Their model, and Schloss & Palmer's
    *harmony* ratings, say these hues do not "go together".
- So Harbour is the **preference-over-harmony** pick: likely to feel lively rather than calm.
- The orange is 17–21 ΔE00 from the warning and error colours. Distinct, but the closest of the dark
  proposals.

### Citron — dark cool-charcoal ground with a pale lemon accent

```
"Citron": {"is_dark": True, "bg": "#18191c", "fg": "#ecebe6", "entry_bg": "#2b2d32",
           "panel_bg": "#212226", "panel_trough": "#101114", "panel_bar": "#f0e27a",
           "section_border": "#3a3c42"}
```

- **Evidence:**
  - Ou–Luo's hue term gives light yellows a bonus. That is the model's one warm-hue exception.
  - A very light figure on a dark, faintly cool ground fits finding 3.
  - Palmer & Schloss's dislike is for *dark* yellow, so the accent stays at L\* 89, nowhere near mustard.
- **Weaker case than Dusk or Lagoon:** yellow is still less liked on average than blue.
- **Watch:** my first pick, saffron `#f2c14e`, was only 3.6 ΔE00 from the warning colour, so a warning
  would have looked like the accent. The pale lemon is 13.7 away. That is enough side by side, but the
  warning toast relies on its icon here too.
- It has the highest contrast of the set: 14.4:1 for the button text.

### Porcelain — light, cool white with a cobalt accent

```
"Porcelain": {"is_dark": False, "bg": "#eef1f6", "fg": "#1b2333", "entry_bg": "#fbfcfe",
              "panel_bg": "#f6f8fb", "panel_trough": "#cdd5e2", "panel_bar": "#2f5fd0",
              "tab_accent": "#2a55bb", "section_border": "#c3ccda"}
```

- **Evidence:**
  - Dark text on light is the most legible arrangement (finding 6), and Ou–Luo's lightness-sum term rates
    light themes highest.
  - The ground has a faint blue cast, and the accent is the same hue at full strength (hue 268 / 291):
    same family, large lightness difference, the best-liked hue.
- **Fills a gap:** Light now has a grey accent and Frost is a muted Nord twin. Porcelain is the one light
  theme with a clear, saturated accent.

### Quay — light twin of Harbour: pale blue-grey ground with a burnt-orange accent

```
"Quay": {"is_dark": False, "bg": "#e8edf3", "fg": "#18233a", "entry_bg": "#f7f9fc",
         "panel_bg": "#f1f4f8", "panel_trough": "#d3dbe6", "panel_bar": "#ad4c16",
         "tab_accent": "#ad4c16", "section_border": "#bfcad8"}
```

- **Evidence:** Harbour's case (warm figure on cool ground, orange–blue) carried over to a light,
  more-legible ground.
- It follows the house dual-palette pattern: the same hues in another room light.
- The accent had to be darkened to `#ad4c16` to reach 4.5:1 for tab text and white button text. At that
  depth it reads as rust, not orange.
- 15–16 ΔE00 from the light warning and error colours: close, but separable.

## 4. Measurements

Measured by script from the exact values above, through the same derivations Theme.qml and
`palette_for_qml` use.

- **WCAG** = contrast ratio.
- **Lc** = APCA 0.0.98G-4g. A negative Lc means light text on dark.
- **ΔE** = CIEDE2000.
- **OL** = Ou–Luo harmony of the pair. Above 0 leans harmonious.

| theme | fg / surface | muted / surface | tab label / bg | button text | accent / trough | accent / surface | bg→surface ΔE | trough→surface ΔE | worst status / surface | OL accent+bg |
|---|---|---|---|---|---|---|---|---|---|---|
| **Dusk** | 13.0 · Lc −90 | 6.4 · Lc −50 | 7.9 · Lc −57 | 8.6 · Lc 60 | 8.6 | 7.3 | 3.2 | 7.6 | 4.8 | +0.04 |
| **Lagoon** | 13.4 · Lc −91 | 6.6 · Lc −51 | 9.1 · Lc −64 | 9.6 · Lc 66 | 9.7 | 8.3 | 3.0 | 5.7 | 4.9 | +0.14 |
| **Harbour** | 13.1 · Lc −92 | 6.5 · Lc −51 | 7.7 · Lc −56 | 8.4 · Lc 59 | 8.3 | 7.0 | 3.5 | 6.5 | 4.7 | −0.51 |
| **Citron** | 13.3 · Lc −92 | 6.6 · Lc −52 | 13.3 · Lc −87 | 14.4 · Lc 87 | 14.3 | 12.0 | 2.9 | 5.2 | 4.7 | −0.12 |
| **Porcelain** | 14.8 · Lc 98 | 5.0 · Lc 72 | 6.0 · Lc 74 | 5.7 · Lc −83 | 3.9 | 5.4 | 1.8 | 9.1 | 4.3 | +0.27 |
| **Quay** | 14.2 · Lc 96 | 4.9 · Lc 70 | 4.7 · Lc 66 | 5.5 · Lc −82 | 3.9 | 5.0 | 1.9 | 6.5 | 4.1 | +0.05 |
| *Ink* (existing) | 11.2 · Lc −77 | 5.6 · Lc −42 | 7.5 · Lc −52 | 7.5 · Lc 54 | 8.1 | 6.9 | 3.1 | 5.9 | 5.2 | −0.09 |
| *Nord* (existing) | 8.3 · Lc −83 | 4.6 · Lc −49 | 6.2 · Lc −58 | 9.5 · Lc 65 | 7.0 | 5.0 | 4.9 | 7.6 | 3.0 | +0.41 |
| *Frost* (existing) | 10.8 · Lc 89 | 4.1 · Lc 63 | 5.1 · Lc 68 | 4.0 · Lc −73 | 2.6 | 3.5 | 1.6 | 8.2 | 3.9 | +0.95 |

Every proposal clears 4.5:1 for every text role: body, muted, tab label, button text. Every accent clears
3:1 against its track and its section.

What the numbers don't settle:

- **Muted text sits around Lc 50 on all the dark themes, existing and proposed.** That comes from
  Theme.qml's 66 % mix, not from any one palette. It is enough for 13 px labels by WCAG (≥ 5.6:1) but
  under APCA's Lc 60 for content text. If muted text ever feels faint, the fix is the mix (0.66 → ~0.75),
  not the palettes.
- **Faint text** (40 % mix) is about 3.3:1 / Lc −25 on dark themes and 2.4:1 / Lc 45 on light. That is
  fine for placeholders, too low for anything that must be read.
- **Section outlines** are 1.4–1.6:1 against their section in every proposal, deliberately quiet. That is
  below 1.4.11's 3:1, which is acceptable because the outline is decoration: the surface step already
  separates sections.
- **The light themes' bg→surface step** is 1.8–1.9 ΔE00. That matches the existing light themes (1.5–2.7)
  but is subtle on the SDR screen. If sections blur into the ground there, darken `bg` a step.

## 5. Things the same checks found in existing themes

Not asked for, and nothing changed. Listed so you can decide.

| theme | issue | measured |
|---|---|---|
| Paper | orange accent as tab label | 2.15:1 on bg (needs 4.5). It has no `tab_accent` |
| Paper | Start button text (white on `#e08a4e`) | 2.65:1 |
| Paper | accent vs its track | 1.61:1 |
| Plum | Start button text (white on `#c678dd`) | 2.94:1. Accent luminance falls in the 0.18–0.36 gap |
| Warm Carbon | Start button text (white on `#b8763a`) | 3.69:1. Same gap |
| Frost | Start button text | 4.03:1 |
| True Black | grey accent fill vs its track | 1.96:1, a known deliberate choice (user, 2026-09-27) |
| Moss / Fern | accent vs the success green | 7.8 / 6.5 ΔE00, so a "done" mark looks like the accent |
| Bone | accent vs the danger red | 8.3 ΔE00 |

The Plum / Warm Carbon / Frost button cases could be fixed in one place: in `palette_for_qml`, choose
whichever of `#101010` or white gives the higher contrast, instead of the fixed 0.36 luminance cut-off.

## 6. Sources

- Ou, L.-C. & Luo, M. R. (2006). A colour harmony model for two-colour combinations. *Color Research &
  Application* 31(3), 191–204. doi:10.1002/col.20208
- Schloss, K. B. & Palmer, S. E. (2011). Aesthetic response to color combinations: preference, harmony,
  and similarity. *Attention, Perception, & Psychophysics* 73, 551–571. Read in full (open access):
  <https://palmerlab.berkeley.edu/pdf/Schloss&Palmer(2011).pdf>
- Palmer, S. E. & Schloss, K. B. (2010). An ecological valence theory of human color preference.
  *PNAS* 107(19), 8877–8882. Its findings are as summarised in the 2011 paper.
- O'Donovan, P., Agarwala, A. & Hertzmann, A. (2011). Color compatibility from large datasets. *ACM
  Transactions on Graphics* 30(4) (SIGGRAPH). Read in full: <https://www.dgp.toronto.edu/~donovan/color/>
- Szabó, F., Bodrogi, P. & Schanda, J. (2010). Experimental modeling of colour harmony. *Color Research &
  Application* 35(1), 34–49. Cited via O'Donovan et al.
- Dobres, J., Chahine, N. & Reimer, B. (2017). Effects of ambient illumination, contrast polarity, and
  letter size on text legibility under glance-like reading. *Applied Ergonomics* 60, 68–73.
  <https://pubmed.ncbi.nlm.nih.gov/28166901/>
- Piepenbrock, C., Mayr, S., Mund, I. & Buchner, A. (2013). Positive display polarity is advantageous for
  both younger and older adults. *Ergonomics* 56(7), 1116–1124. From memory, not re-read for this report.
- W3C, *WCAG 2.2*, success criteria 1.4.3 and 1.4.11. Somers, A., *APCA* (Accessible Perceptual Contrast
  Algorithm), 0.0.98G-4g constants.
