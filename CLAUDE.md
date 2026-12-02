# Coupon-Maxxing

Coupon-aware weekly grocery planner. The workflow lives in `.claude/skills/grocery-plan/SKILL.md`;
`./km` (package `coupon_maxxing/`) is the tool layer. User docs are in `docs/`.
First-time users: the `setup` skill (onboarding + household questionnaire); `./km status` shows progress.

- Stdlib-only Python plus the system `openssl`; keep it that way (no pip installs).
- `coupon_maxxing/kroger.py`: Kroger public API (OAuth, products, locations, cart add)
- `coupon_maxxing/walmart.py`: Walmart I/O affiliate API (RSA-signed requests, search, lookup, cart links)
- `coupon_maxxing/coupons.py`: coupon normalization, terms/details parsing, product matching, discount math
- `coupon_maxxing/optimizer.py`: size parsing, legal coupon stacking, fuel value, ranking
- `coupon_maxxing/deals.py`, `history.py`, `page.py`: deal scan, purchase history, planner page
- `bookmarklets/`: coupon and purchase exports (`build.py` makes the `javascript:` URLs)
- `data/` and `.env` hold secrets, keys and personal data. They are git-ignored; never commit or print them.
- Never run `./km cart add` without `--dry-run` first and explicit user confirmation; the cart API only adds.
- Personal preferences belong in `data/household.json`, not in the skill or code.
- Tests: `python3 -m unittest discover -s tests -t .`
