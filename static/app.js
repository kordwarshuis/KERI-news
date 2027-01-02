// Open external links in a new tab, including links added outside the templates.
document.querySelectorAll("a[href]").forEach((link) => {
  try {
    const url = new URL(link.href, window.location.href);
    if ((url.protocol === "http:" || url.protocol === "https:") && url.origin !== window.location.origin) {
      link.target = "_blank";
      const rel = new Set((link.getAttribute("rel") || "").split(/\s+/).filter(Boolean));
      rel.add("noopener");
      rel.add("noreferrer");
      link.setAttribute("rel", Array.from(rel).join(" "));
    }
  } catch (_) {}
});

// Category filter chips and free-text search for a KERI News run page.
(function () {
  const chips = document.querySelectorAll(".chip[data-filter]");
  const search = document.getElementById("search");
  if (!chips.length && !search) return;
  let category = "all";

  function apply() {
    const query = (search && search.value || "").trim().toLowerCase();
    document.querySelectorAll(".item").forEach((el) => {
      const catOk = category === "all" || el.dataset.category === category;
      const textOk = !query || (el.dataset.search || el.textContent.toLowerCase()).includes(query);
      el.classList.toggle("is-hidden", !(catOk && textOk));
    });
    document.querySelectorAll(".cat-col").forEach((el) => {
      el.classList.toggle("is-hidden", category !== "all" && el.dataset.category !== category);
    });
    document.querySelectorAll(".section").forEach((sec) => {
      const all = sec.querySelectorAll(".item");
      if (!all.length) return;
      const visible = sec.querySelectorAll(".item:not(.is-hidden)").length;
      sec.classList.toggle("filtered-empty", visible === 0);
      let note = sec.querySelector(".filter-note");
      if (visible === 0) {
        if (!note) {
          note = document.createElement("p");
          note.className = "filter-note muted none";
          sec.appendChild(note);
        }
        note.textContent = "No items match the current filter.";
      } else if (note) {
        note.remove();
      }
    });
    const params = new URLSearchParams(location.hash.slice(1).includes("=") ? location.hash.slice(1) : "");
    if (category !== "all") params.set("category", category); else params.delete("category");
    if (query) params.set("q", query); else params.delete("q");
    const hash = params.toString();
    history.replaceState(null, "", hash ? "#" + hash : location.pathname + location.search);
  }

  chips.forEach((chip) => chip.addEventListener("click", () => {
    category = chip.dataset.filter;
    chips.forEach((c) => c.classList.toggle("active", c === chip));
    apply();
  }));
  if (search) search.addEventListener("input", apply);

  const initial = new URLSearchParams(location.hash.slice(1));
  if (initial.get("category")) {
    const chip = document.querySelector(`.chip[data-filter="${initial.get("category")}"]`);
    if (chip) chip.click();
  }
  if (initial.get("q") && search) {
    search.value = initial.get("q");
    apply();
  }
})();

// Heading anchors: follow the link as usual and also copy its full URL.
document.addEventListener("click", (event) => {
  const link = event.target.closest("a.anchor");
  if (!link || !navigator.clipboard) return;
  navigator.clipboard.writeText(link.href).then(() => {
    link.classList.add("copied");
    setTimeout(() => link.classList.remove("copied"), 1500);
  }, () => {});
});

// Sortable tables: click a column header to sort, click again to reverse. Cells may give a `data-sort` value;
// numeric columns (`data-sort-type="number"`) start descending and compare space-separated numbers in turn.
document.querySelectorAll("table.sortable").forEach((table) => {
  const body = table.tBodies[0];
  const headers = Array.from(table.tHead.rows[0].cells);
  const key = (row, col, numeric) => {
    const cell = row.cells[col];
    const raw = (cell.dataset.sort ?? cell.textContent).trim().toLowerCase();
    return numeric ? raw.split(/\s+/).map(Number) : raw;
  };
  const compare = (a, b) => {
    if (!Array.isArray(a)) return a.localeCompare(b);
    for (let i = 0; i < Math.max(a.length, b.length); i++) {
      if ((a[i] || 0) !== (b[i] || 0)) return (a[i] || 0) - (b[i] || 0);
    }
    return 0;
  };
  headers.forEach((th, col) => {
    const numeric = th.dataset.sortType === "number";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "sort";
    button.append(...th.childNodes);
    th.append(button);
    button.addEventListener("click", () => {
      const current = th.getAttribute("aria-sort");
      const dir = current ? (current === "ascending" ? "descending" : "ascending") : (numeric ? "descending" : "ascending");
      headers.forEach((h) => h.removeAttribute("aria-sort"));
      th.setAttribute("aria-sort", dir);
      const sign = dir === "ascending" ? 1 : -1;
      const rows = Array.from(body.rows).map((row, index) => ({ row, index, k: key(row, col, numeric) }));
      rows.sort((a, b) => sign * compare(a.k, b.k) || a.index - b.index);
      body.append(...rows.map((r) => r.row));
    });
  });
});

// Back-to-top button: shown after scrolling down one screen. It scrolls with JavaScript instead of linking to "#top",
// so the URL hash, which holds the filter state, is left alone.
(function () {
  const button = document.querySelector(".to-top");
  if (!button) return;
  const update = () => button.classList.toggle("visible", window.scrollY > window.innerHeight);
  window.addEventListener("scroll", update, { passive: true });
  update();
  button.addEventListener("click", () => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    window.scrollTo({ top: 0, behavior: reduce ? "auto" : "smooth" });
    const brand = document.querySelector(".brand");
    if (brand) brand.focus({ preventScroll: true });
  });
})();
