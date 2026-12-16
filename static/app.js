/* Student Desk: small progressive enhancements. Written in ES5 so older browsers run it. */
(function () {
  var html = document.documentElement;
  html.className += " js";

  function on(el, ev, fn) { if (el.addEventListener) el.addEventListener(ev, fn, false); else el.attachEvent("on" + ev, fn); }
  function each(list, fn) { for (var i = 0; i < list.length; i++) fn(list[i], i); }

  // mobile menu
  each(document.querySelectorAll("[data-toggle]"), function (btn) {
    on(btn, "click", function () {
      var nav = document.getElementById(btn.getAttribute("data-toggle"));
      var open = nav.className.indexOf("open") < 0;
      nav.className = open ? nav.className + " open" : nav.className.replace(" open", "");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  });

  // drop-downs that apply as soon as they change
  each(document.querySelectorAll("[data-autosubmit]"), function (sel) { on(sel, "change", function () { sel.form.submit(); }); });

  // tick-all boxes
  each(document.querySelectorAll("[data-check-all]"), function (box) {
    on(box, "click", function () {
      each(document.getElementsByName(box.getAttribute("data-check-all")), function (b) { b.checked = box.checked; });
    });
  });

  var paper = document.getElementById("paper");
  var dirty = false, handingIn = false;

  function countUnanswered() {
    if (!paper) return 0;
    var n = 0;
    each(paper.querySelectorAll(".q"), function (q) {
      var filled = false;
      each(q.querySelectorAll("textarea, input[type=text]"), function (f) { if (f.value.replace(/\s+/g, "") !== "") filled = true; });
      each(q.querySelectorAll("input[type=radio]"), function (r) { if (r.checked) filled = true; });
      if (!filled) n++;
    });
    return n;
  }

  // confirmations
  each(document.querySelectorAll("[data-confirm]"), function (btn) {
    on(btn, "click", function (e) {
      var msg = btn.getAttribute("data-confirm");
      if (paper && btn.value === "submit") {
        var n = countUnanswered();
        if (n > 0) msg = n + " question" + (n === 1 ? " has" : "s have") + " no answer yet. " + msg;
      }
      if (btn.getAttribute("data-confirmed") === "1") { btn.removeAttribute("data-confirmed"); }
      else if (window.StudentDeskConfirm && typeof HTMLDialogElement === "function") {
        if (e.preventDefault) e.preventDefault(); e.returnValue = false;
        window.StudentDeskConfirm(msg, btn, function () { btn.setAttribute("data-confirmed", "1"); btn.click(); });
        return false;
      }
      else if (!window.confirm(msg)) { if (e.preventDefault) e.preventDefault(); e.returnValue = false; return false; }
      if (paper) handingIn = true;
    });
  });

  // copy buttons
  each(document.querySelectorAll("[data-copy]"), function (btn) {
    on(btn, "click", function () {
      var t = document.getElementById(btn.getAttribute("data-copy")); t.select();
      try { document.execCommand("copy"); btn.innerHTML = "Copied"; } catch (err) { btn.innerHTML = "Press Ctrl+C to copy"; }
    });
  });

  // tap a picture to see it larger
  each(document.querySelectorAll("img.zoomable"), function (img) {
    on(img, "click", function () {
      var box = document.createElement("div"); box.className = "lightbox"; box.setAttribute("role", "dialog");
      box.innerHTML = '<img src="' + img.src + '" alt="' + (img.alt || "") + '"><p>Tap anywhere or press Esc to close</p>';
      document.body.appendChild(box);
      var close = function () { if (box.parentNode) box.parentNode.removeChild(box); };
      on(box, "click", close); on(document, "keydown", function (e) { if ((e.keyCode || e.which) === 27) close(); });
    });
  });

  // Help: ask Claude
  var ask = document.getElementById("ask");
  if (ask && window.XMLHttpRequest) {
    on(ask, "submit", function (e) {
      if (e.preventDefault) e.preventDefault();
      var box = document.getElementById("answer"), x = new XMLHttpRequest(), q = ask.question.value;
      box.hidden = false; box.removeAttribute("hidden"); box.innerHTML = '<span class="sr-only">Asking Claude…</span><span class="skeleton w80"></span><span class="skeleton w60"></span><span class="skeleton w40"></span>';
      x.open("POST", ask.getAttribute("data-url")); x.setRequestHeader("Content-Type", "application/x-www-form-urlencoded");
      x.onreadystatechange = function () {
        if (x.readyState !== 4) return;
        var t = "Claude couldn't answer just now. Check the connection, then try again, or use the search."; try { t = JSON.parse(x.responseText).answer; } catch (err) {}
        box.textContent = t;
      };
      x.send("csrf=" + encodeURIComponent(ask.csrf.value) + "&question=" + encodeURIComponent(q));
      return false;
    });
  }

  if (!paper) return;

  // autosave
  var url = paper.getAttribute("data-autosave"), csrf = paper.getAttribute("data-csrf"), saved = document.getElementById("saved");
  on(paper, "input", function () { dirty = true; });
  on(paper, "change", function () { dirty = true; });
  on(paper, "submit", function () { dirty = false; handingIn = true; });
  function save() {
    if (!dirty || !window.FormData || !window.XMLHttpRequest) return;
    dirty = false;
    var xhr = new XMLHttpRequest();
    xhr.open("POST", url, true);
    xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
    xhr.setRequestHeader("X-CSRF", csrf);
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      if (xhr.status === 200) {
        try { var r = JSON.parse(xhr.responseText); if (saved) saved.innerHTML = r.ok ? "Saved at " + r.at : r.msg; } catch (err) {}
      } else {
        dirty = true;
        if (saved) saved.textContent = xhr.status === 0 ? "Not saved yet: the portal can't be reached. Check the Wi-Fi; it will try again."
          : xhr.status === 400 ? "Not saved: this page is out of date. Copy anything you just typed, then refresh the page and paste it back."
          : xhr.status === 403 ? "Not saved: you may have been signed out. Sign in again, then come back to this test."
          : "Not saved yet: the portal had a problem. Your answers are still on the screen and it will try again.";
      }
    };
    xhr.send(new FormData(paper));
  }
  setInterval(save, 15000);
  window.onbeforeunload = function () { if (dirty && !handingIn) { save(); return "Your latest answers haven't been saved yet."; } };

  // exam bar: timer for every assessment, progress, and time spent on each question
  var limit = parseInt(paper.getAttribute("data-limit"), 10) || 0;
  var active = parseInt(paper.getAttribute("data-active"), 10) || 0;
  var timer = document.getElementById("timer"), qtField = document.getElementById("qtimes"), actField = document.getElementById("active");
  var doneN = document.getElementById("done-n"), doneBar = document.getElementById("done-bar"), total = paper.querySelectorAll(".q").length;
  var qtimes = {}; try { qtimes = JSON.parse(qtField.value || "{}"); } catch (err) { qtimes = {}; }
  var current = null;
  function qOf(el) { while (el && el !== paper) { if (el.className && (" " + el.className + " ").indexOf(" q ") >= 0) return el.id.replace("q", ""); el = el.parentNode; } return null; }
  function setCurrent(e) { var t = e.target || e.srcElement; var id = qOf(t); if (id) current = id; }
  on(paper, "focusin", setCurrent); on(paper, "click", setCurrent); on(paper, "input", setCurrent); on(paper, "change", setCurrent);
  if (!("onfocusin" in document)) { each(paper.querySelectorAll("input, textarea"), function (f) { on(f, "focus", setCurrent); }); }
  function visibleQuestion() {
    var mid = (window.innerHeight || document.documentElement.clientHeight) / 2, best = null;
    each(paper.querySelectorAll(".q"), function (q) { var r = q.getBoundingClientRect(); if (!best && r.top <= mid && r.bottom >= mid) best = q.id.replace("q", ""); });
    return best;
  }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function mmss(s) { var neg = s < 0; s = Math.abs(s); var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
    return (neg ? "-" : "") + (h ? h + ":" + pad(m) : m) + ":" + pad(x); }
  function showTime() {
    if (!timer) return;
    if (limit) {
      var left = limit - active;
      timer.innerHTML = mmss(left);
      timer.className = "timer" + (left < 0 ? " over" : (left <= 120 ? " warn" : ""));
      var label = timer.previousSibling; while (label && label.nodeType !== 1) label = label.previousSibling;
      if (label) label.innerHTML = left < 0 ? "Time left (over the limit)" : "Time left";
    } else { timer.innerHTML = mmss(active); }
  }
  function showProgress() {
    var done = total - countUnanswered();
    if (doneN) doneN.innerHTML = done;
    if (doneBar) doneBar.style.width = (total ? Math.round(100 * done / total) : 0) + "%";
  }
  on(paper, "input", showProgress); on(paper, "change", showProgress); showProgress(); showTime();
  // flags for review: listed at the top, warned about when handing in
  function flagList() {
    var out = [], boxes = paper.querySelectorAll("input[data-flag]");
    each(boxes, function (b) {
      var q = qOf(b); var el = document.getElementById("q" + q);
      if (el) el.className = el.className.replace(/ flagged/g, "") + (b.checked ? " flagged" : "");
      if (b.checked) out.push('<a href="#q' + q + '">' + b.getAttribute("data-flag") + "</a>");
    });
    var l = document.getElementById("flag-list"); if (l) l.innerHTML = out.length ? out.join(" ") : "none";
    return out.length;
  }
  on(paper, "change", flagList); flagList();
  var handin = document.getElementById("handin"), submitting = false;
  if (handin) on(handin, "click", function (e) {
    var nf = flagList(), nu = countUnanswered(), msg = "Hand in your answers? You can't change them after this.";
    if (nf || nu) msg = "You have " + (nf ? nf + " flagged" : "") + (nf && nu ? " and " : "") + (nu ? nu + " unanswered" : "") + " question" + ((nf + nu) == 1 ? "" : "s") + ". " + msg;
    if (handin.getAttribute("data-confirmed") === "1") { handin.removeAttribute("data-confirmed"); submitting = true; return true; }
    if (window.StudentDeskConfirm && typeof HTMLDialogElement === "function") {
      if (e.preventDefault) e.preventDefault();
      window.StudentDeskConfirm(msg, handin, function () { handin.setAttribute("data-confirmed", "1"); handin.click(); }, "Hand in");
      return false;
    } else if (!window.confirm(msg)) { if (e.preventDefault) e.preventDefault(); return false; }       // very old browsers only
    submitting = true;
  });
  // exam mode: the clock is the real clock; leaving the page is recorded; time up hands the paper in (if the parent chose that)
  var exam = paper.getAttribute("data-exam") === "1", strict = paper.getAttribute("data-strict") === "1";
  var wall = paper.getAttribute("data-wall"); var wallEnd = wall !== null ? (new Date()).getTime() + parseInt(wall, 10) * 1000 : null;
  if (exam) {
    on(document, "visibilitychange", function () {
      if (document.hidden && window.XMLHttpRequest) { var x = new XMLHttpRequest(); x.open("POST", paper.getAttribute("data-left")); x.setRequestHeader("X-CSRF", paper.getAttribute("data-csrf")); x.setRequestHeader("X-Requested-With", "XMLHttpRequest"); x.send(""); }
    });
    window.onbeforeunload = function (e) { if (!submitting) { if (e) e.preventDefault(); return "Your exam is still running."; } };
    // full screen where the device offers it (not on iPhone); leaving it, or the page, shows a warning and is recorded
    var fsBtn = document.getElementById("go-full"), warn = document.getElementById("left-warning");
    var fsOk = document.documentElement.requestFullscreen && document.fullscreenEnabled;
    if (fsBtn && fsOk) { fsBtn.hidden = false; on(fsBtn, "click", function () { try { document.documentElement.requestFullscreen(); } catch (err) {} }); }
    function left() { if (warn) warn.hidden = false; if (window.XMLHttpRequest) { var x = new XMLHttpRequest(); x.open("POST", paper.getAttribute("data-left")); x.setRequestHeader("X-CSRF", paper.getAttribute("data-csrf")); x.setRequestHeader("X-Requested-With", "XMLHttpRequest"); x.send(); } }
    on(document, "fullscreenchange", function () { if (!document.fullscreenElement && !submitting && fsBtn && fsBtn.getAttribute("data-was") === "1") left(); if (document.fullscreenElement && fsBtn) fsBtn.setAttribute("data-was", "1"); });
    on(document, "visibilitychange", function () { if (!document.hidden && warn) warn.hidden = false; });
    on(paper, "submit", function () { submitting = true; });
  }
  // drawing pads: pen, eraser, graph paper, undo, clear; the picture is saved with the answers
  each(paper.querySelectorAll(".drawpad"), function (pad) {
    var cv = pad.querySelector("canvas"), hid = pad.querySelector("input[type=hidden]"), ctx = cv.getContext("2d");
    var tool = "pen", grid = false, strokes = [], cur = null, base = null;
    function bg() {
      ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, cv.width, cv.height);
      if (!grid) return;
      ctx.strokeStyle = "#CFE0F5"; ctx.lineWidth = 1;
      for (var x = 0; x <= cv.width; x += 20) { ctx.beginPath(); ctx.moveTo(x + 0.5, 0); ctx.lineTo(x + 0.5, cv.height); ctx.stroke(); }
      for (var y = 0; y <= cv.height; y += 20) { ctx.beginPath(); ctx.moveTo(0, y + 0.5); ctx.lineTo(cv.width, y + 0.5); ctx.stroke(); }
    }
    function stroke(s) {
      ctx.strokeStyle = s.t === "eraser" ? "#fff" : "#10182A"; ctx.lineWidth = s.t === "eraser" ? 18 : 2.5; ctx.lineCap = "round"; ctx.lineJoin = "round";
      ctx.beginPath(); ctx.moveTo(s.p[0][0], s.p[0][1]);
      for (var i = 1; i < s.p.length; i++) ctx.lineTo(s.p[i][0], s.p[i][1]);
      if (s.p.length === 1) ctx.lineTo(s.p[0][0] + 0.1, s.p[0][1] + 0.1);
      ctx.stroke();
    }
    function redraw() { bg(); if (base) ctx.drawImage(base, 0, 0, cv.width, cv.height); for (var i = 0; i < strokes.length; i++) stroke(strokes[i]); }
    function keep() {
      hid.value = (strokes.length || base) ? cv.toDataURL("image/png") : "";
      try { hid.dispatchEvent(new Event("input", { bubbles: true })); hid.dispatchEvent(new Event("change", { bubbles: true })); } catch (e) { dirty = true; }
    }
    function pos(e) { var r = cv.getBoundingClientRect(); return [(e.clientX - r.left) * cv.width / r.width, (e.clientY - r.top) * cv.height / r.height]; }
    if (hid.value) { base = new Image(); base.onload = redraw; base.src = hid.value; } else redraw();
    cv.addEventListener("pointerdown", function (e) { e.preventDefault(); if (cv.setPointerCapture) cv.setPointerCapture(e.pointerId); cur = { t: tool, p: [pos(e)] }; strokes.push(cur); redraw(); });
    cv.addEventListener("pointermove", function (e) { if (!cur) return; e.preventDefault(); cur.p.push(pos(e)); redraw(); });
    function end() { if (cur) { cur = null; keep(); } }
    cv.addEventListener("pointerup", end); cv.addEventListener("pointercancel", end); cv.addEventListener("pointerleave", end);
    each(pad.querySelectorAll("[data-act]"), function (b) {
      on(b, "click", function () {
        var act = b.getAttribute("data-act");
        if (act === "pen" || act === "eraser") { tool = act; each(pad.querySelectorAll("[data-act=pen],[data-act=eraser]"), function (x) { x.className = x.className.replace(/ on/g, ""); }); b.className += " on"; }
        else if (act === "grid") { grid = !grid; b.className = grid ? b.className + " on" : b.className.replace(/ on/g, ""); redraw(); if (strokes.length || base) keep(); }
        else if (act === "undo") { strokes.pop(); redraw(); keep(); }
        else if (act === "clear") {
          var wipe = function () { strokes = []; base = null; redraw(); keep(); };
          if (window.StudentDeskConfirm && typeof HTMLDialogElement === "function") window.StudentDeskConfirm("Clear this drawing? This can't be undone.", b, wipe, "Clear drawing");
          else if (window.confirm("Clear this drawing?")) wipe();
        }
      });
    });
  });
  var lastSave = 0;
  // practice: leaving the page (another tab, the home screen, closing it) saves the answers straight away; the timer stops while the page is hidden
  if (!exam) {
    on(document, "visibilitychange", function () { if (document.hidden && !submitting) { dirty = true; save(); } });
    window.addEventListener("pagehide", function () { if (!submitting) { dirty = true; save(); } });
  }
  // the time bar sits just under the page header and turns slim while scrolling through the questions; back at the top it's full again
  (function () {
    var hud = document.getElementById("hud"), sent = document.getElementById("hud-sentinel"), head = document.querySelector("header.top");
    if (!hud) return;
    function setTop() { document.documentElement.style.setProperty("--hud-top", ((head && getComputedStyle(head).position === "sticky") ? head.offsetHeight : 0) + "px"); }
    setTop(); window.addEventListener("resize", setTop);
    function mini() {
      var d = document.getElementById("done-n"), f = document.getElementById("flag-list"), md = document.getElementById("mini-done"), mf = document.getElementById("mini-flags");
      if (md && d) md.textContent = d.textContent + "/" + (md.textContent.split("/")[1] || "");
      if (mf && f) { var n = f.textContent.trim() === "none" ? 0 : f.textContent.split(",").length; mf.textContent = n ? "· " + n + " flagged" : ""; }
    }
    if (sent && window.IntersectionObserver) {
      new IntersectionObserver(function (es) { es.forEach(function (e) { hud.classList.toggle("compact", !e.isIntersecting && e.boundingClientRect.top < 0 + (head ? head.offsetHeight : 0)); mini(); }); },
                               { rootMargin: "-" + ((head && head.offsetHeight) || 0) + "px 0px 0px 0px", threshold: 0 }).observe(sent);
    } else { window.addEventListener("scroll", function () { hud.classList.toggle("compact", window.scrollY > 160); mini(); }, { passive: true }); }
    setInterval(mini, 1000);
  })();
  // idle time and batched heartbeats (version 33): no pointer, keyboard or scroll activity for a while counts as idle; nothing counts while the tab is hidden
  var idle = 0, qidle = {}, sinceBeat = 0, lastActivity = Date.now(), idleAfter = parseInt(paper.getAttribute("data-idle-after") || "60", 10) || 60, beatUrl = paper.getAttribute("data-heartbeat");
  ["pointermove", "pointerdown", "keydown", "wheel", "scroll", "touchstart", "input"].forEach(function (ev) { window.addEventListener(ev, function () { lastActivity = Date.now(); }, { passive: true, capture: true }); });
  document.addEventListener("visibilitychange", function () { if (!document.hidden) lastActivity = Date.now(); else beat(true); });
  window.addEventListener("pagehide", function () { beat(true); });
  function beat(leaving) {
    if (!beatUrl || !window.fetch) return;
    var body = JSON.stringify({ active: active, idle: idle, q: qtimes, qi: qidle });
    try { fetch(beatUrl, { method: "POST", credentials: "same-origin", keepalive: !!leaving, headers: { "Content-Type": "application/json", "X-CSRF": paper.getAttribute("data-csrf") || "" }, body: body }); } catch (e) {}
  }
  setInterval(function () {
    if (wallEnd !== null) {                            // exam mode: real time, even if the page is hidden
      var left = Math.round((wallEnd - (new Date()).getTime()) / 1000);
      if (timer) { timer.innerHTML = mmss(left); timer.className = "timer" + (left < 0 ? " over" : (left <= 120 ? " warn" : "")); }
      if (strict && left <= 0 && !submitting) {
        submitting = true; var act = document.createElement("input"); act.type = "hidden"; act.name = "action"; act.value = "submit"; paper.appendChild(act); paper.submit(); return;
      }
    }
    if (document.hidden) return;                       // only count time while the page is on screen
    var q = current || visibleQuestion();
    if ((Date.now() - lastActivity) / 1000 >= idleAfter) {   // nothing touched for a while: idle, not active
      idle += 1; if (q) qidle[q] = (qidle[q] || 0) + 1;
    } else {
      active += 1;
      if (q) qtimes[q] = (qtimes[q] || 0) + 1;
    }
    if (++sinceBeat >= 15) { sinceBeat = 0; beat(false); }
    qtField.value = JSON.stringify(qtimes); actField.value = active;
    if (wallEnd === null) showTime();
    lastSave += 1;
    if (lastSave >= 30) { lastSave = 0; dirty = true; save(); }   // keep the time saved even without typing
  }, 1000);
})();

