/* Kroger-Maxxing: export purchase history.
 * Run on kroger.com > Account > Purchases (kroger.com/mypurchases) while signed in.
 * Collects, in order of preference:
 *   1. receipt JSON from the purchases API the page uses (summary -> details),
 *   2. any purchase/receipt JSON the page already loaded (performance entries),
 *   3. the page's visible text (fallback; open a receipt's details first for items).
 * Output: ~/Downloads/kroger-purchases-YYYY-MM-DD.json -> ./km history import
 */
(async () => {
  const getJson = async (url, opts) => {
    try {
      const r = await fetch(url, Object.assign({ credentials: "include",
        headers: { accept: "application/json", "content-type": "application/json" } }, opts || {}));
      if (!r.ok) return { url, status: r.status };
      return { url, status: r.status, data: await r.json() };
    } catch (e) { return { url, error: String(e) }; }
  };
  const out = { exported_at: new Date().toISOString(), origin: location.origin,
    page: location.pathname, attempts: [], summaries: [], details: [], page_json: [], page_text: "" };

  /* 1. purchases API (best effort; endpoints may change) */
  const summary = await getJson(location.origin + "/mypurchases/api/v1/receipt/summary/by-user-id");
  out.attempts.push({ url: summary.url, status: summary.status, error: summary.error });
  if (summary.data) {
    out.summaries.push(summary.data);
    const list = Array.isArray(summary.data) ? summary.data : (summary.data.data || summary.data.receipts || []);
    const keys = list.map((r) => r.receiptId || r).filter(Boolean);
    for (let i = 0; i < keys.length; i += 10) {
      const d = await getJson(location.origin + "/mypurchases/api/v1/receipt/details",
        { method: "POST", body: JSON.stringify(keys.slice(i, i + 10)) });
      out.attempts.push({ url: d.url, status: d.status, error: d.error, batch: i });
      if (d.data) out.details.push(d.data);
    }
  }

  /* 2. JSON the page itself loaded */
  const urls = [...new Set(performance.getEntriesByType("resource").map((e) => e.name))]
    .filter((u) => u.startsWith(location.origin) && /purchase|receipt|order|transaction/i.test(u) &&
      !/\.(js|css|png|jpe?g|svg|webp|gif|woff2?)(\?|$)/i.test(u));
  for (const u of urls) {
    const r = await getJson(u);
    out.attempts.push({ url: u, status: r.status, error: r.error, how: "page-resource" });
    if (r.data) out.page_json.push({ url: u, data: r.data });
  }

  /* 3. visible text */
  out.page_text = (document.querySelector("main") || document.body).innerText.slice(0, 500000);

  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(out)], { type: "application/json" }));
  a.download = "kroger-purchases-" + new Date().toISOString().slice(0, 10) + ".json";
  document.body.appendChild(a);
  a.click();
  a.remove();
  alert("Kroger-Maxxing: purchases export - " + out.details.length + " receipt detail batch(es), " +
    out.page_json.length + " page JSON response(s). Now tell Claude / run ./km history import");
})();
