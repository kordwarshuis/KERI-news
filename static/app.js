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
