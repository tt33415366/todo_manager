(function () {
  var root = document.getElementById("schedule");
  var peek = document.getElementById("peek");
  if (!root || !peek) { return; }
  var canHover = window.matchMedia("(hover: hover)").matches;
  var peekDay = null;

  // --- Drag and drop: Backlog row -> day cell. The listeners sit on #schedule itself, which polling never replaces.
  root.addEventListener("dragstart", function (e) {
    var row = e.target.closest && e.target.closest(".bl");
    if (!row) { return; }
    e.dataTransfer.setData("text/plain", row.dataset.listId);
    e.dataTransfer.effectAllowed = "move";
    document.body.classList.add("dragging");
    hidePeek();
  });
  // On document, not #schedule: a poll swap may remove the dragged row, and dragend then fires on a detached node.
  // An open "Plan..." disclosure holds a date field; keep its row from starting a drag while the user types or selects text.
  root.addEventListener("toggle", function (e) {
    var row = e.target.closest && e.target.closest(".bl");
    if (row && e.target.matches("details.plan-alt")) { row.draggable = !e.target.open; }
  }, true);
  document.addEventListener("dragend", function () {
    document.body.classList.remove("dragging");
    clearDrop();
  });
  root.addEventListener("dragover", function (e) {
    var cell = e.target.closest(".day");
    if (!cell) { return; }
    e.preventDefault();
    clearDrop();
    cell.classList.add("drop");
  });
  root.addEventListener("dragleave", function (e) {
    // Chromium reports relatedTarget as null on drag events, so fall back to the pointer position.
    var cell = e.target.closest && e.target.closest(".day");
    if (!cell) { return; }
    var into = e.relatedTarget || document.elementFromPoint(e.clientX, e.clientY);
    if (!into || !cell.contains(into)) { cell.classList.remove("drop"); }
  });
  root.addEventListener("drop", function (e) {
    var cell = e.target.closest(".day");
    if (!cell) { return; }
    e.preventDefault();
    var listId = e.dataTransfer.getData("text/plain");
    clearDrop();
    document.body.classList.remove("dragging");
    if (!listId) { return; }
    htmx.ajax("POST", '/schedule/plan', {
      target: "#schedule",
      swap: "innerHTML",
      headers: { "X-CSRF-Token": root.dataset.csrf },
      values: { list_id: listId, day: cell.dataset.day, view: root.dataset.view, date: root.dataset.date },
    });
  });
  function clearDrop() {
    root.querySelectorAll(".day.drop").forEach(function (c) { c.classList.remove("drop"); });
  }
  function shake(e) {
    // Only the user's drop POST is worth a shake; a failed background poll (GET) should stay quiet.
    var config = e.detail && e.detail.requestConfig;
    // htmx.ajax() without a source element dispatches on <body>, so identify the swap target via detail.target.
    if (!config || e.detail.target !== root || String(config.verb).toLowerCase() !== "post") { return; }
    root.classList.add("rejected");
    setTimeout(function () { root.classList.remove("rejected"); }, 600);
  }
  ["htmx:responseError", "htmx:sendError", "htmx:timeout"].forEach(function (name) { document.body.addEventListener(name, shake); });

  // --- Hover/focus popover. Content is read from the cell's <template class="peek-src">; a poll swap refreshes it.
  function show(cell) {
    var source = cell.querySelector("template.peek-src");
    if (!source) { hidePeek(); return; }
    peekDay = cell.dataset.day;
    var list = document.createElement("ul");
    list.appendChild(source.content.cloneNode(true));
    peek.replaceChildren(list);
    peek.hidden = false;
    var box = cell.getBoundingClientRect();
    var width = peek.offsetWidth;
    var left = Math.min(Math.max(8, box.left), window.innerWidth - width - 8);
    var below = box.bottom + 6 + peek.offsetHeight < window.innerHeight;
    peek.style.left = left + window.scrollX + "px";
    peek.style.top = (below ? box.bottom + 6 : box.top - 6 - peek.offsetHeight) + window.scrollY + "px";
  }
  function hidePeek() { peek.hidden = true; peekDay = null; }

  if (canHover) {
    root.addEventListener("mouseover", function (e) {
      if (document.body.classList.contains("dragging")) { return; }
      var cell = e.target.closest(".day");
      if (cell) { show(cell); } else if (peekDay) { hidePeek(); }
    });
    root.addEventListener("mouseleave", hidePeek);
  }
  root.addEventListener("focusin", function (e) { var cell = e.target.closest(".day"); if (cell) { show(cell); } });
  root.addEventListener("focusout", hidePeek);

  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !peek.hidden) { hidePeek(); } });

  // A poll swap replaces the focused .day; remember it before the swap and restore focus (and the popover) after.
  var focusedDay = null;
  document.body.addEventListener("htmx:beforeSwap", function (e) {
    if (e.target !== root) { return; }
    var active = document.activeElement;
    var cell = active && root.contains(active) && active.closest(".day");
    focusedDay = cell ? cell.dataset.day : null;
  });
  document.body.addEventListener("htmx:afterSwap", function (e) {
    if (e.target !== root) { return; }
    var day = focusedDay;
    focusedDay = null;
    if (day) {
      var focused = root.querySelector('.day[data-day="' + CSS.escape(day) + '"]');
      if (focused) { focused.focus({ preventScroll: true }); return; }
    }
    if (!peekDay) { return; }
    var cell = root.querySelector('.day[data-day="' + CSS.escape(peekDay) + '"]');
    if (cell && cell.matches(":hover, :focus")) { show(cell); } else { hidePeek(); }
  });
})();