/* required fields are marked with a star, and each form says what the star means */
(function () {
  function ready(fn) { if (document.readyState !== "loading") fn(); else document.addEventListener("DOMContentLoaded", fn); }
  ready(function () {
    var forms = [];
    Array.prototype.forEach.call(document.querySelectorAll("input[required], select[required], textarea[required]"), function (el) {
      if (el.type === "hidden") return;
      var lab = el.closest("label") || (el.id && document.querySelector('label[for="' + el.id + '"]'));
      if (lab && !lab.querySelector(".reqmark")) {
        var star = document.createElement("span"); star.className = "reqmark"; star.setAttribute("aria-hidden", "true"); star.textContent = " *";
        var t = null; for (var i = 0; i < lab.childNodes.length; i++) { var n = lab.childNodes[i]; if (n.nodeType === 3 && n.textContent.trim()) { t = n; break; } }
        if (t) { var w = document.createElement("span"); w.className = "lbl-text"; lab.insertBefore(w, t); w.appendChild(t); w.appendChild(star); }   // the star stays on the label's own line
        else lab.insertBefore(star, lab.firstChild);
        lab.classList.add("is-required");
      }
      var f = el.form; if (f && forms.indexOf(f) < 0) forms.push(f);
    });
    forms.forEach(function (f) {
      if (f.querySelector(".formnote")) return;
      var p = document.createElement("p"); p.className = "formnote"; p.textContent = "Fields marked * must be filled in.";
      var first = f.querySelector("label, fieldset"); if (!first) return;
      while (first.parentNode !== f && first.parentNode) first = first.parentNode;          // above the whole layout, never inside a grid cell
      f.insertBefore(p, first);
    });
    Array.prototype.forEach.call(document.querySelectorAll("[data-checkall]"), function (box) {
      box.addEventListener("change", function () {
        Array.prototype.forEach.call(document.querySelectorAll('input[name="' + box.getAttribute("data-checkall") + '"]'), function (c) { c.checked = box.checked; });
      });
    });
    Array.prototype.forEach.call(document.querySelectorAll("[data-copy]"), function (b) {
      b.addEventListener("click", function () {
        var el = document.getElementById(b.getAttribute("data-copy")); if (!el) return;
        var done = function () { b.textContent = "Copied"; setTimeout(function () { b.textContent = "Copy the prompt"; }, 1500); };
        if (navigator.clipboard) navigator.clipboard.writeText(el.textContent).then(done, function () {}); else { var r = document.createRange(); r.selectNodeContents(el); var s = window.getSelection(); s.removeAllRanges(); s.addRange(r); }
      });
    });
  });
})();

