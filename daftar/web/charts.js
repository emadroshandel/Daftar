// Insights charts (D3 v7, loaded locally as the global `d3`).
// data -> scales -> axes -> marks, joined with keys; colours from CSS variables so both themes work;
// every chart has a text alternative, and the activity chart can be read with the arrow keys.
const TYPE_ORDER = ["added", "changed", "fixed", "removed", "issue", "test", "todo", "decision", "note"];
const TYPE_LABEL = { added: "Added", changed: "Changed", fixed: "Fixed", removed: "Removed", issue: "Issue",
  test: "Test", todo: "To do", decision: "Decision", note: "Note" };

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const reduced = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const dur = () => (reduced() ? 0 : 450);
const fmtDay = (iso) => d3.timeFormat("%-d %b")(d3.timeParse("%Y-%m-%d")(iso));
const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;

// ---------------------------------------------------------------- activity (stacked bars per day)
export function renderActivity(container, tableBox, readout, days) {
  const W = 440, H = 220, M = { top: 34, right: 22, bottom: 30, left: 40 };
  const iw = W - M.left - M.right, ih = H - M.top - M.bottom;
  const keys = ["diary", "project"];
  const color = { diary: css("--c-diary"), project: css("--c-project") };
  const total = (d) => d.diary + d.project;
  const sum = d3.sum(days, total);

  let svg = d3.select(container).select("svg");
  if (svg.empty()) {
    svg = d3.select(container).append("svg").attr("viewBox", `0 0 ${W} ${H}`)
      .attr("tabindex", 0).attr("role", "group").attr("aria-roledescription", "bar chart");
    const g = svg.append("g").attr("class", "plot").attr("transform", `translate(${M.left},${M.top})`);
    g.append("g").attr("class", "axis x").attr("transform", `translate(0,${ih})`);
    g.append("g").attr("class", "axis y");
    g.append("text").attr("class", "axis-title").attr("transform", "rotate(-90)")
      .attr("x", -ih / 2).attr("y", -30).attr("text-anchor", "middle").text("Notes");
    g.append("rect").attr("class", "hl").attr("y", 0).attr("height", ih).attr("width", 0);
    g.append("g").attr("class", "layers");
    const lg = svg.append("g").attr("class", "legend").attr("transform", `translate(${M.left},12)`);
    keys.forEach((k, i) => {
      const item = lg.append("g").attr("transform", `translate(${i * 96},0)`);
      item.append("rect").attr("width", 12).attr("height", 12).attr("rx", 2).attr("y", -6).attr("data-key", k);
      item.append("text").attr("x", 18).attr("dy", "0.35em").text(k === "diary" ? "Diary" : "Project update");
    });
  }
  svg.attr("aria-label",
    `Notes per day for the last ${days.length} days: ${count(d3.sum(days, (d) => d.diary), "diary entry", "diary entries")} and ` +
    `${count(d3.sum(days, (d) => d.project), "project update", "project updates")}. Use the left and right arrow keys to read each day.`);
  svg.selectAll(".legend rect").attr("fill", function () { return color[this.dataset.key]; });

  const x = d3.scaleBand().domain(days.map((d) => d.date)).range([0, iw]).padding(0.18);
  const y = d3.scaleLinear().domain([0, Math.max(1, d3.max(days, total) ?? 0)]).nice().range([ih, 0]);
  const g = svg.select(".plot");

  const every = Math.ceil(days.length / 6);
  g.select(".axis.x").call(d3.axisBottom(x).tickSizeOuter(0)
    .tickValues(days.filter((_, i) => i % every === 0 || i === days.length - 1).map((d) => d.date))
    .tickFormat(fmtDay));
  g.select(".axis.y").transition().duration(dur())
    .call(d3.axisLeft(y).ticks(Math.min(5, y.domain()[1])).tickFormat(d3.format("d")));

  const series = d3.stack().keys(keys)(days);
  g.select(".layers").selectAll("g.layer").data(series, (s) => s.key)
    .join("g").attr("class", "layer").attr("fill", (s) => color[s.key])
    .selectAll("rect").data((s) => s, (d) => d.data.date)
    .join(
      (enter) => enter.append("rect").attr("x", (d) => x(d.data.date)).attr("width", x.bandwidth())
        .attr("y", ih).attr("height", 0),
      (update) => update,
      (exit) => exit.remove(),
    )
    .transition().duration(dur())
    .attr("x", (d) => x(d.data.date)).attr("width", x.bandwidth())
    .attr("y", (d) => y(d[1])).attr("height", (d) => Math.max(0, y(d[0]) - y(d[1])));

  // ---- reading a day: hover, or arrow keys while the chart has focus
  let idx = days.length - 1;
  const hl = g.select(".hl");
  const show = (i) => {
    idx = Math.max(0, Math.min(days.length - 1, i));
    const d = days[idx];
    hl.attr("x", x(d.date) - x.step() * x.paddingInner() / 2).attr("width", x.step());
    readout.textContent = `${fmtDay(d.date)}: ${count(d.diary, "diary entry", "diary entries")}, ` +
      `${count(d.project, "project update", "project updates")}`;
  };
  svg.on("keydown", (ev) => {
    const step = { ArrowLeft: -1, ArrowRight: 1, Home: -1e9, End: 1e9 }[ev.key];
    if (step === undefined) return;
    ev.preventDefault();
    show(Math.abs(step) > 1 ? (step < 0 ? 0 : days.length - 1) : idx + step);
  });
  svg.on("focus", () => show(idx));
  svg.on("blur", () => hl.attr("width", 0));
  svg.on("pointermove", (ev) => {
    const [px] = d3.pointer(ev, g.node());
    show(Math.floor(px / x.step()));
  });
  svg.on("pointerleave", () => { hl.attr("width", 0); });

  // ---- data table (text alternative)
  const rows = days.filter((d) => total(d) > 0);
  d3.select(tableBox).html("");
  if (!rows.length) {
    d3.select(tableBox).append("p").attr("class", "hint").text("No notes in this period yet.");
  } else {
    const t = d3.select(tableBox).append("table").attr("class", "data");
    t.append("caption").attr("class", "sr-only").text("Notes per day");
    t.append("thead").append("tr").selectAll("th").data(["Date", "Diary", "Project"]).join("th")
      .attr("scope", "col").text((d) => d);
    t.append("tbody").selectAll("tr").data(rows, (d) => d.date).join("tr")
      .selectAll("td").data((d) => [fmtDay(d.date), d.diary, d.project]).join("td").text((d) => d);
  }
  readout.textContent = sum ? "" : "No notes in the last 30 days yet.";
}

