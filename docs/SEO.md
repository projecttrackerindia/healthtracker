# Urban Health: search (SEO) audit, changes and the founder's checklist

Audited 12 Dec 2026 against the live site (https://urbanhealth.in) and the code on `main` (43b1bae).
Changes are in the `seo-overhaul` pull request. This file has three parts: what we found, what the PR changes,
and what only you (the founder) can do.

---

## 1. What we found on the live site

| # | Issue | Severity | Status |
|---|---|---|---|
| 1 | **No favicon Google can use.** Every page linked only an inline `data:image/svg+xml` icon; `/favicon.ico`, `/favicon.svg` and `/apple-touch-icon.png` returned 404. Google only takes a favicon from a crawlable file on the same host, so results showed a grey globe instead of the logo. | Critical | Fixed |
| 2 | **`Disallow: /app` in robots.txt also blocked `/apple-touch-icon.png`.** robots.txt rules are prefixes, so the moment an apple-touch-icon existed, it would have been blocked too. | High | Fixed (explicit `Allow`) |
| 3 | **Only 6 URLs in the sitemap, and only one page per feature (the home page).** Nothing ranked for "lab report explained", "medicine reminder app", "hospital bag checklist" and so on, because no page was about any one of them. | High | Fixed: 8 feature pages |
| 4 | **Share image (`/s/img/og.png`) showed the old logo** (a map pin with a cross), not the current mark (cross with pulse). | Medium | Fixed |
| 5 | **Home page JSON-LD was thin**: Organization had no address, contact point, email or description. | Medium | Fixed |
| 6 | **`/tour/` is an older copy of the home page** (same headline and sections), crawlable, with its own canonical: duplicate content competing with `/`. | Medium | Canonical now points to `/` |
| 7 | **Wasted font preload.** Home, hospital bag and policies preloaded `/s/fonts/geist.woff2` (29 KB) although the pages render in Inter. It competed with the hero for bandwidth (LCP). | Medium | Now preloads the Inter file the page actually uses |
| 8 | **Weak titles and descriptions on some pages.** Hospital bag title was "Hospital Bag · Urban Health" (no search term). Home description was 175 characters (cut off in results). Terms description was 33 characters. `/delete-account` had the privacy policy's Twitter title and description. `/hospital-bag/policies` had no share image. | Medium | Fixed |
| 9 | **No breadcrumb or FAQ structured data.** The hospital bag page shows real questions and answers but had no FAQPage markup; partner list/detail pages show a breadcrumb trail but had no BreadcrumbList. | Low | Fixed |
| 10 | **No way to verify Search Console / Bing by meta tag.** | Low | Added env vars |
| 11 | **Sitemap had no `lastmod`** (deliberately, to avoid build-date noise). | Low | Added from a hand-kept date per page, never file times |
| 12 | **Partner pages (`/labs/chennai` etc.) 404 today** because no partner is verified yet. They are built well (LocalBusiness data, canonical, ItemList), and appear in the sitemap automatically when the first partner goes live. | Info | No change needed |
| 13 | **Speed.** From our test machine (outside India, through a proxy) pages took 0.8 to 2 s, but almost all of that was the TLS handshake. Server time to first byte was about 0.28 s for the home page and for robots.txt alike. HTML is served Brotli-compressed (home: 160 KB raw, 39.5 KB on the wire) with ETag and 304s; hashed assets are cached for a year. | Info | No server change needed |
| 14 | **Hidden extra H1s on the home page** come from the sign-in screens drawn by script after a click; the page as crawled has one H1. | Info | No change |
| 15 | **Languages (Tamil, Telugu, Hindi)** switch in the browser on the same URL (`web/i18n.js`, saved in the browser). There are no separate language URLs, so `hreflang` does not apply. | Info | See "Later" below |
| 16 | Security headers (CSP, HSTS, nosniff, frame-ancestors, COOP) are strong. robots.txt and `X-Robots-Tag: noindex` already keep the Cloud Run address and non-production out of the index. | Good | Unchanged; CSP not loosened |

## 2. What the PR changes

**Favicon (issue 1, 2)**
* `tools/favicons.py` builds the set from `web/icon.svg`: `favicon.ico` (16/32/48), `favicon.svg`, `favicon-48x48.png`,
  `favicon-96x96.png`, `favicon-192x192.png`, and a full-bleed 180 px `apple-touch-icon.png`.
* `server.py` serves them at the site root with a 30-day cache (`/apple-touch-icon-precomposed.png` too).
* Every public page (home, hospital bag, policies, privacy, terms, delete account, 404, tour, the 8 feature pages and the
  partner pages) and the app shell (`/app`) link them with `<link rel="icon">` and `<link rel="apple-touch-icon">`.
* robots.txt explicitly allows the apple-touch-icon so `Disallow: /app` cannot catch it.
* Tests: `tests/test_favicon_and_pages.py`.

**Feature pages (issue 3)**: `api/seo.py`, rendered on the server, plain HTML with no script, about 4 KB compressed each.
Each has a unique title and description, one H1, a self canonical, Open Graph and Twitter cards, WebPage +
BreadcrumbList + FAQPage JSON-LD (FAQ only for questions shown on the page), internal links to related pages, and the
medical disclaimer. Linked from a new **Features** column in the footer of the home, hospital bag and policies pages,
and listed in the sitemap.

| URL | Main search terms |
|---|---|
| `/lab-report-explained` | lab report explained, blood test report meaning, understand my blood test |
| `/family-health-records` | family health records app, store medical records app India, health records app |
| `/medicine-reminder-app` | medicine reminder app, pill reminder for parents, medicine reminder in Tamil |
| `/pregnancy-week-by-week` | pregnancy week by week, pregnancy tracker app India, kick counter |
| `/hospital-bag-checklist` | hospital bag checklist for delivery, what to pack for delivery India |
| `/emergency-sos-app` | emergency SOS app India, 108 ambulance app, medical ID |
| `/blood-donors` | blood donor Chennai, register as blood donor, blood donor app |
| `/clinic-queue-management` | clinic token system, OP queue management software, hospital token display |

Every sentence on these pages describes something the app does today (checked against the home page and the code).
No prices, ratings, reviews or medical claims. **Home lab tests and doctor appointments do not have pages yet**,
because the home page still says "Coming to Chennai". Add them when they open (see section 4).

**Other on-page and data changes**
* Home: description shortened to 157 characters; descriptive og/twitter titles; Organization JSON-LD now has
  description, email, address (Chennai, Tamil Nadu, IN; no street address), two contact points (support, partners) and
  the current logo; SoftwareApplication lists its four languages.
* Hospital bag: title "Hospital Bag for Delivery: Mother and Baby Kit | Urban Health"; full Open Graph and Twitter
  card; BreadcrumbList; FAQPage built from the four questions on the page.
* Terms, privacy, delete account and policies: better descriptions, corrected share tags.
* Partner pages: BreadcrumbList, share image, `og:url`, site name, favicon.
* `/tour/` canonical points to `/`.
* Share image: current logo.
* Sitemap: 14 fixed URLs (was 6) plus partner pages, each fixed page with `lastmod` from `PAGE_UPDATED` in `server.py`.
  **When you change a page's words, update its date there** (or `UPDATED` in `api/seo.py` for the feature pages).

**Settings you can now use (all off by default)**

| Variable | What it does |
|---|---|
| `GOOGLE_SITE_VERIFICATION` | Adds `<meta name="google-site-verification" content="...">` to the home page. Only the token, e.g. `AbC123...`. |
| `BING_SITE_VERIFICATION` | Adds `<meta name="msvalidate.01" content="...">`. |
| `ORG_SAME_AS` | Comma-separated https links to the brand's own profiles (Instagram, LinkedIn, YouTube, Play Store listing). Added to the Organization data as `sameAs`. Leave empty until the profiles exist. |

## 3. What you need to do (in this order)

1. **Deploy the PR**, then check: `https://urbanhealth.in/favicon.ico` and `/apple-touch-icon.png` show the blue logo;
   `/robots.txt` shows `Allow: /apple-touch-icon.png`; `/sitemap.xml` lists 14 URLs.
2. **Google Search Console** (https://search.google.com/search-console):
   * Add a **Domain property** for `urbanhealth.in`. Google gives a TXT record. In **Hostinger → Domains → DNS / Nameservers →
     DNS records**, add a TXT record, name `@`, value as given, TTL default. Wait a few minutes, then Verify. A Domain property
     covers `www.` and `https://` together, which is why it is better than the URL-prefix one.
   * If DNS is not possible, use the URL-prefix property with the **HTML tag** method: copy only the `content="..."` value into the
     `GOOGLE_SITE_VERIFICATION` setting on the server, redeploy, then Verify.
   * **Sitemaps** → submit `https://urbanhealth.in/sitemap.xml`.
   * **URL Inspection** → `https://urbanhealth.in/` → Request indexing. Do the same for each feature page. The favicon in results
     updates when Google recrawls the home page: from a few days to a few weeks.
3. **Bing Webmaster Tools** (https://www.bing.com/webmasters): sign in, choose **Import from Google Search Console** (fastest), or verify
   with `BING_SITE_VERIFICATION`. Submit the same sitemap. Bing also feeds DuckDuckGo, Yahoo and ChatGPT search.
4. **Google Business Profile** (https://business.google.com): create a profile for Urban Health only if it is truthful:
   * If you do not receive customers at an office, choose **service-area business**, hide the address, and set the service area to Chennai
     (and the other cities you serve). Google requires a real address for verification even when hidden; a virtual office is not allowed.
   * Category: "Software company" (primary). Do not pick "Medical clinic" or "Diagnostic center": Urban Health is not one, and a wrong
     category is the most common reason profiles get suspended.
   * Website `https://urbanhealth.in/`, phone, hours, logo (`/brand/png/user-icon-1024.png`), cover image (`/s/img/og.png`).
   * When the profile exists, add its link (and your Instagram/LinkedIn/YouTube) to `ORG_SAME_AS`.
5. **Play Store listing**: when the Android app is on Google Play, add the listing URL to `ORG_SAME_AS` and link it from the home page.
   Search results for "Urban Health app" will then show it.
6. **Analytics** (recommendation, nothing installed by this PR):
   * Search Console is the main source for search: queries, clicks, impressions, position. It needs no code on the site.
   * For visits, prefer a privacy-friendly, cookie-free tool such as **Cloudflare Web Analytics** (free) or **Plausible**: no consent banner
     needed, no personal data, fitting for a health brand. Either needs one script host added to the CSP (`script-src` and
     `connect-src`) and must be kept **off the app (`/app`) and every signed-in page**; put it only on the marketing pages.
   * If you want Google Analytics 4, make it opt-in (consent banner, Consent Mode v2 with everything denied by default), load it only on the
     marketing pages, gate it behind a server setting that is off by default, and add `www.googletagmanager.com` and
     `*.google-analytics.com` to the CSP. Under India's DPDP Act 2023, health-related browsing data deserves this care.
7. **Links from other sites** (the biggest ranking factor the site does not have yet): list Urban Health on Indian startup directories
   (Startup India, Tracxn, YourStory's company pages, Product Hunt), ask partner labs/clinics to link to their Urban Health page, and
   pitch one story to a Chennai outlet (The Hindu Chennai, DT Next) on "lab reports explained on a 3D body".

## 4. Keyword plan

Search volumes were not measured (no keyword tool was connected); check them in **Google Ads → Keyword Planner** (free with an Ads
account) and, after a month, in Search Console's own query report, which is the real data. Priority is by fit with what the product
does today and how directly the searcher is likely to act.

| Priority | Keyword (and close variants) | Intent | Target page |
|---|---|---|---|
| 1 | urban health, urban health app, urbanhealth | Brand | `/` |
| 1 | lab report explained, blood test report meaning, how to read blood test report | Problem | `/lab-report-explained` |
| 1 | family health records app, medical records app India, health locker app | Product | `/family-health-records` |
| 1 | medicine reminder app, pill reminder app for parents, medicine reminder Tamil | Product | `/medicine-reminder-app` |
| 1 | hospital bag checklist for delivery, what to pack in hospital bag for delivery India | Problem | `/hospital-bag-checklist` |
| 2 | hospital bag for delivery buy, maternity hospital bag kit | Purchase | `/hospital-bag` |
| 2 | pregnancy week by week, pregnancy tracker app India, baby kick counter | Product | `/pregnancy-week-by-week` |
| 2 | clinic token system, OP queue management software, hospital token display system, clinic queue app Chennai | B2B | `/clinic-queue-management` |
| 2 | blood donor Chennai, register blood donor, blood donor app India | Community | `/blood-donors` |
| 3 | emergency SOS app India, 108 ambulance app, medical ID app | Product | `/emergency-sos-app` |
| 3 | lab report explained in Tamil (`ரத்த பரிசோதனை அறிக்கை`) | Problem, Tamil | Later: Tamil page (see below) |
| Later | home blood test Chennai, blood test at home Chennai, home sample collection Chennai | Local, purchase | `/labs/chennai` once labs are live, plus a `/home-blood-test-chennai` page |
| Later | doctor appointment Chennai, book doctor online Chennai | Local, purchase | `/hospitals/chennai` once clinics are live, plus a landing page |
| Later | pharmacy near me Chennai, medicine delivery Chennai | Local, purchase | `/pharmacies/chennai` once pharmacies are live |

**Later (when it is true or ready):**
* A page each for home blood tests in Chennai and doctor appointments in Chennai, the day they open. Add them to `api/seo.py`; the sitemap,
  footer and tests pick them up from there.
* Tamil (then Telugu, Hindi) versions of the top pages at their own URLs (e.g. `/ta/lab-report-explained`), written by a native speaker,
  with `hreflang` links between the language versions. The in-app language switch cannot be indexed because it does not change the URL.
* Short how-to articles that answer real questions ("What does SGPT mean?", "HbA1c normal range explained") written or reviewed by a
  doctor, with the reviewer's name on the page. Health content without a named qualified reviewer ranks poorly (Google's YMYL rules).

## 5. Metrics to watch (Search Console unless noted)

| Metric | Where | What good looks like |
|---|---|---|
| Indexed pages | Pages report ("Indexing → Pages") | All 14 sitemap URLs indexed within 2 to 4 weeks; nothing from `/app`, `/partner`, `/api` |
| Favicon in results | Search "urban health urbanhealth.in" | Blue logo instead of the globe, within a few weeks of deploy |
| Impressions | Performance report, by page and by query | Rising week on week for the feature pages |
| Click-through rate (CTR) | Performance report | Brand queries above 30%; feature pages 2 to 5% at first. A page with many impressions and low CTR needs a better title or description |
| Average position | Performance report, by query | Feature keywords moving from 30+ towards the top 10 over 2 to 3 months |
| Core Web Vitals | "Experience → Core Web Vitals" (field data from Chrome users), and PageSpeed Insights for a single page | LCP under 2.5 s, INP under 200 ms, CLS under 0.1 on mobile |
| Rich results | "Enhancements": Breadcrumbs, FAQ (Google shows FAQ results mostly for government and health authority sites, so this may stay empty) | No errors |
| Crawl errors | "Settings → Crawl stats" and the Pages report | No 5xx, no unexpected 404 |

## 6. How to keep it right

* New public page: add its path to `PUBLIC_PAGES` (or a page to `PAGES` in `api/seo.py`), with a date in `PAGE_UPDATED`, a unique
  title (50 to 60 characters, ending "| Urban Health"), a description (140 to 160), one H1, a canonical, and `ICON_LINKS` in the head.
  `tests/test_favicon_and_pages.py` and `tests/test_seo.py` check most of this.
* Never add ratings, reviews, prices or a street address to structured data unless they are real and shown on the page.
* New logo: run `python tools/favicons.py && python tools/compress.py`, and replace `site/img/og.png`.
* New private area under a new path: add it to `CRAWL_BLOCKED` in `server.py`, and check the prefix does not also cover a public file
  (that is how `/app` caught `/apple-touch-icon.png`).
