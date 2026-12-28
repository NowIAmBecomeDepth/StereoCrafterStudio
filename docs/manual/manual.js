/* manual.js -- "On this page": the page's sections down its left side on a wide window (user, 2026-12-25, the
   Liquid Glass redesign). Each section is listed, and the one being read opens to show its own headings. It
   also marks where you are. In the offline copy, where every page is on one page, it lists them all. A narrow
   window doesn't show it (manual.css). */
(function () {
  "use strict";
  function say(s) { return (window.MANUAL_TEXT || {})[s] || s; }   // the page's language (translate.py)
  var heads = Array.prototype.slice.call(document.querySelectorAll(".section > h2"));
  if (heads.length < 2) return;                          // the contents page
  function label(h) {
    var c = h.cloneNode(true);
    Array.prototype.forEach.call(c.querySelectorAll(".anchor"), function (a) { a.remove(); });
    return c.textContent.replace(/\s+/g, " ").trim();
  }
  function link(h, id) {
    var a = document.createElement("a");
    a.href = "#" + id;
    a.textContent = label(h);
    return a;
  }
  var bar = document.createElement("nav"), marks = [];
  bar.className = "sidebar";
  bar.setAttribute("aria-label", say("On this page"));
  bar.innerHTML = "<b>" + say("On this page") + "</b>";
  heads.forEach(function (h, i) {
    var sec = h.parentNode;
    if (!sec.id) sec.id = "sec-" + i;
    var a = link(h, sec.id), subs = document.createElement("div");
    subs.className = "subs";
    bar.appendChild(a);
    marks.push({ el: h, a: a, subs: subs });
    Array.prototype.forEach.call(sec.querySelectorAll("h3"), function (s, j) {
      if (s.closest(".toc")) return;
      if (!s.id) s.id = sec.id + "-" + j;
      var b = link(s, s.id);
      subs.appendChild(b);
      marks.push({ el: s, a: b, subs: subs });
    });
    bar.appendChild(subs);
  });
  document.body.appendChild(bar);
  document.body.classList.add("has-sidebar");

  var now = null, queued = false;
  function mark() {
    queued = false;
    var m = marks[0];
    for (var i = 0; i < marks.length; i++) { if (marks[i].el.getBoundingClientRect().top > 110) break; m = marks[i]; }
    if (m === now) return;
    if (now) { now.a.classList.remove("on"); if (now.subs !== m.subs) now.subs.classList.remove("open"); }
    now = m;
    m.a.classList.add("on");
    m.subs.classList.add("open");
    var r = m.a.getBoundingClientRect(), b = bar.getBoundingClientRect();
    if (r.top < b.top || r.bottom > b.bottom) bar.scrollTop += r.top - b.top - b.height / 3;
  }
  addEventListener("scroll", function () { if (!queued) { queued = true; requestAnimationFrame(mark); } }, { passive: true });
  mark();
})();
