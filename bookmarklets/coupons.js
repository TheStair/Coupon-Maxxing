/* Kroger-Maxxing coupon bookmarklet source. build.py emits two bookmarklets:
 *   "Clip + Export"  (CLIP = true):  clip every non-Boost coupon, then export
 *   "Export coupons" (CLIP = false): export only
 * Run on kroger.com's coupons page. The clipping logic mirrors the user's
 * original clip-all bookmarklet (aria-label "Clip" buttons, skip Boost-only).
 *
 * Export = card data scraped from the DOM (always) + any coupon JSON the page
 * itself loaded (re-fetched via performance resource entries, if it works).
 * Output: ~/Downloads/kroger-coupons-YYYY-MM-DD.json -> ./km coupons import
 */
(async () => {
  const CLIP = __CLIP__;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  /* The coupon card = the largest ancestor of the clip button that still holds only
     ONE clip button (closest('li,article,[class*="ard"]') only reaches the button's
     own wrapper on kroger.com, which loses the expiry date). */
  const CLIP_SEL = 'button[aria-label*="lip"]';
  const cardOf = (b) => {
    let el = b;
    while (el.parentElement && el.parentElement !== document.body &&
           el.parentElement.querySelectorAll(CLIP_SEL).length === 1) el = el.parentElement;
    return el;
  };

  /* load every coupon: scroll + "load more" until the page stops growing */
  let h = 0;
  for (let i = 0; i < 40; i++) {
    window.scrollTo(0, document.body.scrollHeight);
    await sleep(900);
    const more = [...document.querySelectorAll("button")].find((b) => /load more|show more/i.test(b.textContent));
    if (more) more.click();
    if (!more && document.body.scrollHeight === h) break;
    h = document.body.scrollHeight;
  }

  let clipped = 0, skipped = 0;
  if (CLIP) {
    for (const b of document.querySelectorAll('button[aria-label*="Clip"]')) {
      const l = b.getAttribute("aria-label") || "";
      if (/unclip|clipped/i.test(l) || b.disabled) continue;
      const c = cardOf(b);
      if (/boost/i.test(c ? c.textContent : l)) { skipped++; continue; }
      b.click();
      clipped++;
      await sleep(250 + Math.random() * 350);
    }
    await sleep(1500);
  }

  /* DOM cards, keyed off the clip buttons (clip / unclip / clipped) */
  const cards = [];
  const cardEls = [];
  const seenCards = new Set();
  for (const b of document.querySelectorAll(CLIP_SEL)) {
    const l = b.getAttribute("aria-label") || "";
    if (!/clip/i.test(l)) continue;
    const c = cardOf(b);
    if (!c || seenCards.has(c)) continue;
    seenCards.add(c);
    cardEls.push(c);
    cards.push({
      raw_text: (c.innerText || "").trim(),
      label: l,
      clipped: /unclip|clipped/i.test(l),
      boost: /boost/i.test(c.textContent || ""),
      details: null,
    });
  }

  /* Coupon details (terms: "Use up to 5 times", exact qualifying product/size,
     exclusions, pickup-only, redemption window). Opens each card's details dialog,
     reads it, closes it. Kroger's markup isn't documented, so try a few triggers and
     give up early if the first cards never open a dialog. ~1 s per coupon. */
  const DIALOG_SEL = '[role="dialog"], [aria-modal="true"], .kds-Modal, [class*="Modal"]';
  const openDialog = () => [...document.querySelectorAll(DIALOG_SEL)]
    .find((d) => d.offsetParent !== null && (d.innerText || "").trim().length > 40);
  const waitFor = async (fn, ms) => {
    for (let t = 0; t < ms; t += 100) { const v = fn(); if (v) return v; await sleep(100); }
    return null;
  };
  const triggersFor = (card) => {
    const all = [...card.querySelectorAll('button, a, [role="button"]')]
      .filter((e) => !/clip/i.test(e.getAttribute("aria-label") || "") && !/^\s*(un)?clip/i.test(e.textContent || ""));
    const named = all.filter((e) => /detail|see more|view|terms|learn more/i.test(
      (e.getAttribute("aria-label") || "") + " " + (e.textContent || "")));
    const rest = all.filter((e) => !named.includes(e) && !/shop all|add to/i.test(e.textContent || ""));
    const img = card.querySelector("img");
    return named.concat(rest.slice(0, 2), img ? [img] : []);
  };
  const closeDialog = async (dlg) => {
    const btn = [...dlg.querySelectorAll("button")].find((b) =>
      /close|dismiss/i.test((b.getAttribute("aria-label") || "") + " " + (b.textContent || "")) ||
      /^\s*[×x✕]\s*$/.test(b.textContent || ""));
    if (btn) btn.click();
    else document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    await waitFor(() => !openDialog(), 1500);
  };
  let detailsOk = 0, detailsTried = 0;
  const startUrl = location.href;
  for (let i = 0; i < cardEls.length; i++) {
    if (cards[i].boost) continue;
    if (detailsTried >= 4 && detailsOk === 0) break;      /* no trigger works: stop wasting time */
    detailsTried++;
    document.title = "Kroger-Maxxing: coupon details " + (i + 1) + "/" + cardEls.length;
    const pre = openDialog();
    if (pre) await closeDialog(pre);
    for (const trig of triggersFor(cardEls[i])) {
      trig.scrollIntoView({ block: "center" });
      trig.click();
      const dlg = await waitFor(openDialog, 2000);
      if (location.href !== startUrl) { history.back(); await sleep(1500); break; }  /* navigated away */
      if (dlg) {
        cards[i].details = dlg.innerText.trim().slice(0, 4000);
        detailsOk++;
        await closeDialog(dlg);
        break;
      }
    }
    await sleep(150);
  }
  document.title = "Kroger-Maxxing: export done";

  /* coupon JSON the page already loaded (structured data, sometimes UPC lists) */
  const ID_KEYS = ["couponId", "id", "offerId", "krogerCouponNumber", "couponNumber"];
  const DESC_KEYS = ["displayDescription", "shortDescription", "description", "title", "summary"];
  const isCoupon = (o) => o && typeof o === "object" && !Array.isArray(o) &&
    ID_KEYS.some((k) => o[k] != null) && DESC_KEYS.some((k) => o[k]);
  const countCoupons = (o, d = 0) => {
    if (d > 12 || !o || typeof o !== "object") return 0;
    if (isCoupon(o)) return 1;
    return Object.values(o).reduce((n, v) => n + countCoupons(v, d + 1), 0);
  };
  const responses = [], sources = [];
  const urls = [...new Set(performance.getEntriesByType("resource").map((e) => e.name))]
    .filter((u) => u.startsWith(location.origin) && /coupon|savings|offer/i.test(u) &&
      !/\.(js|css|png|jpe?g|svg|webp|gif|woff2?)(\?|$)/i.test(u));
  for (const u of urls) {
    try {
      const r = await fetch(u, { credentials: "include", headers: { accept: "application/json" } });
      if (!r.ok) continue;
      const data = await r.json();
      const n = countCoupons(data);
      if (n > 0) { responses.push(data); sources.push({ url: u, coupons: n }); }
    } catch (e) { /* not JSON */ }
  }

  if (!cards.length && !responses.length) {
    alert("Kroger-Maxxing: no coupons found on this page. Open Savings > Coupons and try again.");
    return;
  }
  const payload = {
    exported_at: new Date().toISOString(), origin: location.origin, page: location.pathname,
    clipped_now: clipped, skipped_boost: skipped, details_captured: detailsOk,
    details_tried: detailsTried, sources, responses, cards,
  };
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(payload)], { type: "application/json" }));
  a.download = "kroger-coupons-" + new Date().toISOString().slice(0, 10) + ".json";
  document.body.appendChild(a);
  a.click();
  a.remove();
  alert((CLIP ? "Clipped " + clipped + ", skipped " + skipped + " Boost-only. " : "") +
    "Exported " + cards.length + " coupon cards (" + detailsOk + " with details)" +
    (responses.length ? " + JSON from " + sources.length + " page request(s)" : "") +
    ". Now run: ./km coupons import");
})();
