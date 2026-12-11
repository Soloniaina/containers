// Aucun script en ligne (politique CSP stricte) : tout le comportement est ici.
document.querySelectorAll(".btn-ajout-ligne").forEach(function (btn) {
  btn.addEventListener("click", function () {
    var p = btn.dataset.prefix, total = document.getElementById("id_" + p + "-TOTAL_FORMS");
    var box = document.querySelector('.formset[data-prefix="' + p + '"]');
    var html = box.querySelector("template.empty-form").innerHTML.replace(/__prefix__/g, total.value);
    box.insertAdjacentHTML("beforeend", html);
    total.value = parseInt(total.value, 10) + 1;
  });
});
document.querySelectorAll("form[data-confirm]").forEach(function (f) {
  f.addEventListener("submit", function (e) { if (!window.confirm(f.dataset.confirm)) e.preventDefault(); });
});
document.querySelectorAll("[data-print]").forEach(function (b) { b.addEventListener("click", function () { window.print(); }); });

(function () {
  var el = document.getElementById("charts-data");
  if (!el || typeof Chart === "undefined") return;
  var d = JSON.parse(el.textContent);
  var bleu = "#1d6475", vert = "#2a9d8f", orange = "#e08a2e", gris = "#9aa7b2";
  var palette = [bleu, vert, orange, "#7b5ea7", gris, "#c94c4c"];
  var fmt = new Intl.NumberFormat("fr-FR");
  function mk(id, cfg) { var c = document.getElementById(id); if (c) new Chart(c, cfg); }
  function opts(extra) { return Object.assign({ maintainAspectRatio: false, plugins: { legend: { position: "bottom" } } }, extra || {}); }
  mk("ch-mouvements", { type: "bar", data: { labels: d.mois, datasets: [
    { label: "Entrées", data: d.entrees, backgroundColor: vert }, { label: "Sorties", data: d.sorties, backgroundColor: orange }] }, options: opts() });
  mk("ch-masse", { type: "line", data: { labels: d.mois, datasets: [
    { label: "Masse salariale brute", data: d.masse, borderColor: bleu, tension: .2 },
    { label: "Coût total employeur", data: d.cout, borderColor: orange, tension: .2 }] },
    options: opts({ scales: { y: { ticks: { callback: function (v) { return fmt.format(v / 1e6) + " M"; } } } } }) });
  mk("ch-college", { type: "doughnut", data: { labels: Object.keys(d.college), datasets: [{ data: Object.values(d.college), backgroundColor: palette }] }, options: opts() });
  mk("ch-type", { type: "doughnut", data: { labels: Object.keys(d.type), datasets: [{ data: Object.values(d.type), backgroundColor: palette }] }, options: opts() });
  mk("ch-pyramide", { type: "bar", data: { labels: d.pyramide.tranches, datasets: [
    { label: "Femmes", data: d.pyramide.femmes.map(function (v) { return -v; }), backgroundColor: orange },
    { label: "Hommes", data: d.pyramide.hommes, backgroundColor: bleu }] },
    options: opts({ indexAxis: "y", scales: { x: { stacked: true, ticks: { callback: function (v) { return Math.abs(v); } } }, y: { stacked: true } },
      plugins: { legend: { position: "bottom" }, tooltip: { callbacks: { label: function (c) { return c.dataset.label + " : " + Math.abs(c.raw); } } } } }) });
})();
