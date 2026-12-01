"""Render a week's plan (meals.json + cart_enriched.json) as one self-contained HTML page:
week schedule, recipe cards (links to the real sources), and a check-off shopping list
with kroger.com links. Usage: ./km page data/plans/<date>
"""
import html
import json
import re
from datetime import date
from pathlib import Path

AISLES = [
    ("Meat", r"chicken|beef|steak|meatball|pork|turkey|bacon|sausage"),
    ("Produce", r"banana|onion|pepper|asparagus|potato|clementine|salad kit|apple|grape|lettuce"),
    ("Dairy & eggs", r"milk|egg|cheese|butter|sour cream|yogurt"),
    ("Frozen", r"pizza|frozen|broccoli|fried rice|egg roll|haagen|ice cream"),
    ("Pantry", r"sauce|spaghetti|pasta|salsa|beans|corn|broth|rice|ranch|seasoning"),
    ("Drinks", r"moscato|wine|beer|soda|dr pepper|radler"),
    ("Household", r"detergent|soap|ajax|febreze|eraser|kleenex|toothpaste|colgate|tylenol"),
]


def aisle(desc):
    d = desc.lower()
    for name, pat in AISLES:
        if re.search(pat, d):
            return name
    return "Other"


def _e(s):
    return html.escape(str(s or ""))


def render(plan_dir):
    plan_dir = Path(plan_dir)
    meals = json.loads((plan_dir / "meals.json").read_text())
    items = json.loads((plan_dir / "cart_enriched.json").read_text())
    recipes = {r["id"]: r for r in meals["recipes"]}

    for i in items:
        i["url"] = re.sub(r"\?.*$", "", i.get("url") or "")
        i["aisle"] = "Stock-up deals" if i.get("need") == "stock-up" else aisle(i["description"])
        reg = i.get("regular") or 0
        i["regular_total"] = round(reg * i["quantity"], 2) if reg else None
    total = round(sum(i["net"] for i in items), 2)
    regular = round(sum(i["regular_total"] or i["net"] for i in items), 2)

    # ---- schedule
    day_rows = []
    for d in meals["days"]:
        dt = date.fromisoformat(d["date"])
        r = recipes.get(d.get("recipe") or "")
        link = (f'<a class="src" href="{_e(r["url"])}" target="_blank" rel="noopener">{_e(r["site"])} recipe ↗</a>'
                if r else "")
        kind = f'<span class="kind k-{_e((d.get("kind") or "").lower().replace(" ", "-"))}">{_e(d.get("kind"))}</span>' if d.get("kind") else ""
        lunch = f'<p class="lunch"><span>Lunch</span> {_e(d["lunch"])} (leftovers)</p>' if d.get("lunch") else ""
        dinner = (f'<h3>{_e(d["dinner"])}</h3>' if d.get("dinner") else "")
        prep = f'<p class="prep">{_e(d["prep"])}</p>' if d.get("prep") else ""
        day_rows.append(f'''
      <article class="day">
        <div class="date"><b>{dt.strftime("%a")}</b><span>{dt.strftime("%b %-d")}</span></div>
        <div class="body">{kind}{dinner}{prep}{lunch}{link}</div>
      </article>''')

    # ---- recipes
    rec_cards = []
    for r in meals["recipes"]:
        also = "".join(f'<li><a href="{_e(a["url"])}" target="_blank" rel="noopener">{_e(a["title"])} · {_e(a["site"])} ↗</a></li>'
                       for a in r.get("also", []))
        rec_cards.append(f'''
      <article class="recipe">
        <p class="site">{_e(r["site"])}</p>
        <h3><a href="{_e(r["url"])}" target="_blank" rel="noopener">{_e(r["title"])} ↗</a></h3>
        {f'<ul class="also">{also}</ul>' if also else ""}
        <div class="cols">
          <div><h4>From this cart</h4><ul>{"".join(f"<li>{_e(x)}</li>" for x in r["from_cart"])}</ul></div>
          <div><h4>Pantry</h4><ul>{"".join(f"<li>{_e(x)}</li>" for x in r["pantry"]) or "<li>Nothing extra</li>"}</ul></div>
        </div>
      </article>''')

    # ---- list
    groups = {}
    for i in items:
        groups.setdefault(i["aisle"], []).append(i)
    order = [a for a, _ in AISLES] + ["Other", "Stock-up deals"]
    list_html = []
    for g in order:
        if g not in groups:
            continue
        rows = []
        for n, i in enumerate(groups[g]):
            key = f'{i["upc"]}-{n}'
            was = (f'<s>${i["regular_total"]:.2f}</s>' if i.get("regular_total") and i["regular_total"] - i["net"] > 0.009 else "")
            tag = ""
            for c in i.get("coupons") or []:
                kind = "paper" if c.startswith("paper-") else "coupon"
                tag += f'<span class="tag {kind}">{"paper coupon" if kind == "paper" else "coupon"}</span>'
            price = "FREE" if i["net"] == 0 else f'${i["net"]:.2f}'
            rows.append(f'''
          <li>
            <input type="checkbox" id="c-{_e(key)}" data-key="{_e(key)}">
            <label for="c-{_e(key)}"><span class="q">{i["quantity"]}×</span>
              <a href="{_e(i["url"])}" target="_blank" rel="noopener">{_e(i["description"])}</a>{tag}</label>
            <span class="price"><b class="{'free' if i['net'] == 0 else ''}">{price}</b>{was}</span>
          </li>''')
        list_html.append(f'<section class="aisle"><h3>{_e(g)}</h3><ul>{"".join(rows)}</ul></section>')

    paper = "".join(f"<li>{_e(p)}</li>" for p in meals.get("paper_coupons", []))
    watch = "".join(f"<li>{_e(w)}</li>" for w in meals.get("watchlist", []))
    week = date.fromisoformat(meals["week_of"]).strftime("%b %-d")

    return TEMPLATE.format(
        title=f"Week of {week}", week=_e(week), store=_e(meals["store"]), pickup=_e(meals["pickup"]),
        total=f"{total:,.2f}", regular=f"{regular:,.2f}", saved=f"{regular - total:,.2f}",
        pct=f"{(regular - total) / regular:.0%}" if regular else "0%", n=len(items),
        days="".join(day_rows), recipes="".join(rec_cards), lists="".join(list_html),
        paper=paper, watch=watch, storage_key=f"km-{meals['week_of']}")


