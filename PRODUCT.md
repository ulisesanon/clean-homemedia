# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary users are Ulises and a small circle of family and friends trying the app together. It is a personal project, not a public product. The main job is picking something to watch at home (TV, laptop, or phone) and, when friends are around, watching the same thing in sync.

## Product Purpose

Fluker is a self-hosted living-room media app: your own movies and shows, Live TV when configured, and Watch Party so friends can watch together in step. Success means Ulises controls the features and experience without a streaming subscription, and can start a Watch Party so people in different places stay on the same play/pause/seek.

## Positioning

Personal control of the feature set (what ships, what stays local, how profiles work) plus Watch Party for simultaneous watching with friends. Neighboring products (Netflix, Plex, Jellyfin) may stream a library; they do not give this household the same “we decide the product” control tied to Fluker’s own Watch Party rooms.

## Operating Context

- Runs on Ulises’s machines (Mac for development; Linux/Razer as a future home host).
- Used on the same Wi‑Fi and, when away, over Tailscale / Starlink (variable upload).
- Household profiles including kids’ locks; friends may join for testing and Watch Party.
- Media stays on the household’s drives; metadata/artwork are cached locally.

## Capabilities and Constraints

Confirmed capabilities: automatic library, posters/details, search and request (Sonarr/Radarr), playback with resume and quality choices, kids’ profiles, Live TV, Watch Party invite codes, installable web app on phones.

Constraints to preserve:

- Local-first; no required paid cloud or subscriptions for core use.
- Kids’ age lock stays enforced.
- Away-from-home streaming must tolerate Starlink/CGNAT (HLS, bounded caches).
- Ulises is not a programmer; UI and explanations stay plain and living-room friendly.
- Vertical slices: don’t invent later-slice features early (native apps / Infuse handoff still planned, not current).

Undecided: exact public launch or multi-household productization (out of scope for now).

## Brand Commitments

- Product name: **Fluker**
- Credit line in use: **Powered by FlukerNet**
- Voice: household media, not enterprise SaaS; no “AI platform” positioning

## Evidence on Hand

- Working app in this repo (`frontend/`, `backend/`), docs under `docs/`, brand splash and icon already in the UI.
- No customer testimonials, press, or marketing site. Future work must not invent quotes, users, or ratings.

## Product Principles

1. **Household first** — design for a small group of real people watching together, not growth metrics.
2. **Control stays here** — features and data remain self-hosted; paid extras stay optional.
3. **Watch together** — Watch Party is a first-class reason the product exists, not a bolt-on.
4. **Plain and calm** — living-room clarity over dashboard clutter; respect kids’ and adult profiles.
5. **Ship in slices** — polish what works; don’t invent unbuilt slices in the UI.