// ---------------------------------------------------------------- change types (horizontal bars)
export function renderTypes(container, project) {
  const box = d3.select(container);
  if (!project || !Object.keys(project.types || {}).length) {
    box.html("").append("p").attr("class", "hint")
      .text(project ? "No change items recorded for this project yet." : "No project updates yet.");
    return;
  }
  const data = TYPE_ORDER.filter((t) => project.types[t]).map((t) => ({ key: t, value: project.types[t] }));
  const rowH = 28, W = 440, M = { top: 4, right: 34, bottom: 4, left: 80 };
  const H = M.top + M.bottom + data.length * rowH;
  const iw = W - M.left - M.right;

  let svg = box.select("svg");
  if (svg.empty()) {
    box.html("");
    svg = box.append("svg").attr("role", "img");
    svg.append("g").attr("class", "plot").attr("transform", `translate(${M.left},${M.top})`);
  }
  svg.attr("viewBox", `0 0 ${W} ${H}`)
    .attr("aria-label", `${project.name}: ` + data.map((d) => `${TYPE_LABEL[d.key]} ${d.value}`).join(", ") +
      `. ${count(project.notes, "note", "notes")}, ${project.unreleased} not yet released.`);

  const x = d3.scaleLinear().domain([0, d3.max(data, (d) => d.value) ?? 1]).nice().range([0, iw]);
  const y = d3.scaleBand().domain(data.map((d) => d.key)).range([0, data.length * rowH]).padding(0.25);
  const g = svg.select(".plot");

  g.selectAll("text.label").data(data, (d) => d.key).join("text").attr("class", "label")
    .attr("x", -8).attr("y", (d) => y(d.key) + y.bandwidth() / 2).attr("dy", "0.35em")
    .attr("text-anchor", "end").text((d) => TYPE_LABEL[d.key]);
  g.selectAll("rect.bar").data(data, (d) => d.key)
    .join((enter) => enter.append("rect").attr("class", "bar").attr("width", 0))
    .attr("y", (d) => y(d.key)).attr("height", y.bandwidth()).attr("rx", 3).attr("fill", css("--c-bar"))
    .transition().duration(dur()).attr("width", (d) => x(d.value));
  g.selectAll("text.value").data(data, (d) => d.key).join("text").attr("class", "value")
    .attr("y", (d) => y(d.key) + y.bandwidth() / 2).attr("dy", "0.35em")
    .transition().duration(dur()).attr("x", (d) => x(d.value) + 6).text((d) => d.value);
}
