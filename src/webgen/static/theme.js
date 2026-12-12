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
    document.addEventListener("change", (ev) => {
      if (!ev.target.classList || !ev.target.classList.contains("theme-pick")) return;
      set(ev.target.value);
      apply();
      sync();
    });
  });
})();
