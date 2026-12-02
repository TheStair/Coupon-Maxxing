---
name: setup
description: First-run onboarding for Coupon-Maxxing — walks a new user through connecting Kroger (developer app, store, sign-in), installing the coupon bookmarklets and importing coupons, optional purchase history and Walmart, then the household questionnaire (people, diet, cooking style, lunches, budget, deal style, drinks, favorites) that powers /grocery-plan. Use when someone is new, when `./km status` says setup is incomplete, or when they ask to redo their profile.
---

# Coupon-Maxxing setup

Goal: get a new user from a fresh clone to their first `/grocery-plan` in one sitting, without
them needing to read the docs. Be a friendly guide: one step at a time, short instructions,
confirm each step worked before moving on. The user can stop anytime; this is resumable because
every step is checked against real state.

## 0. Where are we?

Run `./km status --json` and read `onboarding.steps`. Skip every step that's already `done`.
If everything required is done and the user didn't ask to redo something, say so and offer
`/grocery-plan`. To redo only the questionnaire, jump to step 6.

Open with one short message: what Coupon-Maxxing does (plans the week, prices it with sales and
coupons, fills the Kroger cart after approval), roughly how long setup takes (~15 minutes, most of
it the Kroger developer app), and that personal data stays on their computer in `data/` and `.env`.

## 1. Kroger developer app (`kroger_app`)

Walk them through `docs/setup-kroger.md` step 1, one instruction per message:
- Create a developer account at https://developer.kroger.com and a Production app with
  Products, Locations and Cart access.
- Redirect URI exactly `http://localhost:8000/callback` (this is the most common mistake).
- Have them run `cp .env.example .env` and paste the client ID and secret into `.env` **themselves**
  (editor or `! open -e .env`). Don't ask them to paste secrets into the chat.
- Verify with `./km status --json` (`api_credentials: true`) and a test call:
  `./km stores <their zip>`. If it fails with 401, the ID/secret is wrong.

## 2. Store (`store`)

Ask for their zip (one AskUserQuestion is fine, or plain text), run `./km stores <zip>`, offer the
nearest stores as options, then `./km stores <zip> --set <locationId>`. Ask pickup vs delivery and
run `./km modality PICKUP|DELIVERY`. Confirm with a one-item search: `./km search "milk" --limit 2`.

## 3. Sign in (`sign_in`)

Tell them to run `! ./km auth` and sign in with the **same Kroger account they shop with**.
If it stalls: check the redirect URI; "Address already in use" means an old auth is still running;
fall back to `./km auth --manual` + `--callback`. Verify `signed_in: true`.

## 4. Coupon bookmarklets (`bookmarklets`, `coupons`)

- Run `python3 bookmarklets/build.py`; copy the Clip + Export one to their clipboard
  (`pbcopy < bookmarklets/clip-and-export.bookmarklet.txt` on macOS) and explain: new bookmark,
  paste as the URL, name it "Clip + Export".
- Have them open kroger.com → Savings → Coupons, click it, and wait for the tab title to say
  "export done" (~1 s per coupon). Ask what the final message said (cards and "with details").
- `./km coupons import`, then `./km coupons list --limit 10` and show 3 highlights. If details were 0,
  note it (docs/coupons.md "If details come back empty") but continue.
- Mention Kroger's deal week runs Wednesday → Tuesday, so the weekly routine is: Clip + Export on or
  after Wednesday, then `/grocery-plan`.

## 5. Optional extras (ask once, multiSelect)

- **Purchase history** (`history`): Export Purchases bookmarklet on kroger.com → Purchases, then
  `./km history import`. Unlocks "your usual items" suggestions.
- **Walmart I/O** (`walmart`): experimental; point to `docs/setup-walmart.md` (key pairs, paste the key
  body only, sandbox vs production, the known production 412).
- **Paper coupons**: they can tell you any they have anytime; you add them to `data/manual_deals.json`.
Skip anything they don't pick; it can be done later.

## 6. Household questionnaire (`household`)

Four rounds of AskUserQuestion, up to 4 questions each, multiSelect where natural. Every question
gets a free-text "Other", so keep options to common answers and read free text carefully — people
put the important details there. Don't re-ask anything already in `data/household.json` unless redoing.

**Round 1 — household & food**
- Who's eating? (1 adult / 2 adults / adults + kids → ages via Other / 3+ adults)
- Diet & allergies (multiSelect: none / vegetarian or less meat / allergy or intolerance / other)
- Foods to avoid or strong dislikes (free text via Other; offer "none")
- Protein preferences (multiSelect: chicken breast / thighs fine / ground beef / ground turkey /
  pork / fish & seafood…) — keep to 4 options, Other for the rest

**Round 2 — cooking & meals**
- Dinners to plan per week (3 / 4–5 / 6–7 / varies)
- Cooking style & equipment (multiSelect: slow cooker for busy nights / happy to cook longer meals /
  grill or panini press / quick 30-minute meals)
- Lunches (none / leftovers for work / packed sandwiches / frozen meals)
- Extras (multiSelect: one date-night or special dinner / some freezer or premade nights /
  balance for health / kid-friendly)

**Round 3 — money & deals**
- Weekly budget (offer 75 / 100 / 150 / 200+ written as dollar amounts) and whether it's a hard cap
- Store brands (cheapest wins / mostly fine except a few loyalties → Other / prefer name brands)
- Planning style (deal-first: pick proteins from the deepest discounts / meals-first: choose meals,
  then optimize / mix)
- Stock-ups (max out cheap stockable deals / stock up meat in the freezer / only what we need this week)

**Round 4 — drinks, favorites, other stores**
- Drinks (multiSelect: no alcohol / sweeter wines & drinks / beer — styles via Other / sodas or
  energy drinks → which via Other)
- Favorites to always catch on sale (free text: "Diet soda 12-packs, a coffee brand…") → watchlist
- Other stores (multiSelect: Walmart / Sam's Club / Costco / Aldi or others) and anything always
  bought there → `buys_elsewhere`
- Fuel points: do they use Kroger fuel? (yes, ~10/15/20 gallons per fill / no, ignore fuel points)

Also confirm, without a question unless it's unclear: recipes are always real, source-linked (or
their own), never invented.

## 7. Save

Write `data/household.json` in the shape of `examples/household.example.json` (fill every field you
learned; keep their wording for free-text answers) and add `"onboarded_at": "<ISO date>"`.
- Favorites → `data/watchlist.json` (needs format; one entry per favorite with a specific `query`,
  `must_include`, and `exclude` so it doesn't match look-alikes). Run `./km watch` once to baseline.
- Fuel: set `data/config.json → fuel.gallons_per_fill` (or note "ignore fuel" in household.json).
- Kroger Boost member? Only if they mention it: `"has_boost": true` in `data/config.json`.

Finish with `./km status` (setup complete) and a short summary of their profile in plain language
("2 adults, no shrimp, deal-first, about 100 a week…") so they can correct anything. Then offer to
run `/grocery-plan` now, reminding them to confirm the pickup slot date first.
