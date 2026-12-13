# Lucid OS — rules for every change

- **Lucid OS 1.0.0 is the first release.** The test-version history before it was cleared on purpose: never
  bring it back. **The version stays 1.0.0 until Kalique says to change it** (Dec 13, 2026): dispatch builds with
  version 1.0.0 and keep the single 1.0.0 What's New entry up to date, raising only its internal `id` by 1 for each
  new build (the build's What's New check needs that). When he moves to a new version, add a new entry on top with
  that `version`.
- **Every look has its own sound set** (`/usr/share/sounds/lucid-<look id>`, made by `/home/claude/lucid-design/sounds/make_sounds.py`),
  all built from that look's sign-in melody and all soft, gentle and dreamy like Lagoon and Cloud River (Kalique approved those two as
  the standard). The Lucid chime (`/usr/share/lucid/lucid-chime.oga`) always stays: Setup plays it and Dreamstate's set is its family.
- **Lucid checks for updates on its own** (`lucid-update-notify`: hourly, after waking, switchable in Settings › Update).
- **Updates never reset anything.** Every update carries everything over (settings, files, sign-in) and cleans up after
  itself. Lucid has no automatic reset of people's settings, ever.
- **Permanent look rule (Kalique's, locked in).** Every Lucid look is made from Kalique McMillian's artwork, and every
  look gets its own start menu, taskbar, pop-ups, app switcher and lock screen designed from that same artwork (the art
  as the backdrop, real apps, search, you and power placed live, like `looks/menus/<look>/`). No generic looks.
  **Never put anything on Kalique's artwork** — no logo, stamp or text baked into the wallpapers; the art ships as made.
  The Lucid L lives in Lucid itself instead: the taskbar start button, the boot screen and the sign-in screen.
  Never remove the Lucid logo from those.
- **Kalique's signature on all his art (Dec 13, 2026).** Every picture of his artwork inside Lucid carries his signature
  (made by `/home/claude/lucid-design/sig/mark.py`): look art, art wallpapers, the default wallpaper, profile pictures
  and the art pieces inside start menus. Unsigned art is not authentic. His signature is his, not a Lucid stamp.
  Each look's info panel says "Art by Kalique McMillian" with a button to buy it on his own website
  (kaliquemcmillianproductions.com). The art in Lucid is sold only there, never on Etsy or Zazzle.
- **The Lucid L logo (approved Dec 13, 2026, mockup "Lucid Primary Logo.html"): "the L is the doorway into the dream".**
  Same L path, proportions and dot position as `lucid-os.svg` (dot at 309.5,186.9 r 25.9 on the 512 tile), never changed.
  The look's own art shows through inside the L (cover-fit, centered, no extra zoom; keep faces and the main subject).
  Solid tile in the look's `bg` color (no gradients, no flat-color L), thin outline in the look's accent, and the dot a
  white-hot center fading into the accent with a soft halo. Every look gets its own L and the L follows the active look.
  Every size (app icon, 48, 24, 16 px, taskbar start button) shows the art, each rendered from full-resolution art,
  keeping the outline and glowing dot. Boot and sign-in: the art slowly fades in and the dot lights up, about a
  7-second soft cycle. Glass Heartbreak's L is the primary and install logo (installer, Welcome, main brand mark).
  How it's built: `/home/claude/lucid-design/logo/render_all.py` renders every look's L (looks/logo/<look>/);
  `brand.py` puts Glass Heartbreak's L on the system icon, installer, sign-in and boot screen. The start button
  (lucid-menu applet) and Lucid's app icons (lucid-look `logo_icons`) follow the active look. The boot and sign-in
  screens show Glass Heartbreak's L (making them follow the look would mean rebuilding the boot image on every switch).
  Never put the L on artwork or wallpapers. Never change the default look without asking Kalique.
- **Glass Heartbreak is the default look (Kalique, Dec 13, 2026).** The looks are listed in a curated order Kalique
  approves (a night of dreaming, never two similar pieces side by side), not in the order they were made.
- If the update adds a new part of Lucid, also add it to the `features` list in the same file ("Everything Lucid has").
- Never dispatch a build while another one is running (each build replaces the release files).
- **Everything must be searchable.** The Lucid Spaces search and the Settings search read `overlay/usr/share/lucid/search.json`,
  which `tools/make-search-index.py` builds (build.sh runs it). New Settings pages/rows, Welcome pages, looks and features
  are picked up on their own; if you add something somewhere else, add it to that script.
- **Add on, don't take away.** Keep approved looks and features; offer new options alongside them.
- **Claude can reach it.** The Lucid MCP server (`overlay/usr/lib/lucid/mcp/lucid-mcp`) gives Claude look tools and
  change tools. Every change tool must call `confirm()` (the on-screen OK box). When you add a Lucid setting people
  would ask Claude to change, add it to `lucid_set_setting` too.
- **Nothing hidden.** Everything Lucid does on its own must be visible and switchable: sign-in helpers need a plain
  `Comment=` (Settings › System › Background lists them), Lucid services go in `SERVICES` in `lucid-speed-admin`,
  and every speed or security behavior gets its own switch. Simple, plain words — Lucid should feel like a dream.
- **Handoffs must land.** `tools/check-handoffs.py` runs in every build and stops it if any menu entry, helper,
  service, permission, page link or search result points at something that doesn't exist. Keep it passing.
- **One-tap apps** live in `overlay/usr/share/lucid/apps.json` (read by Welcome, Transfer, search, `lucid-get` and Claude).
- **Lucid cleans up after itself.** When Lucid stops shipping a package, add it as a new batch in
  `overlay/usr/share/lucid/retired.json` (never edit an old batch): `lucid-tidy` removes it once per computer after the update.
  Anything Lucid leaves behind (old files, folders, helpers) must be cleaned up by the same update.