/* filter chips: show only the rows of one kind */
(function () {
  function show(listId, state) {
    var list = document.getElementById(listId); if (!list) return;
    Array.prototype.forEach.call(list.children, function (li) { li.hidden = !(state === "all" || li.getAttribute("data-state") === state); });
    Array.prototype.forEach.call(document.querySelectorAll('[data-target="' + listId + '"]'), function (b) { b.classList.toggle("on", b.getAttribute("data-filter") === state); });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest("[data-filter]") : null;
    if (b) { show(b.getAttribute("data-target"), b.getAttribute("data-filter")); return; }
    var p = e.target.closest ? e.target.closest("[data-filter-pick]") : null;
    if (p) show("pending-list", p.getAttribute("data-filter-pick"));
  });
})();

/* sign out after a while without activity (everyone, god mode too): a warning a minute before, "Stay signed in" keeps you */
(function () {
  var b = document.body, secs = parseInt(b.getAttribute("data-idle") || "0", 10); if (!secs) return;
  var last = Date.now(), warned = null;
  function active() { last = Date.now(); if (warned) { warned.remove(); warned = null; } }
  ["mousemove", "keydown", "touchstart", "scroll", "click"].forEach(function (ev) { document.addEventListener(ev, active, { passive: true }); });
  setInterval(function () {
    var idle = (Date.now() - last) / 1000;
    if (idle >= secs) { location.href = b.getAttribute("data-logout") + "?idle=1"; return; }
    if (idle >= secs - 60 && !warned) {
      warned = document.createElement("div"); warned.className = "idlewarn"; warned.setAttribute("role", "alert");
      warned.innerHTML = "You'll be signed out in a minute because nothing has happened for a while. ";
      var btn = document.createElement("button"); btn.className = "btn small"; btn.textContent = "Stay signed in";
      btn.addEventListener("click", function () { fetch(b.getAttribute("data-ping"), { credentials: "same-origin" }); active(); });
      warned.appendChild(btn); document.body.appendChild(warned);
    }
  }, 5000);
})();

