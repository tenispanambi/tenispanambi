(() => {
  "use strict";
  const root = document.querySelector("[data-hof]");
  if (!root) return;
  const timeline = root.querySelector("[data-hof-timeline]");
  const finals = Array.from(timeline.querySelectorAll("[data-hof-final]"));
  const editions = [...new Set(finals.map(f => f.dataset.edition))];
  const years = [...new Set(finals.map(f => f.dataset.year).filter(Boolean))].sort((a,b) => Number(b)-Number(a));
  const categories = [...new Set(finals.map(f => f.dataset.category))];
  root.querySelector("[data-hof-editions]").textContent = editions.length;
  root.querySelector("[data-hof-categories]").textContent = categories.length;
  root.querySelector("[data-hof-since]").textContent = years.at(-1) || "—";
  const champions = [...root.querySelectorAll("[data-hof-champion]")];
  if (champions.length && champions.every(c => c.dataset.edition === champions[0].dataset.edition && c.dataset.year === champions[0].dataset.year)) {
    root.querySelector("[data-hof-latest]").textContent = champions[0].dataset.edition + "ª edição · " + champions[0].dataset.year;
  }
  const select = root.querySelector("[data-hof-year]");
  years.forEach(y => select.add(new Option(y,y)));
  const groups = new Map();
  const fragment = document.createDocumentFragment();
  editions.sort((a,b) => Number(b)-Number(a)).forEach(edition => {
    const group = document.createElement("section");
    group.className = "hof-edition";
    const label = document.createElement("div");
    label.className = "hof-edition-year";
    const title = document.createElement("strong");
    title.textContent = edition + "ª edição";
    const period = document.createElement("span");
    label.append(title,period);
    const list = document.createElement("div");
    list.className = "hof-edition-finals";
    group.append(label,list);
    const records = finals.filter(f => f.dataset.edition === edition).sort((a,b) => a.dataset.category.localeCompare(b.dataset.category) || b.dataset.date.localeCompare(a.dataset.date));
    records.forEach(record => list.appendChild(record));
    groups.set(edition,{group,period,records});
    fragment.appendChild(group);
  });
  timeline.appendChild(fragment);
  const buttons = [...root.querySelectorAll("[data-hof-filter]")];
  let active = "all";
  function refresh(){
    let matches = 0;
    groups.forEach(({group,period,records}) => {
      const visible = records.filter(f => (active === "all" || f.dataset.category === active) && (select.value === "all" || f.dataset.year === select.value));
      records.forEach(f => { f.hidden = !visible.includes(f); });
      group.hidden = !visible.length;
      period.textContent = [...new Set(visible.map(f => f.dataset.year))].sort().join(" / ");
      matches += visible.length;
    });
    root.querySelector("[data-hof-empty]").hidden = matches !== 0;
  }
  buttons.forEach(b => b.addEventListener("click", () => {
    active = b.dataset.hofFilter;
    buttons.forEach(other => other.setAttribute("aria-pressed", String(other === b)));
    refresh();
  }));
  select.addEventListener("change",refresh);
  root.querySelector("[data-hof-filters]").hidden = false;
  refresh();
})();
