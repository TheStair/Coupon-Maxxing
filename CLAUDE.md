# Kroger-Maxxing

Weekly Kroger grocery optimizer. The workflow lives in `.claude/skills/grocery-plan/SKILL.md`;
`./km` (package `kroger/`) is the tool layer. See README for setup.

- Stdlib-only Python; keep it that way (no pip installs).
- `kroger/api.py` Kroger public API (OAuth, products, locations, cart add)
- `kroger/coupons.py` coupon normalization, terms parsing, product matching, discount math
- `kroger/optimizer.py` size parsing, legal coupon stacking, fuel value, ranking
- `bookmarklets/` coupon export bookmarklet (`build.py` produces the `javascript:` URL)
- `data/` holds secrets/tokens/personal data — gitignored, never commit or print tokens.
- Never run `./km cart add` without `--dry-run` first and explicit user confirmation; the cart
  API only adds (no read/remove).
- Tests: `python3 -m unittest discover -s tests -t .`
