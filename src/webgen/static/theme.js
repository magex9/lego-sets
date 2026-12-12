/* Colour theme: Auto / Light / Dark, a few fun LEGO-theme looks, or "match each set".
   Loaded in <head> (not deferred) so the page never flashes the wrong theme.
   The choice is shared by every page (localStorage "lego-theme"). */
(() => {
  const KEY = "lego-theme";
  const FUN = { starwars: "Star Wars", batman: "Batman", friends: "Friends", hp: "Harry Potter" };
  const root = document.documentElement;
  const dark = window.matchMedia("(prefers-color-scheme: dark)");

  const get = () => { try { return localStorage.getItem(KEY) || "auto"; } catch { return "auto"; } };
  const set = (v) => { try { localStorage.setItem(KEY, v); } catch { /* private mode */ } };

  function resolve(choice) {
    if (choice === "match") choice = root.dataset.lego || "auto";   // data-lego: set pages only
    if (choice === "auto") return dark.matches ? "dark" : "light";
    return choice;
  }
  function apply() { root.dataset.theme = resolve(get()); }

  const fromUrl = new URLSearchParams(location.search).get("theme");   // ?theme=batman
  if (fromUrl && /^(auto|light|dark|match|starwars|batman|friends|hp)$/.test(fromUrl)) set(fromUrl);

  apply();
  dark.addEventListener("change", apply);
  window.addEventListener("storage", (ev) => { if (ev.key === KEY) { apply(); sync(); } });

  function sync() { document.querySelectorAll(".theme-pick").forEach((s) => { s.value = get(); }); }

  // a <select> in every .theme-slot in the page header
  document.addEventListener("DOMContentLoaded", () => {
    const fun = Object.entries(FUN).map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
    document.querySelectorAll(".theme-slot").forEach((slot) => {
      slot.innerHTML = `<label class="theme-label"><span>Theme</span>
        <select class="theme-pick" aria-label="Colour theme">
          <optgroup label="Simple"><option value="auto">Auto (system)</option>
            <option value="light">Light</option><option value="dark">Dark</option></optgroup>
          <optgroup label="Fun"><option value="match">Match each set</option>${fun}</optgroup>
        </select></label>`;
    });
    sync();
    colourCards();
    document.addEventListener("change", (ev) => {
      if (!ev.target.classList || !ev.target.classList.contains("theme-pick")) return;
      set(ev.target.value);
      apply();
      sync();
    });
  });

  /* hover card for the header's colour squares (generate.colour_studs puts the facts in data-*):
     one floating card, so the row's overflow can't clip it. Hover, focus or tap. */
  function colourCards() {
    const tiles = document.querySelectorAll(".colour-studs i");
    if (!tiles.length) return;
    const card = document.createElement("div");
    card.className = "colour-card";
    card.hidden = true;
    document.body.appendChild(card);
    const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
    let cur = null;
    function show(t) {
      cur = t;
      const d = t.dataset, row = (k, v) => v ? `<dt>${k}</dt><dd>${v}</dd>` : "";
      card.innerHTML = `<div class="cc-head"><span class="cc-sw" style="background:${esc(d.hex)}"></span>
          <div><b>${esc(d.n)}</b><small>${esc(d.hex.toUpperCase())}${/^trans/i.test(d.n) ? " · see-through" : ""}</small></div></div>
        <dl>${row("Pieces", `${Number(d.q).toLocaleString()} <small>(${esc(d.pct)}% of the set)</small>`)}
          ${row("Rank", `${esc(d.r)} colours`)}
          ${row("Part kinds", esc(d.k))}
          ${row("Most used", esc(d.top))}
          ${d.bags ? row("In bags", esc(d.bags)) : ""}
          ${+d.sp ? row("Spares", `${esc(d.sp)} extra`) : ""}</dl>`;
      card.hidden = false;
      const r = t.getBoundingClientRect(), w = card.offsetWidth;
      card.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, r.left + r.width / 2 - w / 2))}px`;
      card.style.top = `${r.bottom + 8}px`;
    }
    const hide = () => { cur = null; card.hidden = true; };
    tiles.forEach((t) => {
      t.addEventListener("mouseenter", () => show(t));
      t.addEventListener("mouseleave", hide);
      t.addEventListener("focus", () => show(t));
      t.addEventListener("blur", hide);
      t.addEventListener("click", (ev) => { ev.stopPropagation(); cur === t ? hide() : show(t); });   // touch
    });
    document.addEventListener("click", hide);
    window.addEventListener("scroll", hide, { passive: true });
  }
})();