/* Set a test: the summary follows the choices as they change */
(function () {
  var sum = document.getElementById("setsummary"); if (!sum) return;
  var form = sum.parentNode.querySelector("form.sheet.form") || document.querySelector("form.sheet.form"); if (!form) return;
  function txt(sel) { var o = sel && sel.options[sel.selectedIndex]; return o ? o.textContent.trim() : ""; }
  function update() {
    var what = form.querySelector("[name=what]"), kind = form.querySelector("[name=kind]"), kid = form.querySelector("select[name=student]");
    var v = what ? what.value : "", card = document.querySelector("[data-existing]");
    if (card) card.hidden = card.getAttribute("data-existing") !== v;
    if (kind) kind.disabled = v.indexOf("a:") === 0;
    var who = kid ? txt(kid) : "";
    if (v && sum.getAttribute("data-preview") && window.fetch) return;     // V38-B19: the preview below says it once its answer is in (no in-between rewrites that move the form)
    sum.textContent = v.indexOf("a:") === 0 ? "You're setting an existing test as it is" + (who ? " for " + who : "") + "." :
      (v ? "You're building a new " + (kind ? txt(kind).toLowerCase() : "test") + (who ? " for " + who : "") + " covering " + txt(what) + "." : "Choose what the test should cover.");
  }
  form.addEventListener("change", update); update();
})();