TEMPLATE = """<title>{title} Groceries</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,500;12..96,700&family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@500&display=swap">
<style>
/* Layout: a kitchen-fridge planner. One column of tabs; schedule as dated rows,
   recipes as cards, list grouped by store aisle with check-off boxes. */
:root {{
  --bg: #F4F7F3; --card: #FFFFFF; --fg: #17201A; --muted: #5A685F; --line: #DAE3DB;
  --accent: #2E7A4C; --accent-soft: #E3F0E7; --deal: #B23A1E; --deal-soft: #FBE9E3;
  --display: "Bricolage Grotesque", "Segoe UI", system-ui, sans-serif;
  --body: "Inter", system-ui, -apple-system, sans-serif;
  --mono: "JetBrains Mono", ui-monospace, Menlo, monospace;
}}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{
  --bg: #0F1411; --card: #161D18; --fg: #E5EDE7; --muted: #98A99E; --line: #25322A;
  --accent: #6CC690; --accent-soft: #1B2D22; --deal: #FF8466; --deal-soft: #33201B; color-scheme: dark; }} }}
:root[data-theme="dark"] {{
  --bg: #0F1411; --card: #161D18; --fg: #E5EDE7; --muted: #98A99E; --line: #25322A;
  --accent: #6CC690; --accent-soft: #1B2D22; --deal: #FF8466; --deal-soft: #33201B; color-scheme: dark; }}
* {{ box-sizing: border-box; }}
body {{ background: var(--bg); color: var(--fg); font: 15px/1.55 var(--body);
  padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)); }}
.wrap {{ max-width: 760px; margin: 0 auto; padding-block: 28px 64px; }}
header h1 {{ font: 700 clamp(30px, 6vw, 44px)/1.05 var(--display); letter-spacing: -0.02em; margin: 0; text-wrap: balance; }}
header p {{ color: var(--muted); margin: 6px 0 0; }}
.totals {{ display: flex; flex-wrap: wrap; gap: 8px 22px; margin: 18px 0 8px; font-variant-numeric: tabular-nums; }}
.totals div {{ display: grid; }}
.totals span {{ font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }}
.totals b {{ font: 600 20px var(--mono); }}
.totals .save b {{ color: var(--deal); }}
nav {{ position: sticky; top: env(safe-area-inset-top, 0px); z-index: 5; background: var(--bg);
  display: flex; gap: 6px; padding-block: 12px; border-bottom: 1px solid var(--line); margin-bottom: 18px; }}
body::before {{ content: ""; position: fixed; inset: 0 0 auto; height: env(safe-area-inset-top, 0px); z-index: 10; background: var(--bg); }}
nav a {{ text-decoration: none; color: var(--muted); font-weight: 600; padding: 7px 14px; border-radius: 999px; }}
nav a[aria-current="page"] {{ background: var(--accent); color: var(--bg); }}
nav a:focus-visible, a:focus-visible, input:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
a {{ color: var(--accent); }}
h2 {{ font: 700 22px var(--display); margin: 0 0 12px; }}
.day {{ display: grid; grid-template-columns: 64px 1fr; gap: 14px; padding: 14px 0; border-bottom: 1px solid var(--line); }}
.date {{ display: grid; align-content: start; }}
.date b {{ font: 700 20px var(--display); }}
.date span {{ color: var(--muted); font-size: 13px; }}
.body {{ min-width: 0; }}
.body h3 {{ font: 600 17px/1.3 var(--body); margin: 4px 0; text-wrap: balance; }}
.prep {{ color: var(--muted); margin: 2px 0 6px; }}
.lunch {{ margin: 4px 0; font-size: 14px; }}
.lunch span {{ font-size: 11px; text-transform: uppercase; letter-spacing: .06em; font-weight: 600; color: var(--accent); margin-right: 4px; }}
.kind {{ font-size: 11px; text-transform: uppercase; letter-spacing: .07em; font-weight: 600; padding: 2px 8px; border-radius: 4px;
  background: var(--accent-soft); color: var(--accent); }}
.k-grill {{ background: var(--deal-soft); color: var(--deal); }}
.src {{ font-size: 14px; font-weight: 500; }}
.recipes {{ display: grid; gap: 14px; }}
.recipe {{ background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 16px 18px; }}
.recipe .site {{ margin: 0; font-size: 12px; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); }}
.recipe h3 {{ font: 700 19px/1.25 var(--display); margin: 2px 0 10px; }}
.recipe h3 a {{ color: var(--fg); text-decoration: none; }}
.recipe h3 a:hover {{ color: var(--accent); }}
.recipe h4 {{ font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin: 0 0 4px; }}
.recipe .cols {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }}
.recipe ul {{ margin: 0; padding-left: 18px; }}
.also {{ margin: -4px 0 10px !important; }}
.note {{ color: var(--muted); font-size: 14px; }}
.aisle h3 {{ font: 700 15px var(--display); text-transform: uppercase; letter-spacing: .05em; color: var(--muted); margin: 22px 0 4px; }}
.aisle ul {{ list-style: none; margin: 0; padding: 0; }}
.aisle li {{ display: grid; grid-template-columns: 22px 1fr auto; gap: 10px; align-items: start; padding: 9px 0; border-bottom: 1px solid var(--line); }}
.aisle input {{ width: 18px; height: 18px; margin-top: 2px; accent-color: var(--accent); }}
.aisle label {{ min-width: 0; }}
.aisle label a {{ color: var(--fg); text-decoration: none; }}
.aisle label a:hover {{ text-decoration: underline; color: var(--accent); }}
.aisle li.done label {{ opacity: .45; text-decoration: line-through; }}
.q {{ font-family: var(--mono); font-size: 13px; color: var(--muted); margin-right: 4px; }}
.tag {{ display: inline-block; margin-left: 6px; font-size: 11px; font-weight: 600; padding: 1px 6px; border-radius: 4px; vertical-align: 1px; }}
.tag.coupon {{ background: var(--accent-soft); color: var(--accent); }}
.tag.paper {{ background: var(--deal-soft); color: var(--deal); }}
.price {{ display: grid; justify-items: end; font-family: var(--mono); font-size: 14px; font-variant-numeric: tabular-nums; }}
.price s {{ color: var(--muted); font-size: 12px; }}
.price .free {{ color: var(--deal); }}
.callouts {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; margin-top: 24px; }}
.callouts div {{ border: 1px solid var(--line); border-radius: 10px; padding: 12px 16px; background: var(--card); }}
.callouts h4 {{ margin: 0 0 6px; font: 700 15px var(--display); }}
.callouts ul {{ margin: 0; padding-left: 18px; }}
[data-view] {{ display: none; }}
[data-view].on {{ display: block; }}
@media (prefers-reduced-motion: no-preference) {{ nav a {{ transition: background .15s; }} }}
</style>

<div class="wrap">
  <header>
    <h1>Week of {week}</h1>
    <p>{store} · pickup {pickup} · 7 dinners, work lunches from leftovers</p>
    <div class="totals">
      <div><span>You pay (est.)</span><b>${total}</b></div>
      <div><span>Regular price</span><b>${regular}</b></div>
      <div class="save"><span>Saved</span><b>${saved} · {pct}</b></div>
      <div><span>Items</span><b>{n}</b></div>
    </div>
  </header>
  <nav aria-label="Sections">
    <a href="#week">Week</a><a href="#recipes">Recipes</a><a href="#list">Shopping list</a>
  </nav>

  <section data-view="week" id="v-week"><h2>Dinners &amp; lunches</h2>{days}</section>

  <section data-view="recipes" id="v-recipes">
    <h2>Recipes</h2>
    <p class="note">Every recipe links to its original source. Open the link for full steps.</p>
    <div class="recipes">{recipes}</div>
  </section>

  <section data-view="list" id="v-list">
    <h2>Shopping list</h2>
    <p class="note">Tap an item to open it on kroger.com. Checkmarks are saved in this browser.</p>
    {lists}
    <div class="callouts">
      <div><h4>Hand over at pickup</h4><ul>{paper}</ul></div>
      <div><h4>Watching for deals</h4><ul>{watch}</ul></div>
    </div>
  </section>
</div>

<script>
(function () {{
  var KEY = "{storage_key}", views = ["week", "recipes", "list"];
  function show() {{
    var v = (location.hash || "#week").slice(1);
    if (views.indexOf(v) < 0) v = "week";
    views.forEach(function (n) {{
      document.getElementById("v-" + n).classList.toggle("on", n === v);
      var a = document.querySelector('nav a[href="#' + n + '"]');
      if (n === v) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    }});
  }}
  window.addEventListener("hashchange", show); show();
  var saved = {{}};
  try {{ saved = JSON.parse(localStorage.getItem(KEY) || "{{}}"); }} catch (e) {{}}
  document.querySelectorAll(".aisle input[type=checkbox]").forEach(function (cb) {{
    var li = cb.closest("li");
    cb.checked = !!saved[cb.dataset.key]; li.classList.toggle("done", cb.checked);
    cb.addEventListener("change", function () {{
      saved[cb.dataset.key] = cb.checked; li.classList.toggle("done", cb.checked);
      try {{ localStorage.setItem(KEY, JSON.stringify(saved)); }} catch (e) {{}}
    }});
  }});
}})();
</script>
"""
