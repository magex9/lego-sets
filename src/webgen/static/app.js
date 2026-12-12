/* Renders the per-set section pages from window.SET (sets/<n>/data.js).
   Progress (ticks, current slide) is kept in localStorage, per set. */
(function () {
  "use strict";
  const S = window.SET;
  const app = document.getElementById("app");
  const P = S.parts;

  // ------------------------------------------------------------ helpers
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const store = {
    k: (k) => `lego:${S.num}:${k}`,
    get(k, d) { try { const v = JSON.parse(localStorage.getItem(this.k(k))); return v ?? d; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(this.k(k), JSON.stringify(v)); } catch { /* private mode */ } },
  };
  const part = (eid) => P[eid] || { n: `Element ${eid}`, c: null };
  const sw = (c) => c ? `<span class="swatch" style="background:${esc(S.colours[c] || "#ccc")}"></span>` : "";
  const picOf = (eid) => part(eid).hi || part(eid).img;   // sharp Rebrickable picture, else the booklet's
  const pimg = (eid, cls = "pimg") => picOf(eid)
    ? `<img class="${cls}" loading="lazy" src="${esc(picOf(eid))}" alt="">` : `<span class="${cls}"></span>`;
  const isBag = (k) => /^\d+(\+\d+)*$/.test(k);   // "3", or "3+4" for bags opened together
  const bagLabel = (k) => isBag(k) ? (k.includes("+") ? `Bags ${k.replace(/\+/g, " + ")}` : `Bag ${k}`)
    : ({ main: "Build", minifig: "Minifigure parts", extra: "Extras / spares" }[k] || k);
  const shortName = (n) => n.replace(/\s*\[[^\]]*\]/g, "").replace(/\s+/g, " ").trim();
  const lcMark = (p) => p[2] ? ` <span class="lc" title="Uncertain match: check the picture in the booklet">?</span>` : "";
  const sum = (a) => a.reduce((x, y) => x + y, 0);
  const matches = (eid, q) => {
    if (!q) return true;
    const p = part(eid);
    return `${p.n} ${p.c || ""} ${p.bl || ""} ${eid} ${p.d || ""}`.toLowerCase().includes(q);
  };
  const colourOrder = (a, b) => (part(a).c || "~").localeCompare(part(b).c || "~") || part(a).n.localeCompare(part(b).n);

  // ------------------------------------------------------------ part zoom (click a picture)
  /* Size gauge: the booklet's parts index draws every piece at one scale (about 0.8 pt per mm),
     and part.sz is its picture's size there in pt. The sharp pictures are fitted to a square
     frame, so their longer side stands for the longer side of the booklet picture. */
  const REF = { src: "../../assets/ref-2x4.png", w: 36.2, h: 26.8 };   // a 2x4 brick in the index
  const PT_PER_CM = 8;
  let zoomDlg = null;
  function gaugeHtml(eid) {
    const p = part(eid);
    if (!p.sz) return "";
    const [w, h] = p.sz;
    const side = p.hi ? Math.max(w, h) : null;            // square frame of the sharp picture
    const k = Math.min(3.2, 230 / Math.max(side || w, REF.w));   // px per pt
    const px = (v) => `${Math.round(v * k)}px`;
    const piece = p.hi ? `<img src="${esc(p.hi)}" alt="" style="width:${px(side)};height:${px(side)}">`
      : `<img src="${esc(p.img)}" alt="" style="width:${px(w)};height:${px(h)}">`;
    return `<div class="gauge">
      <h3>Real size, compared</h3>
      <div class="gauge-row">
        <figure>${piece}<figcaption>This piece</figcaption></figure>
        <figure><img src="${REF.src}" alt="" style="width:${px(REF.w)};height:${px(REF.w)}"><figcaption>2×4 brick</figcaption></figure>
      </div>
      <div class="ruler" style="width:${px(PT_PER_CM)}"></div><span class="muted small">1 cm</span>
      <p class="muted small">Both drawn at the same scale (a 2×4 brick is 32 × 16 mm, 9.6 mm tall).
        Approximate: worked out from the booklet's parts list.</p>
    </div>`;
  }
  /* list: the element IDs shown on the page, for ← → ; where(eid): extra HTML, e.g. which bags */
  function zoomPart(eid, list = [eid], where = () => "") {
    if (!zoomDlg) {
      zoomDlg = document.createElement("dialog");
      zoomDlg.className = "zoom";
      document.body.appendChild(zoomDlg);
      zoomDlg.addEventListener("click", (ev) => {
        if (ev.target === zoomDlg) zoomDlg.close();                 // click on the backdrop
        const pic = ev.target.closest(".zoom-pic");
        if (pic) {                                                   // zoom in on the spot clicked
          const r = pic.getBoundingClientRect(), fx = (ev.clientX - r.left) / r.width, fy = (ev.clientY - r.top) / r.height;
          pic.classList.toggle("big");
          pic.scrollLeft = fx * pic.scrollWidth - (ev.clientX - r.left);
          pic.scrollTop = fy * pic.scrollHeight - (ev.clientY - r.top);
        }
        const nav = ev.target.closest("[data-go]");
        if (nav) zoomDlg.go(+nav.dataset.go);
        if (ev.target.closest(".zclose")) zoomDlg.close();
      });
      zoomDlg.addEventListener("keydown", (ev) => {
        if (ev.key === "ArrowLeft") zoomDlg.go(-1);
        if (ev.key === "ArrowRight") zoomDlg.go(1);
      });
    }
    const show = (id) => {
      const p = part(id), i = list.indexOf(id);
      const ids = [p.c && `${sw(p.c)} ${esc(p.c)}`, `Element ${esc(id)}`, p.d && `Design ${esc(p.d)}`].filter(Boolean);
      zoomDlg.innerHTML = `
        <button class="zclose" title="Close (Esc)" aria-label="Close">✕</button>
        <div class="zoom-body">
          <div class="zoom-pic" title="Click to zoom in or out">${picOf(id)
            ? `<img src="${esc(picOf(id))}" alt="${esc(p.n)}">` : `<span class="muted">No picture</span>`}</div>
          <div class="zoom-info">
            <h2>${esc(shortName(p.n))}</h2>
            <p class="zoom-ids">${ids.join(" · ")}</p>
            ${where(id)}
            ${gaugeHtml(id)}
            ${p.hi && p.img ? `<p class="zoom-book"><img src="${esc(p.img)}" alt=""><span class="muted small">As drawn in the booklet</span></p>` : ""}
          </div>
        </div>
        ${list.length > 1 ? `<div class="zoom-nav">
          <button data-go="-1" ${i <= 0 ? "disabled" : ""}>‹ Prev</button>
          <span class="muted small">${i + 1} of ${list.length}</span>
          <button data-go="1" ${i >= list.length - 1 ? "disabled" : ""}>Next ›</button></div>` : ""}`;
      zoomDlg.go = (d) => { const j = list.indexOf(id) + d; if (j >= 0 && j < list.length) show(list[j]); };
    };
    show(eid);
    if (!zoomDlg.open) zoomDlg.showModal();
  }

  // ------------------------------------------------------------ instructions slideshow
  function instructions() {
    const slides = S.slides;
    if (!slides.length) { app.innerHTML = `<p class="empty">No steps were found in this booklet.</p>`; return; }
    const clamp = (n) => Math.max(0, Math.min(slides.length - 1, n));
    const fromHash = parseInt(location.hash.slice(1), 10);
    let i = clamp(Number.isFinite(fromHash) ? fromHash - 1 : store.get("slide", 0));
    let showParts = store.get("parts", window.innerWidth > 900);
    const steps = slides.filter((s) => s.t === "step").length;
    const bagStarts = slides.map((s, n) => [s, n]).filter(([s]) => s.t === "bag");

    app.innerHTML = `
      <div class="show-top">
        <button id="prev" title="Previous (←)">‹ Prev</button>
        <button id="next" class="primary" title="Next (→ or space)">Next ›</button>
        <span class="pos" id="pos"></span>
        ${bagStarts.length ? `<select id="bagsel" title="Jump to bag">${bagStarts.map(([s, n]) =>
          `<option value="${n}">${esc(bagLabel(s.bag))}</option>`).join("")}</select>` : ""}
        <span class="grow"></span>
        <button id="pg" class="pg" title="Show the whole booklet page (F)"></button>
        <button id="ptoggle" title="Parts for this step (P)">Parts</button>
      </div>
      <div class="show-mid">
        <div class="stage" id="stage"></div>
        <aside class="panel" id="panel"></aside>
      </div>
      <div class="strip" id="strip" aria-label="Coming up"></div>
      <div class="pageview" id="pageview" hidden></div>`;
    const $ = (id) => document.getElementById(id);

    // full booklet page behind a slide (rendered by generate.py: page_file)
    const pageImg = (s) => `pages/k${s.pdf}_p${String(s.page).padStart(3, "0")}.jpg`;
    const bagOf = (s) => S.bags.find((b) => b.key === s.bag);
    const title = (s) => s.t === "bag" ? bagLabel(s.bag) : `Step ${s.step}${s.sub ? "." + s.sub : ""}`;
    const stepNo = (n) => slides.slice(0, n + 1).filter((s) => s.t === "step").length;

    function stage(s) {
      if (s.t === "bag") {
        const loose = s.loose.length ? `<p class="muted">Also take out:</p><div class="loose">${s.loose.map((p) =>
          `<div>${pimg(p[0])}<b>${p[1]}×</b></div>`).join("")}</div>` : "";
        const bag = bagOf(s);
        const all = bag && bag.parts.length ? `<p class="muted">In this bag:</p><div class="loose all">${bag.parts.map((p) =>
          `<div title="${esc(part(p[0]).n)} · ${esc(part(p[0]).c || "")}">${pimg(p[0])}<b>${p[1]}×</b></div>`).join("")}</div>` : "";
        return `<div class="bagcard"><div class="bagnum">${esc(s.bag)}</div>
          <h2>Open ${esc(bagLabel(s.bag))}</h2>
          <p class="muted">${bag ? `${bag.pieces} pieces · ${bag.parts.length} kinds` : ""}</p>${loose}${all}</div>`;
      }
      return `<img class="main" src="${esc(s.img)}" alt="${esc(title(s))}">
        <span class="badge">${esc(bagLabel(s.bag))} · ${esc(title(s))}${s.x > 1 ? ` · build ${s.x}×` : ""}</span>
        <button class="nav prev" aria-label="Previous">‹</button><button class="nav next" aria-label="Next">›</button>`;
    }

    function panel(s) {
      const bag = s.t === "bag" ? bagOf(s) : null;
      const list = bag ? bag.parts : s.t === "bag" ? s.loose : s.parts;
      if (!list.length) return `<h3>${esc(title(s))}</h3><p class="muted small">No new parts in this step.</p>`;
      return `<h3>${esc(title(s))} · ${sum(list.map((p) => p[1]))} pcs</h3><ul>${list.map((p) =>
        `<li>${pimg(p[0])}<b>${p[1]}×</b><span>${esc(shortName(part(p[0]).n))}${lcMark(p)}<br>
         <span class="muted">${sw(part(p[0]).c)} ${esc(part(p[0]).c || "")}</span></span></li>`).join("")}</ul>`;
    }

    function strip() {
      const from = Math.max(0, i - 1), to = Math.min(slides.length, i + 16);
      let html = "";
      for (let n = from; n < to; n++) {
        const s = slides[n];
        const cls = n === i ? "cur" : n < i ? "past" : "";
        html += s.t === "bag"
          ? `<button class="bag ${cls}" data-n="${n}" title="${esc(bagLabel(s.bag))}">${esc(bagLabel(s.bag))}</button>`
          : `<button class="${cls}" data-n="${n}" title="${esc(title(s))}"><img loading="lazy" src="${esc(s.img)}" alt=""><span>${esc(title(s))}</span></button>`;
      }
      if (to < slides.length) html += `<span class="label">${slides.length - to} more</span>`;
      return html;
    }

    function render() {
      const s = slides[i];
      $("stage").innerHTML = stage(s);
      $("panel").innerHTML = panel(s);
      $("panel").hidden = !showParts;
      $("strip").innerHTML = strip();
      $("pos").textContent = `${title(s)}  ·  ${s.t === "bag" ? Math.min(steps, stepNo(i) + 1) : stepNo(i)} / ${steps}`;
      $("pg").textContent = `${S.books > 1 ? `Book ${s.pdf}, ` : ""}page ${s.page} ⤢`;
      if (!$("pageview").hidden) pageview(true);
      $("prev").disabled = i === 0;
      $("next").disabled = i === slides.length - 1;
      if ($("bagsel")) {
        let cur = 0;
        bagStarts.forEach(([, n]) => { if (n <= i) cur = n; });
        $("bagsel").value = cur;
      }
      store.set("slide", i);
      history.replaceState(null, "", `#${i + 1}`);
      for (const n of [i + 1, i + 2]) {        // preload what's next
        if (slides[n] && slides[n].img) new Image().src = slides[n].img;
      }
    }
    function pageview(open) {
      const v = $("pageview"), s = slides[i];
      v.hidden = !open;
      if (!open) return;
      v.innerHTML = `<div class="pv-top"><b>${S.books > 1 ? `Book ${s.pdf}, ` : ""}Page ${s.page}</b>
          <span class="muted small">${esc(title(s))}</span><span class="grow"></span>
          <a href="${esc(pageImg(s))}" target="_blank" rel="noopener">Open image</a>
          <button id="pvclose" title="Close (Esc or F)">✕</button></div>
        <img src="${esc(pageImg(s))}" alt="Booklet page ${s.page}">`;
    }
    const go = (n) => { const m = clamp(n); if (m !== i) { i = m; render(); } };

    $("prev").onclick = () => go(i - 1);
    $("next").onclick = () => go(i + 1);
    $("ptoggle").onclick = () => { showParts = !showParts; store.set("parts", showParts); render(); };
    if ($("bagsel")) $("bagsel").onchange = (ev) => go(+ev.target.value);
    $("pg").onclick = () => pageview($("pageview").hidden);
    $("pageview").onclick = (ev) => { if (ev.target.id === "pvclose" || ev.target.id === "pageview") pageview(false); };
    $("strip").onclick = (ev) => { const b = ev.target.closest("button"); if (b) go(+b.dataset.n); };
    $("stage").onclick = (ev) => {
      if (ev.target.closest(".nav.prev")) go(i - 1);
      else if (ev.target.closest(".nav.next")) go(i + 1);
    };
    document.addEventListener("keydown", (ev) => {
      if (ev.target.matches("input, select, textarea")) return;
      if (ev.key === "Escape" && !$("pageview").hidden) { pageview(false); return; }
      if (ev.key.toLowerCase() === "f") { pageview($("pageview").hidden); return; }
      if (ev.key === "ArrowRight" || ev.key === " " || ev.key === "PageDown") { go(i + 1); ev.preventDefault(); }
      else if (ev.key === "ArrowLeft" || ev.key === "PageUp") { go(i - 1); ev.preventDefault(); }
      else if (ev.key === "Home") go(0);
      else if (ev.key === "End") go(slides.length - 1);
      else if (ev.key.toLowerCase() === "p") $("ptoggle").click();
    });
    let tx = null;
    $("stage").addEventListener("touchstart", (ev) => { tx = ev.touches[0].clientX; }, { passive: true });
    $("stage").addEventListener("touchend", (ev) => {
      if (tx === null) return;
      const dx = ev.changedTouches[0].clientX - tx;
      if (Math.abs(dx) > 50) go(i + (dx < 0 ? 1 : -1));
      tx = null;
    });
    render();
  }

  // ------------------------------------------------------------ quick checklist (paper saver)
  function quick() {
    const opts = Object.assign({ pics: true, names: true, extras: true, col: 150 }, store.get("qc-opts", {}));
    const done = store.get("qc", {});
    const pieces = (bags) => sum(bags.map((b) => b.pieces));

    function render() {
      const bags = S.bags.filter((b) => opts.extras || (isBag(b.key) || b.key === "main"));
      const kinds = sum(bags.map((b) => b.parts.length));
      app.className = `app-checklist-short${opts.pics ? "" : " no-pics"}${opts.names ? "" : " no-names"}`;
      app.style.setProperty("--qc-col", `${opts.names ? opts.col : 92}px`);
      app.innerHTML = `
        <div class="toolbar no-print">
          <button class="primary" id="print">Print</button>
          <label><input type="checkbox" id="o-pics" ${opts.pics ? "checked" : ""}> Pictures</label>
          <label><input type="checkbox" id="o-names" ${opts.names ? "checked" : ""}> Names</label>
          <label><input type="checkbox" id="o-extras" ${opts.extras ? "checked" : ""}> Minifig &amp; extra parts</label>
          <label>Columns <select id="o-col">
            ${[[190, "Fewer"], [150, "Normal"], [125, "More"]].map(([v, t]) =>
              `<option value="${v}" ${opts.col === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>
          <span class="grow"></span>
          <button id="reset">Clear ticks</button>
        </div>
        <div class="qc-head"><h1>${esc(S.name)} #${esc(S.num)}</h1>
          <span class="muted small">${pieces(bags).toLocaleString()} pieces · ${kinds} part types · grouped by bag, sorted by colour</span></div>
        ${bags.map((b) => `
          <section class="qc-bag"><h2>${esc(b.label)} <span>${b.pieces} pcs · ${b.parts.length} types</span></h2>
            <div class="qc-grid">${b.parts.map(([eid, q]) => {
              const p = part(eid), key = `${b.key}:${eid}`;
              return `<div class="qc${done[key] ? " done" : ""}" data-k="${key}" title="${esc(p.c || "")} ${esc(p.n)}">
                <span class="box"></span>${pimg(eid, "")}<b>${q}×</b>
                <span class="nm">${sw(p.c)} ${esc(shortName(p.n))}</span><span class="id">${eid}</span></div>`;
            }).join("")}</div></section>`).join("")}`;
      document.getElementById("print").onclick = () => window.print();
      document.getElementById("reset").onclick = () => {
        if (confirm("Clear all ticks on this checklist?")) { for (const k in done) delete done[k]; store.set("qc", done); render(); }
      };
      for (const k of ["pics", "names", "extras"]) {
        document.getElementById(`o-${k}`).onchange = (ev) => { opts[k] = ev.target.checked; store.set("qc-opts", opts); render(); };
      }
      document.getElementById("o-col").onchange = (ev) => { opts.col = +ev.target.value; store.set("qc-opts", opts); render(); };
    }
    app.addEventListener("click", (ev) => {
      const c = ev.target.closest(".qc");
      if (!c) return;
      const k = c.dataset.k;
      done[k] = !done[k];
      if (!done[k]) delete done[k];
      c.classList.toggle("done", !!done[k]);
      store.set("qc", done);
    });
    render();
  }

  // ------------------------------------------------------------ full checklist
  function full() {
    const done = store.get("full", {});
    let q = "", hideDone = store.get("full-hide", false);
    const open = store.get("full-open", {});

    // steps with parts, grouped by bag (document order), then minifig / extra parts
    const groups = [];
    S.slides.forEach((s, n) => {
      if (s.t !== "step" || !s.parts.length) return;
      let g = groups[groups.length - 1];
      if (!g || g.key !== s.bag) groups.push(g = { key: s.bag, rows: [] });
      g.rows.push({ id: `s${n}`, n, s, parts: s.parts });
    });
    for (const b of S.bags) {
      if (b.key === "minifig" || b.key === "extra") {
        groups.push({ key: b.key, rows: [{ id: b.key, parts: b.parts }] });
      }
    }
    // pieces counted only at the bag start ("+ loose parts" not used by any step)
    const stepTotals = {};
    groups.forEach((g) => g.rows.forEach((r) => r.parts.forEach((p) => {
      const k = `${g.key}:${p[0]}`; stepTotals[k] = (stepTotals[k] || 0) + p[1];
    })));
    for (const b of S.bags) {
      const g = groups.find((x) => x.key === b.key);
      if (!g) continue;
      const loose = b.parts.map(([eid, qty]) => [eid, qty - (stepTotals[`${b.key}:${eid}`] || 0)]).filter((p) => p[1] > 0);
      if (loose.length) g.rows.unshift({ id: `L${b.key}`, loose: true, parts: loose });
    }

    const key = (r, eid) => `${r.id}:${eid}`;
    const count = (rows) => {
      let all = 0, got = 0;
      rows.forEach((r) => r.parts.forEach((p) => { all += p[1]; if (done[key(r, p[0])]) got += p[1]; }));
      return [got, all];
    };
    const allRows = groups.flatMap((g) => g.rows);

    function row(r) {
      const parts = r.parts.filter((p) => matches(p[0], q));
      if (!parts.length) return "";
      const head = r.s ? `Step ${r.s.step}${r.s.sub ? "." + r.s.sub : ""}${r.s.x > 1 ? ` (build ${r.s.x}×)` : ""}
            <span class="muted small">· ${S.books > 1 ? `book ${r.s.book}, ` : ""}page ${r.s.page}</span>`
        : r.loose ? "Loose parts at the start of the bag" : bagLabel(r.id);
      const thumb = r.s && r.s.img ? `<a class="thumb" href="instructions.html#${r.n + 1}" title="Open in instructions">
            <img loading="lazy" src="${esc(r.s.img)}" alt=""></a>` : "<div></div>";
      const alldone = r.parts.every((p) => done[key(r, p[0])]);
      return `<div class="fstep${alldone ? " alldone" : ""}">${thumb}<div><div class="sh">${head}</div>
        <table class="parts"><thead><tr><th></th><th></th><th>Qty</th><th>Part</th><th>Colour</th><th class="col-ids">Element</th><th class="col-ids">Design</th></tr></thead><tbody>
        ${parts.map((p) => {
          const pt = part(p[0]), k = key(r, p[0]);
          const bl = pt.bl && pt.bl !== pt.c ? ` <span class="muted small">(BrickLink: ${esc(pt.bl)})</span>` : "";
          return `<tr class="${done[k] ? "done" : ""}"><td><input type="checkbox" data-k="${k}" ${done[k] ? "checked" : ""} aria-label="done"></td>
            <td>${pimg(p[0])}</td><td class="q">${p[1]}×</td><td>${esc(pt.n)}${lcMark(p)}</td>
            <td>${sw(pt.c)} ${esc(pt.c || "")}${bl}</td><td class="col-ids">${p[0]}</td><td class="col-ids">${esc(pt.d || "")}</td></tr>`;
        }).join("")}</tbody></table></div></div>`;
    }

    app.innerHTML = `
      <div class="toolbar no-print">
        <input type="search" id="q" placeholder="Find a part (name, colour, ID)…" size="30">
        <label><input type="checkbox" id="hide" ${hideDone ? "checked" : ""}> Hide ticked</label>
        <button id="expand">Expand all</button><button id="collapse">Collapse all</button>
        <span class="grow"></span>
        <span id="tot" class="small"></span><div class="progress"><i id="bar"></i></div>
        <button id="print">Print</button><button id="reset">Clear ticks</button>
      </div>
      <div id="list"></div>`;
    const list = document.getElementById("list");

    function render() {
      list.className = hideDone ? "hide-done" : "";
      list.innerHTML = groups.map((g) => {
        const body = g.rows.map(row).join("");
        if (!body) return "";
        const [got, all] = count(g.rows);
        const isOpen = q || open[g.key] !== false;
        return `<details class="fbag" data-g="${esc(g.key)}" ${isOpen ? "open" : ""}><summary>${esc(bagLabel(g.key))}
          <span class="muted small">${got} / ${all} pcs</span><div class="progress"><i style="width:${all ? 100 * got / all : 0}%"></i></div></summary>
          ${body}</details>`;
      }).join("") || `<p class="empty">No parts match “${esc(q)}”.</p>`;
      totals();
    }
    function totals() {
      const [got, all] = count(allRows);
      document.getElementById("tot").textContent = `${got.toLocaleString()} / ${all.toLocaleString()} pieces`;
      document.getElementById("bar").style.width = `${all ? 100 * got / all : 0}%`;
    }

    list.addEventListener("change", (ev) => {
      const k = ev.target.dataset.k;
      if (!k) return;
      if (ev.target.checked) done[k] = 1; else delete done[k];
      store.set("full", done);
      ev.target.closest("tr").classList.toggle("done", ev.target.checked);
      const g = ev.target.closest("details");
      const grp = groups.find((x) => x.key === g.dataset.g);
      const [got, all] = count(grp.rows);
      g.querySelector("summary .small").textContent = `${got} / ${all} pcs`;
      g.querySelector("summary .progress i").style.width = `${all ? 100 * got / all : 0}%`;
      const st = ev.target.closest(".fstep");
      st.classList.toggle("alldone", [...st.querySelectorAll("input")].every((x) => x.checked));
      totals();
    });
    list.addEventListener("toggle", (ev) => {
      if (q || !ev.target.dataset.g) return;
      open[ev.target.dataset.g] = ev.target.open;
      store.set("full-open", open);
    }, true);
    document.getElementById("q").oninput = (ev) => { q = ev.target.value.trim().toLowerCase(); render(); };
    document.getElementById("hide").onchange = (ev) => { hideDone = ev.target.checked; store.set("full-hide", hideDone); render(); };
    const setAll = (v) => { groups.forEach((g) => { open[g.key] = v; }); store.set("full-open", open); render(); };
    document.getElementById("expand").onclick = () => setAll(true);
    document.getElementById("collapse").onclick = () => setAll(false);
    document.getElementById("print").onclick = () => { list.querySelectorAll("details").forEach((d) => { d.open = true; }); window.print(); };
    document.getElementById("reset").onclick = () => {
      if (confirm("Clear all ticks on the full checklist?")) { for (const k in done) delete done[k]; store.set("full", done); render(); }
    };
    render();
  }

  // ------------------------------------------------------------ re-bag sorter
  /* Pieces are grouped by up to three keys, in the order picked (colour family, size class, style),
     e.g. colour → size → style for a colourful Friends set, size → style → colour for an all-black
     Batman one. The wizard recommends an order from the set's colour mix and then walks through the
     first key's groups one pile at a time. */
  function rebag() {
    const done = store.get("rebag", {});
    const G = S.groups || { size: [], sizeHint: [], style: [], colour: [] };
    const view = store.get("rebag-view", {});          // {order, wiz: null | -1 (intro) | step}
    let q = "", pick = null, onlyBag = null, hideDone = store.get("rebag-hide", false);

    // element -> [[bag, qty], ...]
    const dests = {};
    for (const b of S.bags) for (const [eid, qty] of b.parts) (dests[eid] = dests[eid] || []).push([b.key, qty]);
    const eids = Object.keys(dests);
    const k = (eid, bag) => `${eid}:${bag}`;
    // with a bag selected, everything (counts, groups, "sorted") is about that bag only
    const inBag = (eid) => !onlyBag || dests[eid].some(([b]) => b === onlyBag);
    const qtyHere = (eid) => onlyBag ? (dests[eid].find(([b]) => b === onlyBag) || [0, 0])[1]
      : sum(dests[eid].map((d) => d[1]));
    const qtyDone = (eid) => sum(dests[eid].filter(([b]) => (!onlyBag || b === onlyBag) && done[k(eid, b)]).map((d) => d[1]));
    const rowDone = (eid) => onlyBag ? !!done[k(eid, onlyBag)] : dests[eid].every(([b]) => done[k(eid, b)]);

    // the three ways to group: value of a piece, and the order of the values
    const famOf = (c) => (S.families || {})[c] || "Other";
    const DIM = {
      colour: { label: "Colour", of: (eid) => famOf(part(eid).c), list: G.colour },
      size: { label: "Size", of: (eid) => part(eid).sc != null ? G.size[part(eid).sc] : "Unknown size", list: G.size },
      style: { label: "Style", of: (eid) => part(eid).st || "Other", list: G.style },
    };
    const rank = (d, v) => { const i = DIM[d].list.indexOf(v); return i < 0 ? 99 : i; };
    const PLANS = {
      "colour,size,style": "Colour → size → style", "colour,style,size": "Colour → style → size",
      "size,style,colour": "Size → style → colour", "size,colour,style": "Size → colour → style",
      "style,size,colour": "Style → size → colour", "style,colour,size": "Style → colour → size",
    };

    // what suits this set: one colour (family) dominating → size first; lots of Technic → style first
    function recommend() {
      const fam = {}, sty = {};
      let total = 0;
      for (const eid of eids) {
        const n = sum(dests[eid].map((d) => d[1]));
        total += n;
        fam[DIM.colour.of(eid)] = (fam[DIM.colour.of(eid)] || 0) + n;
        sty[DIM.style.of(eid)] = (sty[DIM.style.of(eid)] || 0) + n;
      }
      const fams = Object.entries(fam).sort((a, b) => b[1] - a[1]).map(([f, n]) => [f, n / total]);
      const [f1, p1] = fams[0] || ["", 0], [f2, p2] = fams[1] || ["", 0];
      const technic = sum(Object.entries(sty).filter(([s]) => /Technic|Peg/.test(s)).map(([, n]) => n)) / total;
      const pct = (p) => `${Math.round(p * 100)}%`;
      let order, why;
      if (technic >= 0.25) {
        order = ["style", "size", "colour"];
        why = `${pct(technic)} of the pieces are Technic pins, axles and beams. Separate those out by style first; they all look alike in colour.`;
      } else if (p1 >= 0.4 || (p1 + p2 >= 0.6 && fams.length <= 6)) {
        order = ["size", "style", "colour"];
        const what = p1 >= 0.4 ? `${pct(p1)} ${f1.toLowerCase()}` : `${pct(p1 + p2)} ${f1.toLowerCase()} and ${f2.toLowerCase()}`;
        why = `This set is mostly one colour (${what}), so colour won't split the pile much. Sort by size, then by style.`;
      } else {
        order = ["colour", "size", "style"];
        why = `This set is colourful: no colour family is more than ${pct(p1)} of it. Splitting into colour families first gives small piles that are quick to search.`;
      }
      return { order, why, fams, total };
    }
    const rec = recommend();
    let order = PLANS[(view.order || []).join(",")] ? view.order : rec.order;
    let wiz = view.wiz ?? null;
    const save = () => store.set("rebag-view", { order, wiz });

    app.innerHTML = `
      <div id="wiz" class="wiz no-print"></div>
      <div class="toolbar no-print">
        <button id="wizbtn" class="primary">🧭 Sorting wizard</button>
        <label>Group by <select id="order">${Object.entries(PLANS).map(([v, t]) =>
          `<option value="${v}">${t}${v === rec.order.join(",") ? " (recommended)" : ""}</option>`).join("")}</select></label>
        <input type="search" id="q" placeholder="Pick up a piece, type its name, colour, style or ID…" size="34">
        <label><input type="checkbox" id="hide" ${hideDone ? "checked" : ""}> Hide sorted</label>
        <span class="grow"></span>
        <button id="print">Print</button><button id="reset">Start over</button>
      </div>
      <p class="muted small no-print" id="help">Sorting a pile back into bags for the next builder: find each piece, then tap the bag button once it's in that bag.
        Highlighted pieces all go into a single bag. Tap a bag below to see only its parts; hover a piece for its name.</p>
      <div class="bagtiles no-print" id="tiles"></div>
      <div class="chips no-print" id="chips"></div>
      <div id="list"></div>`;
    const $ = (id) => document.getElementById(id);

    // groups of the first key, with piece counts, in the current bag
    function groups() {
      const n = {}, left = {};
      eids.filter(inBag).forEach((eid) => {
        const v = DIM[order[0]].of(eid);
        n[v] = (n[v] || 0) + qtyHere(eid);
        left[v] = (left[v] || 0) + qtyHere(eid) - qtyDone(eid);
      });
      return Object.keys(n).sort((a, b) => rank(order[0], a) - rank(order[0], b)).map((v) => ({ v, n: n[v], left: left[v] }));
    }
    // the wizard's steps: biggest pieces first when sorting by size (the pile shrinks fast and
    // the small ones are easier to see), otherwise the biggest piles first
    function steps() {
      const g = groups();
      return order[0] === "size" ? g.reverse() : order[0] === "colour" ? g.sort((a, b) => b.n - a.n) : g;
    }
    // a few swatches for a colour family: the exact colours in it
    function famSwatches(fam, ids) {
      const cs = [...new Set(ids.map((eid) => part(eid).c).filter((c) => c && famOf(c) === fam))];
      return `<span class="famsw" title="${esc(cs.join(", "))}">${cs.slice(0, 6).map(sw).join("")}</span>`;
    }
    const groupLabel = (d, v, ids) => {
      if (d === "colour") return `${famSwatches(v, ids)} ${esc(v)}`;
      if (d === "size") { const i = G.size.indexOf(v); return `${esc(v)}${i >= 0 ? ` <span class="muted small">(${esc(G.sizeHint[i])})</span>` : ""}`; }
      return esc(v);
    };

    function tiles() {
      $("tiles").innerHTML = S.bags.map((b) => {
        const got = sum(b.parts.filter(([eid]) => done[k(eid, b.key)]).map((p) => p[1]));
        return `<button class="bagtile${got === b.pieces ? " full" : ""}${onlyBag === b.key ? " on" : ""}" data-b="${esc(b.key)}">
          <b>${esc(b.label)}</b><span class="muted">${got} / ${b.pieces} pcs</span></button>`;
      }).join("");
    }
    function chips() {
      const g = groups();
      if (pick && !g.some((x) => x.v === pick)) pick = null;
      $("chips").innerHTML = wiz != null ? "" : `<span class="muted small">${DIM[order[0]].label}:</span> ` + g.map(({ v, n, left }) =>
        `<button class="chip${pick === v ? " on" : ""}${left ? "" : " alldone"}" data-c="${esc(v)}">${
          order[0] === "colour" ? famSwatches(v, eids.filter(inBag)) : ""} ${esc(v)} <span class="muted">${n}</span></button>`).join("");
    }

    function wizard() {
      const box = $("wiz");
      document.body.classList.toggle("wiz-on", wiz != null);
      $("wizbtn").hidden = wiz != null;
      $("help").hidden = wiz != null;
      if (wiz == null) { box.innerHTML = ""; return; }
      const st = steps();
      if (wiz >= 0 && !st.length) wiz = -1;
      if (wiz >= st.length) wiz = st.length;
      const bar = rec.fams.map(([f, p]) =>
        `<span style="flex:${p};background:${esc(S.colours[eids.map((e) => part(e).c).find((c) => c && famOf(c) === f)] || "#999")}" title="${esc(f)} ${Math.round(p * 100)}%"></span>`).join("");
      const head = `<div class="wiz-head"><b>🧭 Sorting wizard</b>${onlyBag ? ` <span class="muted">· ${esc(bagLabel(onlyBag))} only</span>` : ""}
        <span class="grow"></span><button id="wizexit">Close wizard</button></div>`;
      if (wiz === -1) {
        const how = {
          colour: "Spread the pile out and sweep the pieces into colour families: a bowl or tray each for the blues, the beiges, the greens… Then take one family at a time.",
          size: "Start with the biggest pieces: they're easy to spot and the pile shrinks fast. Work down to the tiny ones last.",
          style: "Pull out one kind of piece at a time: Technic pins (pegs), axles and connectors first, then bricks, plates, tiles and slopes.",
        };
        box.innerHTML = `${head}
          <div class="colourbar" title="Colour families in this set">${bar}</div>
          <p class="muted small">${rec.fams.slice(0, 5).map(([f, p]) => `${esc(f)} ${Math.round(p * 100)}%`).join(" · ")}</p>
          <p><b>Recommended: ${esc(PLANS[rec.order.join(",")])}.</b> ${esc(rec.why)}</p>
          <div class="wiz-plans">${["colour", "size", "style"].map((d) => {
            const o = d === rec.order[0] ? rec.order : Object.keys(PLANS).find((p) => p.startsWith(d)).split(",");
            return `<button class="wiz-plan${order[0] === d ? " on" : ""}" data-o="${o.join(",")}"><b>${esc(PLANS[o.join(",")])}</b>${
              d === rec.order[0] ? ' <span class="rec">recommended</span>' : ""}<span class="muted small">${esc(how[d])}</span></button>`;
          }).join("")}</div>
          <p class="muted small">Each step shows one pile (${esc(DIM[order[0]].label.toLowerCase())} group), split by ${
            esc(DIM[order[1]].label.toLowerCase())}, then ordered by ${esc(DIM[order[2]].label.toLowerCase())}. Tap a bag to sort just that bag.</p>
          <div class="wiz-nav"><span class="grow"></span><button class="primary" data-step="0">Start: ${st.length} steps →</button></div>`;
        return;
      }
      if (wiz === st.length) {
        const left = sum(st.map((s) => s.left));
        box.innerHTML = `${head}<p class="wiz-big">${left ? `${left} pieces still to sort.` : "All sorted. 🎉"}</p>
          <p class="muted">${left ? "Steps with pieces left:" : "Every piece is back in its bag."}</p>
          <div class="chips">${st.map((s, i) => `<button class="chip${s.left ? "" : " alldone"}" data-step="${i}">${esc(s.v)} <span class="muted">${s.left ? `${s.left} left` : "✓"}</span></button>`).join("")}</div>
          <div class="wiz-nav"><button data-step="${st.length - 1}">← Back</button><span class="grow"></span><button data-step="-1">Change the plan</button></div>`;
        return;
      }
      const s = st[wiz], ids = eids.filter((eid) => inBag(eid) && DIM[order[0]].of(eid) === s.v);
      const bags = [...new Set(ids.flatMap((eid) => dests[eid].map(([b]) => b)))].filter((b) => !onlyBag || b === onlyBag);
      const verb = {
        colour: `Pull every ${s.v.toLowerCase().replace(/s\b/g, "").replace(" & ", " or ")} piece out of the pile`,
        size: `Pick out every ${s.v.toLowerCase()} piece`,
        style: `Pick out every ${s.v.toLowerCase()} piece`,
      }[order[0]];
      const pctDone = s.n ? Math.round((s.n - s.left) / s.n * 100) : 100;
      box.innerHTML = `${head}
        <div class="wiz-step"><span class="muted small">Step ${wiz + 1} of ${st.length}</span>
          <h2>${groupLabel(order[0], s.v, ids)}</h2>
          <p>${esc(verb)}: <b>${s.n} pieces</b> of ${ids.length} kinds. Split them by ${esc(DIM[order[1]].label.toLowerCase())} (the headings below), then put each into its bag.
            <span class="muted">They go into ${bags.length === 1 ? esc(bagLabel(bags[0])) : `${bags.length} bags`}.</span></p>
          <div class="progress"><span style="width:${pctDone}%"></span></div>
          <p class="muted small">${s.n - s.left} of ${s.n} sorted${s.left ? "" : " ✓ This pile is done."}</p></div>
        <div class="wiz-nav"><button data-step="${wiz - 1}">← ${wiz ? "Back" : "Plan"}</button>
          <span class="chips">${st.map((x, i) => `<button class="dot${i === wiz ? " on" : ""}${x.left ? "" : " alldone"}" data-step="${i}" title="${esc(x.v)}: ${x.left} left"></button>`).join("")}</span>
          <button class="${s.left ? "" : "primary"}" data-step="${wiz + 1}">${wiz + 1 < st.length ? `Next: ${esc(st[wiz + 1].v)} →` : "Finish →"}</button></div>`;
    }
    // which first-key group the list shows: the wizard's step, else the chip picked
    const current = () => {
      if (wiz == null) return pick;
      const st = steps();
      return wiz >= 0 && wiz < st.length ? st[wiz].v : "\u0000none";
    };

    const MAX_BUTTONS = 3;   // more bags than this: collapse into "7 bags ×12" (tap to open)
    function destBtn(eid, b, qty, text) {
      return `<button class="${done[k(eid, b)] ? "done" : ""}" data-b="${esc(b)}">${text} <small>×${qty}</small></button>`;
    }
    function destHtml(eid) {
      const ds = dests[eid], total = sum(ds.map((d) => d[1]));
      if (onlyBag) {
        const [b, qty] = ds.find(([x]) => x === onlyBag);
        const others = ds.filter(([x]) => x !== onlyBag).map(([x, n]) => `${bagLabel(x)} ×${n}`).join(", ");
        return `<div class="dest"${others ? ` title="Also: ${esc(others)}"` : ""}>${destBtn(eid, b, qty, esc(bagLabel(b)))}${
          ds.length > 1 ? `<small class="muted">(of ${total})</small>` : ""}</div>`;
      }
      if (ds.length === 1) return `<div class="dest">${destBtn(eid, ds[0][0], total, `All → ${esc(bagLabel(ds[0][0]))}`)}</div>`;
      const btns = ds.map(([b, qty]) => destBtn(eid, b, qty, esc(bagLabel(b)))).join("");
      if (ds.length <= MAX_BUTTONS) return `<div class="dest">${btns}</div>`;
      const left = ds.filter(([b]) => !done[k(eid, b)]).length;
      return `<details class="dest many"><summary>${ds.length} bags <small>×${total}</small>${
        left < ds.length ? ` <small class="muted">${ds.length - left} done</small>` : ""}</summary>${btns}</details>`;
    }
    function cardHtml(eid) {
      const p = part(eid), single = dests[eid].length === 1;
      const tip = [p.n, p.c, p.st, p.sc != null && G.size[p.sc], `Element ${eid}`, p.d && `Design ${p.d}`].filter(Boolean).join(" · ");
      return `<div class="rb-card${single ? " single" : ""}${rowDone(eid) ? " done" : ""}" data-e="${eid}" title="${esc(tip)}">
        <button class="rb-pic" title="Zoom in and see its real size">${pimg(eid, "")}</button><div class="rb-meta"><b>×${qtyHere(eid)}</b>${sw(p.c)}<span class="muted">${eid}</span></div>${destHtml(eid)}</div>`;
    }
    const findable = (eid) => matches(eid, q) || `${part(eid).st || ""} ${DIM.size.of(eid)} ${DIM.colour.of(eid)}`.toLowerCase().includes(q);
    // last key, then exact colour (shades side by side), size, name
    const cardOrder = (a, b) => rank(order[2], DIM[order[2]].of(a)) - rank(order[2], DIM[order[2]].of(b))
      || rank("colour", DIM.colour.of(a)) - rank("colour", DIM.colour.of(b))
      || (part(a).c || "~").localeCompare(part(b).c || "~")
      || (part(a).sc ?? 9) - (part(b).sc ?? 9) || part(a).n.localeCompare(part(b).n);
    const groupBy = (ids, d) => {
      const m = new Map();
      [...ids].sort((a, b) => rank(d, DIM[d].of(a)) - rank(d, DIM[d].of(b)))
        .forEach((eid) => { const v = DIM[d].of(eid); if (!m.has(v)) m.set(v, []); m.get(v).push(eid); });
      return [...m];
    };
    const stats = (ids) => `${ids.length} kinds · ${sum(ids.map(qtyHere))} pcs`;
    let shown = [];
    function list() {
      const cur = current();
      const ids = eids.filter((eid) => (!q || findable(eid))
        && (!cur || DIM[order[0]].of(eid) === cur)
        && inBag(eid)
        && (!hideDone || !rowDone(eid)));
      shown = [];
      const html = groupBy(ids, order[0]).map(([v, g1]) => {
        const subs = groupBy(g1, order[1]).map(([w, g2]) => {
          g2.sort(cardOrder); shown.push(...g2);
          return `<h3 class="rb-sub">${groupLabel(order[1], w, g2)} <span class="muted small">${stats(g2)}</span></h3>
            <div class="rb-grid">${g2.map(cardHtml).join("")}</div>`;
        }).join("");
        return `<section class="rb-group">${wiz != null ? "" : `<h2>${groupLabel(order[0], v, g1)} <span class="muted small">${stats(g1)}</span></h2>`}${subs}</section>`;
      }).join("");
      $("list").innerHTML = html || (cur === "\u0000none" ? ""
        : `<p class="empty">${hideDone && !q ? (cur ? "This pile is sorted. 🎉" : "Everything is sorted. 🎉") : "No parts match."}</p>`);
    }
    const render = () => { $("order").value = order.join(","); tiles(); chips(); wizard(); list(); };

    const whereHtml = (eid) => `<p class="zoom-where">${dests[eid].map(([b, n]) =>
      `<span class="${done[k(eid, b)] ? "done" : ""}">${esc(bagLabel(b))} <b>×${n}</b></span>`).join("")}</p>`;
    $("list").addEventListener("click", (ev) => {
      const pic = ev.target.closest(".rb-pic");
      if (pic) { zoomPart(pic.closest(".rb-card").dataset.e, shown, whereHtml); return; }
      const b = ev.target.closest(".dest button");
      if (!b) return;
      const card = b.closest(".rb-card"), eid = card.dataset.e, key = k(eid, b.dataset.b);
      if (done[key]) delete done[key]; else done[key] = 1;
      store.set("rebag", done);
      b.classList.toggle("done", !!done[key]);
      card.classList.toggle("done", rowDone(eid));
      tiles(); chips(); wizard();
    });
    $("wiz").addEventListener("click", (ev) => {
      const t = ev.target.closest("[data-step],[data-o],#wizexit");
      if (!t) return;
      if (t.id === "wizexit") wiz = null;
      else if (t.dataset.o) order = t.dataset.o.split(",");
      else wiz = +t.dataset.step;
      save(); render();
      if (t.dataset.step) $("wiz").scrollIntoView({ block: "nearest" });
    });
    $("wizbtn").onclick = () => { wiz = -1; pick = null; save(); render(); };
    $("order").onchange = (ev) => { order = ev.target.value.split(","); pick = null; if (wiz > 0) wiz = 0; save(); render(); };
    $("tiles").onclick = (ev) => { const t = ev.target.closest(".bagtile"); if (t) { onlyBag = onlyBag === t.dataset.b ? null : t.dataset.b; render(); } };
    $("chips").onclick = (ev) => { const c = ev.target.closest(".chip"); if (c) { pick = pick === c.dataset.c ? null : c.dataset.c; render(); } };
    $("q").oninput = (ev) => { q = ev.target.value.trim().toLowerCase(); list(); };
    $("hide").onchange = (ev) => { hideDone = ev.target.checked; store.set("rebag-hide", hideDone); list(); };
    $("print").onclick = () => window.print();
    $("reset").onclick = () => {
      if (confirm("Clear all sorted marks?")) { for (const x in done) delete done[x]; store.set("rebag", done); render(); }
    };
    render();
    if (wiz == null) $("q").focus();
  }

  ({ instructions, "checklist-short": quick, "checklist-full": full, rebag }[document.body.dataset.page] || (() => {}))();
})();