/* if the session ends for any reason (time-out, signed out elsewhere, server restart), go to sign-in and say why */
(function () {
  var b = document.body, ping = b.getAttribute("data-ping"); if (!ping || !window.fetch) return;
  setInterval(function () {
    fetch(ping, { credentials: "same-origin", redirect: "follow", headers: { "X-Session-Check": "1" } }).then(function (r) {
      if (r.redirected && /\/login/.test(r.url)) location.href = r.url.split("?")[0] + "?expired=1";
    }).catch(function () {});
  }, 60000);
})();

/* if the session ends for any reason, go to the sign-in page with a message (this check doesn't count as activity) */
(function () {
  var b = document.body, ping = b.getAttribute("data-ping"); if (!ping || !window.fetch) return;
  setInterval(function () {
    fetch(ping, { credentials: "same-origin", headers: { "X-Session-Check": "1" } }).then(function (r) {
      if (r.redirected && r.url.indexOf("/login") >= 0 || r.status === 401) location.href = "/login?expired=1";
    }).catch(function () {});
  }, 60000);
})();

/* every data table: drag the edge of a column heading to make it wider or narrower */
(function () {
  Array.prototype.forEach.call(document.querySelectorAll("table.data, table.ttgrid"), function (t) {
    t.classList.add("resizable");
    Array.prototype.forEach.call(t.querySelectorAll("thead th, tr:first-child > th"), function (th) {
      if (th.querySelector(".col-grip")) return;
      var g = document.createElement("span"); g.className = "col-grip"; g.setAttribute("aria-hidden", "true"); th.appendChild(g);
      g.addEventListener("click", function (e) { e.stopPropagation(); });
      g.addEventListener("pointerdown", function (e) {
        e.preventDefault(); e.stopPropagation(); var x0 = e.clientX, w0 = th.getBoundingClientRect().width; g.classList.add("dragging"); if (g.setPointerCapture) g.setPointerCapture(e.pointerId);
        function move(ev) { var w = Math.max(40, w0 + ev.clientX - x0); th.style.width = w + "px"; th.style.minWidth = w + "px"; }
        function up() { g.classList.remove("dragging"); g.removeEventListener("pointermove", move); g.removeEventListener("pointerup", up); }
        g.addEventListener("pointermove", move); g.addEventListener("pointerup", up);
      });
    });
  });
})();
/* Set a test: show the questions, marks and minutes of what is chosen, as it changes */
(function () {
  var sum = document.getElementById("setsummary"); if (!sum || !window.fetch) return;
  var form = document.querySelector("form.sheet.form"); if (!form) return; var url = sum.getAttribute("data-preview"), seq = 0;
  function v(n) { var e = form.querySelector("[name=" + n + "]"); return e ? e.value : ""; }
  function kindLabel(k) { return { "Practice Test": "Practice test", "Surprise Test": "Surprise test", "Activity": "Activity sheet" }[k] || k; }
  function hold() { var h = sum.getBoundingClientRect().height; if (h > (parseFloat(sum.style.minHeight) || 0)) sum.style.minHeight = h + "px"; }   // V38-B19: it never shrinks, so "Set the test" never jumps up
  function done() { hold(); sum.classList.remove("is-updating"); sum.removeAttribute("aria-busy"); }
  function preview() {
    var what = v("what"); if (!what) return; var my = ++seq;
    var q = "?what=" + encodeURIComponent(what) + "&kind=" + encodeURIComponent(v("kind") || "quiz") + "&student=" + encodeURIComponent(v("student"));
    hold(); sum.classList.add("is-updating"); sum.setAttribute("aria-busy", "true");      // the last summary stays, dimmed, until the new one is in
    fetch(url + q, { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (d) {
      if (my !== seq) return;
      if (!d.ok) { sum.textContent = d.msg || "Choose what the test should cover."; done(); return; }
      var mins = v("minutes") ? v("minutes") : d.minutes;
      sum.textContent = (d.existing ? "Setting an existing test: " : "New test: ") + d.title + ". " + d.where + " · " + kindLabel(d.kind) + " · " + d.questions + " questions · " +
        (Math.round(d.marks * 10) / 10) + " marks · " + (mins ? mins + " minutes" : "no time limit") + (d.existing ? "" : " (similar questions are picked when you press Set the test)");
      done();
    }).catch(function () { if (my === seq) done(); });
  }
  form.addEventListener("change", preview); preview();
})();

/* click a column heading to sort the table (numbers, dates and words); click again to reverse */
(function () {
  function key(td) { var t = (td && (td.getAttribute("data-sort") || td.textContent) || "").trim(); var n = t.replace(/[,%£$]/g, "").match(/^-?\d+(\.\d+)?(\s*\/\s*\d+)?$/);
    if (n) return [0, parseFloat(t.replace(/[,%£$]/g, ""))]; var d = Date.parse(t.replace(/^[A-Za-z]{3} /, "").replace(",", "").replace(/ [A-Z]{2,5}$/, "")); return isNaN(d) ? [2, t.toLowerCase()] : [1, d]; }
  Array.prototype.forEach.call(document.querySelectorAll("table.data"), function (t) {
    var body = t.tBodies[0]; if (!body || body.rows.length < 2) return; t.classList.add("sortable");
    Array.prototype.forEach.call(t.querySelectorAll("thead th"), function (th, i) {
      if (!th.textContent.trim()) return; th.classList.add("sortable-col"); th.tabIndex = 0; th.title = "Sort by this column";
      function go() { var asc = th.getAttribute("aria-sort") !== "ascending";
        Array.prototype.forEach.call(t.querySelectorAll("thead th"), function (o) { o.removeAttribute("aria-sort"); }); th.setAttribute("aria-sort", asc ? "ascending" : "descending");
        var rows = Array.prototype.slice.call(body.rows);
        rows.sort(function (a, b) { var x = key(a.cells[i]), y = key(b.cells[i]); var r = x[0] - y[0] || (x[1] < y[1] ? -1 : x[1] > y[1] ? 1 : 0); return asc ? r : -r; });
        rows.forEach(function (r) { body.appendChild(r); }); }
      th.addEventListener("click", go); th.addEventListener("keydown", function (e) { if (e.key === "Enter") go(); });
    });
  });
})();

// "Go back" on error pages: back to the page the person came from (without scripts, the link goes to their home page)
(function () {
  document.querySelectorAll("[data-back]").forEach(function (a) {
    a.addEventListener("click", function (e) { if (window.history.length > 1) { e.preventDefault(); window.history.back(); } });
  });
})();

// "tick all" boxes: a header checkbox with data-check-all="name" ticks every checkbox of that name
(function () {
  document.querySelectorAll("[data-check-all]").forEach(function (all) {
    all.addEventListener("change", function () { document.querySelectorAll('input[type=checkbox][name="' + all.getAttribute("data-check-all") + '"]').forEach(function (c) { if (!c.disabled) c.checked = all.checked; }); });
  });
})();

// version 26: close (×) any message; read aloud; the pace guide in timed tests; flashcards; swipe to skip when marking on a phone
(function () {
  document.querySelectorAll("[data-close]").forEach(function (b) { b.addEventListener("click", function () { var p = b.closest(".flash"); if (p) p.remove(); }); });
  function speak(text) { if (!("speechSynthesis" in window)) return; window.speechSynthesis.cancel(); var u = new SpeechSynthesisUtterance(text.replace(/\s+/g, " ").trim()); u.rate = 0.95; window.speechSynthesis.speak(u); }
  document.querySelectorAll(".readaloud").forEach(function (b) {
    if (!("speechSynthesis" in window)) { b.remove(); return; }
    b.addEventListener("click", function () {
      var t = b.hasAttribute("data-read-self") ? b.closest("[data-card]").querySelector(".fback:not([hidden])") || b.closest("[data-card]").querySelector(".ffront") : document.querySelector(b.getAttribute("data-read"));
      if (t) speak(t.textContent);
    });
  });
  var pace = document.getElementById("pace");
  if (pace) {
    var limit = parseInt(pace.getAttribute("data-limit"), 10) || 0, start = Date.now(), before = parseInt(pace.getAttribute("data-active"), 10) || 0;
    var qs = Array.prototype.slice.call(document.querySelectorAll(".q[data-marks]")), total = qs.reduce(function (s, q) { return s + (parseFloat(q.getAttribute("data-marks")) || 0); }, 0);
    function answered(q) { return Array.prototype.some.call(q.querySelectorAll("textarea.answer, input[type=radio]:checked, input[type=text], select"), function (el) {
      if (el.type === "radio") return /^q\d+/.test(el.name) || el.name.indexOf("t") === 0; return (el.value || "").trim() !== ""; }); }
    function tick() {
      if (!limit || !total) return;
      var mins = (before + (Date.now() - start) / 1000) / 60, done = qs.reduce(function (s, q) { return s + (answered(q) ? (parseFloat(q.getAttribute("data-marks")) || 0) : 0); }, 0);
      var expected = total * Math.min(1, mins * 60 / limit), cls = done >= expected + 2 ? "ahead" : done >= expected - 2 ? "ontrack" : "behind";
      pace.className = "pace small " + cls;
      pace.textContent = "Pace (about a minute a mark): " + Math.round(done) + " of " + Math.round(total) + " marks answered after " + Math.floor(mins) + " min. " +
        (cls === "behind" ? "A little behind: move on from anything you're stuck on." : cls === "ahead" ? "Ahead: use the time to check." : "On track.");
    }
    tick(); setInterval(tick, 20000); document.addEventListener("input", tick); document.addEventListener("change", tick);
  }
  var deck = document.querySelector("[data-deck]");
  if (deck) {
    var cards = Array.prototype.slice.call(deck.querySelectorAll("[data-card]")), order = cards.map(function (_, i) { return i; }), pos = 0, known = 0;
    var flip = deck.querySelector("[data-flip]"), ok = deck.querySelector("[data-known]"), again = deck.querySelector("[data-again]");
    function show() { cards.forEach(function (c) { c.hidden = true; c.querySelector(".fback").hidden = true; });
      if (!order.length) { flip.hidden = ok.hidden = again.hidden = true; deck.querySelector("[data-finished]").hidden = false; return; }
      cards[order[0]].hidden = false; flip.hidden = false; ok.hidden = again.hidden = true; deck.querySelector("[data-pos]").textContent = (known + 1); deck.querySelector("[data-done]").textContent = known; }
    flip.addEventListener("click", function () { cards[order[0]].querySelector(".fback").hidden = false; flip.hidden = true; ok.hidden = again.hidden = false; });
    ok.addEventListener("click", function () { order.shift(); known++; show(); });
    again.addEventListener("click", function () { order.push(order.shift()); show(); });
    show();
  }
  var sw = document.querySelector("[data-swipe-skip]");
  if (sw) { var x0 = null; sw.addEventListener("touchstart", function (e) { x0 = e.touches[0].clientX; }, { passive: true });
    sw.addEventListener("touchend", function (e) { if (x0 === null) return; var dx = e.changedTouches[0].clientX - x0; x0 = null; if (dx < -90) { var b = sw.querySelector("[data-skip]"); if (b) b.click(); } }); }
})();

// ---------------------------------------------------------------- version 27: shared confirm dialog, loading buttons, plain-language form checks
(function () {
  // one confirm dialog for the whole portal (Escape or Cancel keeps things as they were)
  var dlg = null;
  window.StudentDeskConfirm = function (msg, btn, go, okLabel) {
    if (!dlg) {
      dlg = document.createElement("dialog"); dlg.className = "modal"; dlg.setAttribute("aria-labelledby", "modal-title");
      dlg.innerHTML = '<form method="dialog"><div class="modal-body"><h2 id="modal-title">Please confirm</h2><p data-msg></p></div>' +
        '<div class="modal-actions"><button value="cancel" class="btn ghost" data-cancel>Cancel</button><button value="ok" class="btn" data-ok>Continue</button></div></form>';
      document.body.appendChild(dlg);
    }
    dlg.querySelector("[data-msg]").textContent = msg;
    var ok = dlg.querySelector("[data-ok]"), label = (btn.textContent || "").trim();
    ok.textContent = okLabel || (label && label.length < 40 && label !== "×" ? label : "Continue");
    ok.className = "btn" + (btn.classList.contains("danger") || /delete|remove|turn off|clear|restore|stop/i.test(label) ? " danger" : "");
    dlg.onclose = function () { if (dlg.returnValue === "ok") go(); btn.focus && btn.focus(); };
    dlg.returnValue = ""; dlg.showModal(); dlg.querySelector("[data-cancel]").focus();
  };

  // a button that sends a form shows it's working, and can't be pressed twice (its name and value are still sent)
  document.addEventListener("submit", function (e) {
    var f = e.target; if (e.defaultPrevented || !f || (f.method || "").toLowerCase() !== "post" || f.target) return;
    var b = e.submitter || f.querySelector("button[type=submit], button:not([type])");
    if (b && b.classList.contains("btn") && !b.classList.contains("is-loading")) {
      b.classList.add("is-loading"); b.setAttribute("aria-busy", "true");
      setTimeout(function () { b.classList.remove("is-loading"); b.removeAttribute("aria-busy"); }, 12000);
    }
    // a form marked data-once (setting a practice) is sent once: its button stays disabled until the page is drawn again (V38 R7, D38-59)
    if (b && f.hasAttribute("data-once")) setTimeout(function () { b.disabled = true; b.setAttribute("aria-disabled", "true"); }, 0);
  });
  window.addEventListener("pageshow", function () { document.querySelectorAll(".btn.is-loading").forEach(function (b) { b.classList.remove("is-loading"); b.removeAttribute("aria-busy"); }); });

  // form checks in plain words, under the box (instead of the browser's bubble)
  function message(el) {
    var v = el.validity, n = function (x) { return x !== "" && x !== null ? x : null; };
    if (v.valueMissing) return el.type === "checkbox" ? "Tick this to continue." : el.tagName === "SELECT" || el.type === "radio" ? "Choose one." : el.type === "file" ? "Choose a file." : "Please fill this in.";
    if (v.typeMismatch) return el.type === "email" ? "Enter an email address, like name@example.com." : el.type === "url" ? "Enter a web address starting with https://." : "Check what you typed.";
    if (v.badInput) return el.type === "number" ? "Enter a number." : el.type === "date" ? "Enter a date." : "Check what you typed.";
    if (v.rangeUnderflow || v.rangeOverflow) { var lo = n(el.min), hi = n(el.max); return lo && hi ? "Use a number from " + lo + " to " + hi + "." : lo ? "Use " + lo + " or more." : "Use " + hi + " or less."; }
    if (v.stepMismatch) return "Use a whole number.";
    if (v.tooShort) return "Use at least " + el.minLength + " characters (you have " + el.value.length + ").";
    if (v.tooLong) return "Use at most " + el.maxLength + " characters.";
    if (v.patternMismatch) return el.title || "Check the format.";
    return el.validationMessage;
  }
  function holder(el) { return el.type === "radio" || el.type === "checkbox" ? (el.closest("fieldset") || el.closest("label") || el) : el; }
  function show(el) {
    var h = holder(el), id = (el.id || el.name || "f").replace(/[^A-Za-z0-9_-]/g, "") + "-err", p = h.parentNode && h.parentNode.querySelector("#" + id);
    if (!p) { p = document.createElement("p"); p.className = "field-error"; p.id = id; p.setAttribute("role", "alert"); h.insertAdjacentElement("afterend", p); }
    p.textContent = message(el); el.setAttribute("aria-invalid", "true"); el.setAttribute("aria-describedby", id);
  }
  function clear(el) {
    if (el.getAttribute("aria-invalid") !== "true" || !el.checkValidity()) return;
    el.removeAttribute("aria-invalid"); var id = el.getAttribute("aria-describedby"); var p = id && document.getElementById(id); if (p && p.classList.contains("field-error")) p.remove();
  }
  var first = null, timer = null;
  document.addEventListener("invalid", function (e) {
    var el = e.target; e.preventDefault(); show(el);
    if (!first) { first = el; clearTimeout(timer); timer = setTimeout(function () { if (first) { first.focus(); first.scrollIntoView({ block: "center", behavior: "smooth" }); } first = null; }, 0); }
  }, true);
  document.addEventListener("input", function (e) { if (e.target.willValidate) clear(e.target); }, true);
  document.addEventListener("change", function (e) { if (e.target.willValidate) clear(e.target); }, true);
  document.addEventListener("blur", function (e) { var el = e.target; if (el.willValidate && el.value && !el.checkValidity()) show(el); }, true);
})();

// ---------------------------------------------------------------- version 31: tooltips for chart points and bars (mouse, keyboard and touch)
(function () {
  var tip = null, owner = null;
  function show(el) {
    if (!tip) { tip = document.createElement("div"); tip.className = "charttip"; tip.setAttribute("role", "tooltip"); document.body.appendChild(tip); }
    tip.textContent = el.getAttribute("data-tip"); tip.hidden = false; owner = el;
    var r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
    var x = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), document.documentElement.clientWidth - w - 8), y = r.top - h - 10;
    if (y < 8) y = r.bottom + 10;
    tip.style.left = (x + window.scrollX) + "px"; tip.style.top = (y + window.scrollY) + "px";
  }
  function hide() { if (tip) tip.hidden = true; owner = null; }
  document.addEventListener("mouseover", function (e) { var el = e.target.closest && e.target.closest("[data-tip]"); if (el) show(el); });
  document.addEventListener("mouseout", function (e) { var el = e.target.closest && e.target.closest("[data-tip]"); if (el && el === owner) hide(); });
  document.addEventListener("focusin", function (e) { var el = e.target.closest && e.target.closest("[data-tip]"); if (el) show(el); });
  document.addEventListener("focusout", function (e) { if (e.target === owner) hide(); });
  document.addEventListener("click", function (e) { var el = e.target.closest && e.target.closest("[data-tip]"); if (el) { if (owner === el) hide(); else show(el); } else hide(); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") hide(); });
  window.addEventListener("scroll", hide, { passive: true });
})();

// ---------------------------------------------------------------- version 32: filters that update their section in place (no reload, no jump to the top)
(function () {
  function refresh(form, focusName) {
    var sel = form.getAttribute("data-partial"), box = document.querySelector(sel); if (!box || !window.fetch || !window.DOMParser) { form.submit(); return; }
    var url = form.getAttribute("action").split("#")[0] + "?" + new URLSearchParams(new FormData(form)).toString();
    box.setAttribute("aria-busy", "true"); box.classList.add("is-updating");
    fetch(url, { credentials: "same-origin", headers: { "X-Requested-With": "fetch" } }).then(function (r) { return r.ok ? r.text() : Promise.reject(r.status); }).then(function (txt) {
      var doc = new DOMParser().parseFromString(txt, "text/html"), fresh = doc.querySelector(sel);
      if (!fresh) { form.submit(); return; }
      box.innerHTML = fresh.innerHTML; box.removeAttribute("aria-busy"); box.classList.remove("is-updating");
      if (window.history && history.replaceState) history.replaceState(null, "", url + sel);
      var f2 = box.querySelector("form[data-partial]"); bind(f2);
      var el = focusName && f2 && f2.elements[focusName]; if (el) el.focus({ preventScroll: true });
    }).catch(function () { form.submit(); });
  }
  function bind(form) {
    if (!form || form.__bound) return; form.__bound = true;
    form.addEventListener("change", function (e) { if (e.target.name) refresh(form, e.target.name); });
    form.addEventListener("submit", function (e) { e.preventDefault(); refresh(form, null); });
  }
  document.querySelectorAll("form[data-partial]").forEach(bind);
})();

// SD-011: on Admin > Users > Add an account, the User type list offers only the types that fit the chosen role
(function () {
  document.querySelectorAll("select[data-role-select]").forEach(function (roleSel) {
    var form = roleSel.form, typeSel = form && form.querySelector("select[data-type-select]");
    if (!typeSel) return;
    function sync() {
      var role = roleSel.value, keep = typeSel.selectedOptions[0], first = null;
      typeSel.querySelectorAll("optgroup[data-role]").forEach(function (og) {
        var on = og.getAttribute("data-role") === role;
        og.disabled = !on; og.hidden = !on;
        if (on && !first) first = og.querySelector("option");
      });
      if (!keep || keep.parentNode.disabled) { if (first) typeSel.value = first.value; }
    }
    roleSel.addEventListener("change", sync); sync();
  });
})();

// ---------------------------------------------------------------- 37.0 testing, Phase 5
// SD-020: a table that scrolls sideways becomes a named region in the Tab order, so it can be reached and scrolled with the arrow keys
// (and stops being one when the window is wide enough to show all of it).
(function () {
  function heading(box) {
    var t = box.querySelector("table"), own = t && (t.getAttribute("aria-label") || (t.caption && t.caption.textContent));
    if (own) return own.trim();
    for (var p = box; p && p !== document.body; p = p.parentElement) {
      for (var s = p.previousElementSibling; s; s = s.previousElementSibling) {
        if (/^H[1-4]$/.test(s.tagName)) return s.textContent.trim();
        var h = s.querySelector && s.querySelector("h1, h2, h3, h4"); if (h) return h.textContent.trim();
      }
    }
    return "Table";
  }
  function regions() {
    document.querySelectorAll(".tscroll").forEach(function (box) {
      var wide = box.scrollWidth > box.clientWidth + 1, ours = box.getAttribute("data-region") === "auto";
      if (wide && !box.hasAttribute("tabindex")) {
        box.setAttribute("tabindex", "0"); box.setAttribute("role", "region"); box.setAttribute("data-region", "auto");
        if (!box.getAttribute("aria-label")) box.setAttribute("aria-label", heading(box).replace(/\s+/g, " ").slice(0, 80) + " (scrolls sideways)");
      } else if (!wide && ours) {
        ["tabindex", "role", "data-region", "aria-label"].forEach(function (a) { box.removeAttribute(a); });
      }
    });
  }
  // SD-017: a link that stands on its own (its parent holds little else) is marked data-solo: on a phone the stylesheet gives it a 44 px
  // tap target. A link inside a sentence keeps the line's height (WCAG 2.5.5 exception).
  function solo() {
    document.querySelectorAll("main a[href]:not([class])").forEach(function (a) {
      var p = a.parentElement; if (!p || a.closest("svg")) return;
      if ((p.innerText || "").trim().length <= (a.innerText || "").trim().length + 15) a.setAttribute("data-solo", ""); else a.removeAttribute("data-solo");
    });
  }
  function run() { regions(); solo(); }
  var timer = null;
  function later() { if (!timer) timer = setTimeout(function () { timer = null; run(); }, 150); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run); else run();
  window.addEventListener("resize", later);
  window.addEventListener("load", later);
  if (window.MutationObserver && document.querySelector("main")) new MutationObserver(later).observe(document.querySelector("main"), {childList: true, subtree: true});
})();
/* Admin > Users on a phone: every account is a name that opens on its own, instead of a long page of forms (V38-K12).
   Wider screens, and browsers without scripts, keep every account open. The account a save comes back to (#u12) opens. */
(function () {
  var cards = document.querySelectorAll("details.ucard"); if (!cards.length || !window.matchMedia) return;
  var narrow = window.matchMedia("(max-width: 600px)");
  function target() { var id = decodeURIComponent(location.hash.slice(1)); return id ? document.getElementById(id) : null; }
  function fit() { var t = target(); Array.prototype.forEach.call(cards, function (d) { d.open = !narrow.matches || d === t; }); }
  fit();
  if (narrow.addEventListener) narrow.addEventListener("change", fit); else if (narrow.addListener) narrow.addListener(fit);
  window.addEventListener("hashchange", function () { var t = target(); if (t && t.classList.contains("ucard")) { t.open = true; t.scrollIntoView(); } });
})();
