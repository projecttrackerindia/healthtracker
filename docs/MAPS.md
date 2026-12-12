# Maps everywhere

Every screen that shows, picks or follows a place uses one module, `web/umap.js`, the way delivery apps do: a light,
muted base map with Urban Health blue (#2F5BFF) accents, bold custom pins, a fixed-centre "move the pin to your door"
picker, live tracking with a route line, a moving marker and an ETA, and nearby lists whose selected card grows its pin.

## How it works

| Piece | Where | What it does |
| --- | --- | --- |
| Map module | `web/umap.js` | Loads the Google Maps JavaScript API **once, lazily** (first time a screen draws a map; `loading=async`, `callback`, `importLibrary`). Brand style (classic `styles`, or cloud styling when a Map ID is set), SVG pins (home, lab, pharmacy, hospital, clinic, blood bank, camp, technician, rider, SOS, me, numbered stop), fit-bounds, animated markers, route polylines, circles, "use my current location", nearby list ↔ map selection, live tracking. Without a key — or when Google refuses the key (`gm_authFailure`) — the same pins, lines and camera run on an OpenStreetMap tile engine built into the module. |
| Static maps in HTML strings | `data-umap='{…}'` | Screens that build HTML strings (and server pages) keep their OpenStreetMap tiles as the instant fallback inside `.um-static`; the module upgrades the box in place. A `k` key keeps the same live map across redraws, so a screen refreshing every 15 s is one Google map load, not one per refresh. |
| Address picker | `web/geopick.js` | Fixed centre pin with a callout, bottom sheet with the resolved address and "Confirm location", "Use current location", debounced search-as-you-type. Now drawn by the module (brand style that keeps building names). |
| Address search | `GET /api/v2/geo/search` | Google Places Text Search on the **server key**, then Photon, then Nominatim. The browser key never calls Places. |
| Address under the pin | `GET /api/v2/geo/reverse` | Now Google Geocoding on the server key first (building or street as the bold line), OpenStreetMap otherwise. |
| Road routes + ETA | `GET /api/v1/geo/route?from=lat,lng&to=lat,lng&mode=two_wheeler` (new) | Routes API `computeRoutes` on the server key (two-wheeler, traffic-aware). If the key has no Routes API (403) it is not retried for an hour and the answer is a gentle curve with a city-speed estimate (×1.3 road factor, 22 km/h), so every map still draws a route and minutes. Rate-limited, India only, nothing over 80 km. |
| Nearby places | `GET /api/v1/places?kind=` | Places API (New) on the server key, Overpass fallback; partners first. `kind=blood` now also returns partner blood banks. |
| Config | `GET /api/v1/config` → `maps: {provider, key, mapId}` | `mapId` (env `GOOGLE_MAPS_MAP_ID`, optional) turns on Advanced Markers and cloud styling. |
| CSP | `server.py` | Adds `maps.gstatic.com` to `script-src`, and `maps.googleapis.com`, `maps.gstatic.com`, `*.googleapis.com`, `*.gstatic.com` to `connect-src` (img/font/style already had what the Maps JavaScript API needs). The SOS live page has its own CSP with exactly those hosts. |

Key limits respected: the browser key (`GOOGLE_MAPS_KEY`, referrer-restricted) is used only for the Maps JavaScript API;
geocoding, search, places and routes go through our server with `GOOGLE_MAPS_SERVER_KEY`.

## Inventory — every place that shows, picks or follows a location

| # | Screen | File | Before | Now |
| --- | --- | --- | --- | --- |
| 1 | Address picker (checkout, home lab booking, medicine delivery, "Add your address" on first run, Addresses → edit) | `web/uh.html` `addrEdit` → `web/geopick.js` | Google default style or own OSM viewer; red pin | Shared module, brand style, blue pin, current-location dot, search as you type (server Places), Google reverse geocode on the server |
| 2 | Saved addresses | `web/uh.html` `openAddresses` | Text list | Map of the family's own saved pins above the list, card ↔ pin selection |
| 3 | Order tracking — technician on the way (lab) | `web/uh.html` `openOrder`/`trkPage`/`liveMap` | Google dots + straight trail, or one static OSM tile block | Lab pin, home pin, moving technician marker (animated), road route (server Routes API or curve), minutes in the header updated from the route, camera keeps everyone in view |
| 4 | Order tracking — medicine delivery (rider) | same | same | Pharmacy pin, home pin, rider marker, route, "N min away" chip from the route |
| 5 | Booking / order confirmation | same (step "Booking confirmed") | Static tiles | Store and home with a dashed planned route |
| 6 | SOS screen (your location + nearest emergency room) | `web/uh.html` `sosPaint` | Static OSM tiles with drawn pins | Live map: SOS pin, hospital pin with distance, route to the ER (drive); the overlays stay as the instant fallback |
| 7 | SOS: nearest hospital row / hospital that said "ready" | `web/uh.html` | Google Maps directions link | Same link (opens the phone's maps app), built by the module |
| 8 | SOS live page for family (shared link) | `api/sos.py` `PAGE` | Google keyless embed iframe | Module map: SOS pin moving, path so far, accuracy ring; the embed stays as fallback |
| 9 | SOS email / SMS / WhatsApp | `api/sos.py` | Google Maps links | Unchanged (links are right for messages; Static Maps is not on the browser key) |
| 10 | Hospital ER SOS alert dialog | `partner/index.html` `showSos` | Text + "Live location" link | Map with the patient's SOS pin, the hospital, the drive route; same data the link already showed |
| 11 | Book a visit — hospitals near you | `web/uh.html` `openVisits`/`vzHosp` | List with km | Map + list, selected card grows its pin, tapping a pin selects the card |
| 12 | Book a visit — hospital page | `web/uh.html` `bookDoctor` | Name and area | Hospital pin map under the doctor card |
| 13 | Visit confirmation | `web/uh.html` appointment page | Directions tile | Hospital map (and you) above the tiles; directions through the module |
| 14 | Visit day (token, "leave now") | `web/uh.html` token card | Directions row | Route from where you are to the hospital, then the Directions row |
| 15 | Cover → Hospitals near you | `web/uh.html` `covNear` | List of 3 | Small map of the three |
| 16 | Choose a lab (home test quotes) | `web/uh.html` `labQuotes` | List with km | Map with price pins (₹ total) + list selection, your location |
| 17 | No partner lab near you → "Labs near me" | `web/uh.html` | Opened a Google Maps search | In-app **Near you** page (labs) |
| 18 | Choose a pharmacy (medicine quotes) | `web/uh.html` `openPharmacy` checkout | List with km | Map with price pins + list selection |
| 19 | No partner pharmacy → "Pharmacies near me" | `web/uh.html` | Google Maps search | In-app **Near you** page (pharmacies) |
| 20 | **Near you** (new): hospitals, clinics, labs, pharmacies, blood banks | `web/uh.html` `openNearby` | — | Map + list (partners first, then Google Places from the server), locate button refreshes, Directions / Call per card; in app search as "Hospitals / Labs / Pharmacies / Blood banks near me" |
| 21 | Address not served → nearest lab | `web/uh.html` `notServed` | Google search link | Map with the lab and your address; directions to the lab's pin |
| 22 | After a doctor visit: where to get the medicines/tests | `web/uh.html` rx "Choose where", `api/carelink.py` | List with km | Small map of the offered pharmacies and labs (API now returns their lat/lng) |
| 23 | Blood donor — asks near you | `web/uh.html` `donorAsks` | List with km | Map of the hospitals asking + you; "Directions" once the hospital accepted you |
| 24 | Blood donor — camps near you | `web/uh.html` `donorCamps` | List with km | Map of camps, card ↔ pin |
| 25 | Ask for blood (family) | `web/uh.html` blood ask sheet, `api/blood.py` `/blood/help` | List of hospitals / blood banks | Map with selection synced to the chosen place (API now returns lat/lng); none near → "Blood banks near me" |
| 26 | Home → "someone near you needs blood" card | `web/uh.html` `yuAskFill` | Text card | Unchanged (one line on Home; the donor page has the map) |
| 27 | Emergency location permission / ambient location | `web/uh.html` `locAsk`/`locSave` | No map | Unchanged (permission only) |
| 28 | Ayushman card — common service centre near me | `web/uh.html` | Google Maps search link | Unchanged (Places has no CSC type; the link is the honest answer) |
| 29 | Partner portal — bookings/orders with the family's address | `partner/index.html` `ordCard` | Text + Directions link | Map with the family's door and the shop and the route — **only** when the address is already shown (visit day / job under way, `!addrHidden`) and the job is open |
| 30 | Partner — incoming order ringing (host mode) | `web/phost.js` | Area + km | Unchanged on purpose: the door is not revealed until accepted / visit day |
| 31 | Partner — service radius (host settings) | `web/phost.js` | "+/− km" | Shop pin with the radius circle, redraws as the radius changes |
| 32 | Partner — shop location & photos (owner) | `partner/index.html` `onbCard` | GeoPick, text "Pin set" | GeoPick (shared module) + a map of the saved pin |
| 33 | Partner sign-up — pin your business | `partner/index.html` onboarding form | GeoPick, text | GeoPick (shared module) + map preview of the chosen pin |
| 34 | Partner — blood requests (donors on the way) | `partner/index.html` `tileMap`/`loadBlood` | Static OSM tiles with emoji pins | Live map with the hospital and accepted donors (first name + ETA on the pin), kept across the 15 s refresh |
| 35 | Technician app — today's route | `tech/index.html` `routeMap` | Static OSM tiles + SVG line | Numbered stops, your dot, road route to the next stop, dashed line through the rest |
| 36 | Technician app — navigate | `tech/index.html` | — | "Navigate to <name>" button (Google Maps app, two-wheeler) |
| 37 | Technician app — live location sharing | `tech/index.html` `startSharing` | Pings while en route | Unchanged (feeds #3) |
| 38 | Admin — partner review: location & landmark | `admin/index.html` `tileMap` | Static OSM tiles | Module map with the shop pin and landmark label |
| 39 | Admin — add/edit partner: put on map | `admin/index.html` `#spick` | GeoPick | GeoPick (shared module) |
| 40 | Admin — medicine dispatch | `admin/index.html` `VIEWS.dispatch`, `api/dispatch.py` | Decorative tiles of Chennai | Real map: pickup shops, unclaimed orders at ~1 km precision (never the door), candidate pharmacies |
| 41 | Admin — coverage | `admin/index.html` `VIEWS.coverage`, `api/partners2.py` | PIN grid | Map of live partners with how far each goes (host radius or 12 km), above the PIN grid |
| 42 | Admin — Today | `admin/index.html` | Unused tile code | Removed (it was never drawn) |
| 43 | Admin — setup checklist | `api/console.py` | "Google Maps" row | Adds "Road routes on tracking maps" row (Routes API status) |
| 44 | Public partner page (SEO) | `api/public_pages.py` `partner_page` | Static OSM tiles | Module map with the brand pin (static tiles without JavaScript) |
| 45 | Public city / area lists (SEO) | `api/public_pages.py` `_list_page` | List | Map of the listed partners above the list |
| 46 | Hospital front desk `/desk`, hall TV `/counter`, kiosk, pharmacy Rx register (`web/pdesk.js`) | — | Patient address as text in the Rx register only | **No map, on purpose**: shared screens in public view must not show a patient's home |
| 47 | Marketing site, tour, 3D body, eye, baby, kid pages | — | No location | Nothing to do |

## Privacy rules kept

* The family's door is drawn only where it was already shown: the family's own app, and the partner's booking card on
  the visit day / once the job is under way (`booking.partner_view` still strips the pin before that).
* Shared screens (desk, hall TV, kiosk, Rx register) have no maps.
* Admin dispatch shows unclaimed orders at about a kilometre, never the door.
* No analytics, no new tracking: the module only asks for map tiles/scripts for the area on screen and, for routes,
  sends the two points to our own server.

## Founder steps

1. **Routes API on the server key** — Google Cloud → APIs & Services → enable **Routes API**, then add it to the API
   restrictions of `GOOGLE_MAPS_SERVER_KEY` (now: Geocoding + Places → Geocoding + Places + Routes). Until then the
   tracking maps draw a curve and an estimated time (the admin setup list says so).
2. **Map ID (optional)** — Google Cloud → Google Maps Platform → Map management → create a JavaScript **vector** Map ID,
   attach a light map style (muted roads, POI labels off), and set `GOOGLE_MAPS_MAP_ID` in the server environment.
   This switches the browser to Advanced Markers and cloud styling; without it the classic markers and the built-in
   brand style are used. No change to the browser key's API restriction is needed.
3. Keep the browser key restricted to `urbanhealth.in/*` and `www.urbanhealth.in/*` and to the Maps JavaScript API.
