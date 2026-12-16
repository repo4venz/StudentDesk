/* Surprise tests (38.0 R5): the live summary of the test the parent's choice makes (D38-46), and the questions for the ticked topics
   shown in place, scrolling smoothly to them instead of reloading at the top (5.2, V38-B15). Without JavaScript the page still works:
   the summary is drawn by the server and "Show questions" lands on the same section with everything typed kept. */
(function () {
  "use strict";
  var form = document.getElementById("surprise");
  if (!form || !window.fetch || !window.URLSearchParams) return;
  var box = document.getElementById("summary"), pick = document.getElementById("pick");
  var showBtn = form.querySelector('button[name="pick"]'), setBtn = form.querySelector("button[data-set]");
  var custom = form.querySelector('input[name="custom_marks"]');
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var sum = function (k) { return box ? box.querySelector('[data-sum="' + k + '"]') : null; };
  var plural = function (n, one, many) { return Number(n) === 1 ? one : many; };

  function choice(forPick) {
    var p = new URLSearchParams();
    ["student", "seed", "custom_marks", "minutes"].forEach(function (n) { var el = form.elements[n]; if (el && el.value) p.append(n, el.value); });
    var size = form.querySelector('input[name="size"]:checked'); if (size) p.append("size", size.value);
    form.querySelectorAll('input[name="topic"]:checked').forEach(function (el) { p.append("topic", el.value); });
    if (!forPick) form.querySelectorAll('input[name="qid"]:checked').forEach(function (el) { p.append("qid", el.value); });
    return p;
  }

  // ---------------------------------------------------------------- the summary: what Set will make, exactly
  var seq = 0, wait = null;
  function block(on, why) {
    if (!setBtn) return;
    setBtn.disabled = on;
    if (on) setBtn.setAttribute("title", why); else setBtn.removeAttribute("title");
  }
  function draw(d) {
    sum("questions").textContent = d.questions; sum("questions-word").textContent = plural(d.questions, "question", "questions");
    sum("marks").textContent = d.marks; sum("marks-word").textContent = plural(d.marks, "mark", "marks");
    sum("timer").textContent = d.timer || "set when questions are chosen";
    var list = sum("subjects"); list.textContent = "";
    d.subjects.forEach(function (s) {
      var li = document.createElement("li"), a = document.createElement("span"), b = document.createElement("span");
      a.textContent = s.name; b.textContent = s.count + " " + plural(s.count, "question", "questions"); li.appendChild(a); li.appendChild(b); list.appendChild(li);
    });
    sum("none").hidden = d.questions > 0;
    var notes = sum("notes"); notes.textContent = "";
    d.notes.concat(d.errors).forEach(function (t, i) {
      var li = document.createElement("li"); li.textContent = t; if (i >= d.notes.length) li.className = "field-error"; notes.appendChild(li);
    });
    block(!d.questions || d.errors.length > 0, d.errors.length ? "Fix what the summary says first." : "Tick a topic or pick questions first.");
  }
  function load() {
    var mine = ++seq;
    fetch(form.getAttribute("data-preview") + "?" + choice(false).toString(), { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) { if (!r.ok || (r.headers.get("Content-Type") || "").indexOf("json") < 0) throw new Error(String(r.status)); return r.json(); })
      .then(function (d) { if (mine === seq) draw(d); })
      .catch(function () {
        if (mine !== seq) return;
        var notes = sum("notes"); notes.textContent = "";
        var li = document.createElement("li"); li.textContent = "The summary couldn't be brought up to date just now. Set still checks everything."; notes.appendChild(li);
        block(false);
      });
  }
  function refresh() { clearTimeout(wait); wait = setTimeout(load, 300); }
  if (box) {
    // the page as it arrives: the server drew the summary, so Set waits if it shows nothing to set or a problem (without JavaScript Set always works)
    var errs = sum("notes") ? sum("notes").querySelector(".field-error") : null;
    if (sum("questions")) block(!Number(sum("questions").textContent) || !!errs, errs ? "Fix what the summary says first." : "Tick a topic or pick questions first.");
    form.addEventListener("change", function (e) { if (/^(topic|qid|size|custom_marks|minutes)$/.test(e.target.name || "")) refresh(); });
    form.addEventListener("input", function (e) { if (e.target.name === "custom_marks" || e.target.name === "minutes") refresh(); });
  }
  if (custom) {   // typing a custom length chooses Custom
    var pickCustom = function () { var r = form.querySelector('input[name="size"][value="custom"]'); if (r && !r.checked) { r.checked = true; refresh(); } };
    custom.addEventListener("focus", pickCustom); custom.addEventListener("input", pickCustom);
  }

  // ---------------------------------------------------------------- questions for the ticked topics, in place
  // Scrolls the window to the element on the next frame, once the new list is laid out. An explicit window scroll, not scrollIntoView:
  // WebKit (Safari, and Edge and Firefox on iPhone) shifts the page to keep the button in view when the list appears, then ignores a smooth scrollIntoView.
  function glide(el) {
    var go = function () {
      var margin = parseFloat(window.getComputedStyle(el).scrollMarginTop) || 0;
      var top = Math.max(0, el.getBoundingClientRect().top + (window.pageYOffset || document.documentElement.scrollTop) - margin);
      if ("scrollBehavior" in document.documentElement.style) window.scrollTo({ top: top, behavior: reduce ? "auto" : "smooth" });
      else window.scrollTo(0, top);
    };
    if (window.requestAnimationFrame) window.requestAnimationFrame(go); else go();
  }
  if (showBtn && pick) showBtn.addEventListener("click", function (e) {
    e.preventDefault();
    var keep = {}; form.querySelectorAll('input[name="qid"]:checked').forEach(function (el) { keep[el.value] = true; });
    var p = choice(true); p.set("pick", "1");
    var url = form.getAttribute("data-pick") + "?" + p.toString();
    showBtn.classList.add("is-loading"); showBtn.setAttribute("aria-busy", "true");
    fetch(url, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.text(); })
      .then(function (html) {
        var fresh = new DOMParser().parseFromString(html, "text/html").getElementById("pick");
        if (!fresh) throw new Error("no list");
        pick.innerHTML = fresh.innerHTML;                                  // the portal's own page, escaped by the server
        pick.querySelectorAll('input[name="qid"]').forEach(function (el) { if (keep[el.value]) el.checked = true; });
        var to = document.getElementById("pick-h") || pick;
        if (to.focus) to.focus({ preventScroll: true });
        glide(to);
        refresh();
      })
      .catch(function () { window.location.href = url + "#pick"; })        // the page way, still landing on the questions
      .then(function () { showBtn.classList.remove("is-loading"); showBtn.removeAttribute("aria-busy"); });
  });
})();
