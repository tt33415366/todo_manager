(function () {
  var SENTINEL = window.TODO_SENTINEL || "__SERVER_URL__";
  var KEY = "todoManagerServerUrl";
  var select = document.getElementById("server-url");
  var custom = document.getElementById("server-custom");
  var warning = document.getElementById("loopback-warning");

  function clean(value) { return value.trim().replace(/\/+$/, ""); }
  function current() { return select.value === "__custom__" ? clean(custom.value) : select.value; }
  function isLoopback(url) {
    try {
      var host = new URL(url).hostname;
      return host === "localhost" || host === "[::1]" || host === "::1" || /^127\./.test(host);
    } catch (e) { return false; }
  }
  function store(value) { try { localStorage.setItem(KEY, value); } catch (e) { /* private mode */ } }
  function render() {
    var base = current() || SENTINEL;
    document.querySelectorAll("[data-template]").forEach(function (el) {
      el.textContent = el.dataset.template.split(SENTINEL).join(base);
    });
    custom.hidden = select.value !== "__custom__";
    warning.hidden = !isLoopback(base);
  }

  var saved = null;
  try { saved = localStorage.getItem(KEY); } catch (e) { /* ignore */ }
  if (saved) {
    var known = Array.prototype.some.call(select.options, function (o) { return o.value === saved; });
    if (known) { select.value = saved; } else { select.value = "__custom__"; custom.value = saved; }
  }
  select.addEventListener("change", function () { store(current()); render(); });
  custom.addEventListener("input", function () { store(current()); render(); });

  var tabs = document.querySelectorAll("[data-tab]");
  var panels = document.querySelectorAll("[data-panel]");
  function show(id) {
    tabs.forEach(function (t) { t.classList.toggle("active", t.dataset.tab === id); });
    panels.forEach(function (p) { p.hidden = p.dataset.panel !== id; });
  }
  tabs.forEach(function (t) { t.addEventListener("click", function () { show(t.dataset.tab); }); });
  if (tabs.length) { show(tabs[0].dataset.tab); }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) { return navigator.clipboard.writeText(text); }
    return new Promise(function (resolve, reject) {
      var area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      try { document.execCommand("copy") ? resolve() : reject(); } catch (e) { reject(e); } finally { document.body.removeChild(area); }
    });
  }
  document.querySelectorAll("[data-copy]").forEach(function (button) {
    button.addEventListener("click", function () {
      var label = button.textContent;
      copyText(document.getElementById(button.dataset.copy).textContent).then(
        function () { button.textContent = "Copied"; },
        function () { button.textContent = "Copy failed — select the text manually"; }
      );
      setTimeout(function () { button.textContent = label; }, 2000);
    });
  });

  render();
})();
