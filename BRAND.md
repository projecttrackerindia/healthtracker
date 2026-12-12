# Urban Health · brand and logo

## The mark
A medical cross whose right arm becomes a pulse line and ends in a tracking dot. Three readings in one shape:
the **cross** is health, the **pulse** is the body's own signal, and the **dot** is that signal being recorded —
which is the whole product in one glyph.

The cross is drawn as a single rounded path carrying only the vertical bar and the left arm, because the right
arm is where the pulse takes over; the two read as one continuous stroke rather than a symbol with a decoration
stuck to it. The pulse is stroked rather than filled so its weight stays even through the corners, and it is
capped and joined round to match the cross's own rounding. Everything sits on a 64-unit grid inside a rounded
tile (radius 16).

The wordmark is **Urban Health** — "Urban" in Regular, "Health" in Bold — set in Inter Display and converted to
outlines, so it looks the same everywhere and needs no font file. Do not re-type it in another face, and do not
letterspace it.

## One look on every screen (11 Dec 2026)
Every screen — the family app, the website, the partner portal (shop, lab, hospital), the hospital desk, the hall TV and
kiosk, the technician app and admin — uses one design: the hospital desk's. There are no audience colours any more.

| Token | Value | Use |
| --- | --- | --- |
| Logo | Signal Blue `#2F5BFF`, `user-*` files | The logo tile on every screen, icon and listing, for every audience |
| Blue | `#1D5BD8` · gradient `#2E6BF0 → #1A4FC4` · darker `#1A4FC4` · text on tint `#1D4FB8` · tint `#E8EFFD` | Primary buttons (gradient), links, selected states, focus rings |
| Ink | `#0B1220` · `#3D4654` · muted `#5B6474` / `#646D7E` · faint `#A3ABB8` | Text, from headings to hints |
| Surfaces | page `#F3F5F9` (a soft blue glow top right on large screens) · fields and secondary buttons `#F1F3F7` · hover `#E6E9EF` · chips `#EEF0F4` · cards white | Backgrounds |
| Status | ok `#E7F6EC`/`#116634` (dot `#16A34A`) · warn `#FFF4E0`/`#8A4B00` (dot `#F59E0B`) · bad `#FDECEA`/`#B42318` (dot `#E5484D`) | Pills, alerts, live dots |
| Type | Inter for text, Inter Tight for headings (−0.02em) · Noto Sans Tamil, Telugu, Devanagari for those scripts | Everything |
| Shape | buttons 14 px corners (12 px small) · cards 24 px · chips and tags are pills · avatars round | Everything |

Colours that mean something keep their meaning and are not brand colours: violet for AI and vitals, pink for pregnancy,
chart categories, and the anatomy models' own colours.

`tools/retheme.py` moved the older pages onto this design and can be run again safely; new screens should start from
`desk/index.html`'s stylesheet. The `partner-*` and `admin-*` logo files are kept only for printed material already in use;
screens and icons use `user-*`.

| Print / fax / stamps | Black or white | `mono-*` | One-colour printing, embossing, dark photos |
| --- | --- | --- | --- |

The logo is always one colour: the tile and wordmark in Signal Blue with the glyph knocked out in white (or the reverse on a
coloured background: `*-logo-white`).

## Files (`web/brand/`, also served at `https://urbanhealth.in/brand/…`)
* `svg/{user,partner,admin}-icon.svg` – app icon tile · `*-icon-maskable.svg` – Android adaptive icon (full bleed, safe zone)
* `svg/*-mark.svg` – the glyph alone · `svg/*-logo.svg` – horizontal lock-up · `svg/*-logo-white.svg` – for coloured/dark backgrounds
* `svg/user-logo-stacked.svg` – square layouts (splash, social avatar, posters)
* `png/*-icon-{1024,512,192,180,32}.png`, `png/*-logo*.png` – raster exports (transparent background)
* `brand-sheet.png` – overview

## Rules
* Clear space around the logo: at least half the tile height on every side. Minimum size: icon 16 px, lock-up 96 px wide.
* Do not stretch, rotate, outline, add shadows or gradients, recolour outside the palette, or re-type the wordmark in another font.
* Partners may show the "verified partner" badge only while they are verified in the admin panel.

## Protecting it (India) — practical steps
*General information, not legal advice; a registered trademark agent or IP lawyer should file and check the details.*

1. **Clear it first.** Search the Trade Marks Registry public search (ipindia.gov.in → Trade Marks → Public Search) for
   "urban health", "urbanhealth" and for device marks of a pin containing a cross in the classes below. Pin-and-cross
   logos are common in health and maps; a professional search reduces the risk of an objection or a dispute. Also check
   app stores and the .com/.in domains. Search the former name ("health tracker", "healthtracker") too — anything filed
   against it still matters while the old name is in the app stores and in users' hands.
2. **File trademarks (the main protection for a logo and a name).** E-file Form **TM-A** on the IP India portal. Government fee
   is **₹4,500 per class** for an individual, startup (DPIIT-recognised) or MSME, **₹9,000 per class** for others.
   Suggested classes:
   * **9** – downloadable mobile and web application software
   * **42** – software as a service / platform (the web app)
   * **44** – medical and health information services
   * **35** – online retail/marketplace for pharmacy and lab products, advertising for partners (if you sell or list)
   * **36** – only if you broker insurance yourself (that also needs an IRDAI licence)
   File the **composite logo** (mark + wordmark) as a device mark. "Urban Health" on its own is largely descriptive, so a plain
   word mark may draw an objection under s.9; the composite logo, used consistently, is the stronger filing. File the word
   mark as well if the agent thinks it is worth the fee — a refusal costs the class fee and nothing else. Use **™** now; use **®** only after
   registration (using ® before is an offence).
3. **Copyright (optional, extra evidence).** A logo is an artistic work. Copyright exists automatically, and you can register
   it on copyright.gov.in with **Form XIV**. For artwork used on goods or services the Copyright Office asks for a statement
   from the Trade Marks Registry that no identical/similar mark exists (a search certificate), so do it after the trademark
   search. Note: copyright protects human authorship; this logo was produced with AI assistance from your brief, so the
   trademark route above is the reliable protection. If you want a stronger copyright position, have a designer refine it
   and sign an assignment of copyright to your company.
4. **Own the assets.** Register urbanhealth.in and .in, the social handles, and the app-store developer name in the
   company's name. Keep dated copies of the files (these SVGs) as proof of first use.
5. **Timeline.** Examination report typically in 1–3 months; publication in the Trade Marks Journal; registration often
   within 6–18 months if not opposed. Protection runs for 10 years from filing and is renewable.
