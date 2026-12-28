/* glass.js -- the manual's Liquid Glass, bent for real (user, 2026-12-25: "make it more bending and refractive glass
   like the panels in studio"): one small WebGL picture behind the page takes a light streak backdrop and bends it through every panel with Studio's own glass (studio/qml/Studio/shaders/liquid_glass.frag:
   the rim's quarter-circle bend, the shallow lens over the top, red / blue split, the gathered rim line, the shadow).
   It draws when the page is scrolled or resized, never on its own: the graphics card may be busy with a job.
   The picture is fixed to the window (user, 2026-12-25: "when i scroll the background shakes" -- it lay in the page
   and was put back a frame late): the backdrop can't move, and only a panel's top and bottom edge can trail its text,
   by a frame. The same detail all the time, so nothing changes when a scroll starts or stops. No WebGL: manual.css's plain glass stays.
   The backdrops (user, 2026-12-25: no stripes; "a few of the light streak ones, one dark blue, one red, and one rainbow
   all with film grain") are drawn after Studio's light leaks (liquid_backdrop.frag), once each time one is chosen or the
   window changes size. The film grain is a still tile over it, one screen pixel a grain. The caption has the choice. */
(function () {
  "use strict";
  var MAX = 24, EDGE = 220;
  var VERT = "attribute vec2 a; void main() { gl_Position = vec4(a, 0.0, 1.0); }";
  var FRAG = [
    "precision highp float;",
    "uniform vec2 view;",                   // the window, css px
    "uniform vec2 canv;",                   // the picture, css px
    "uniform float dpr;",
    "uniform int count;",
    "uniform vec3 tint;",                   // the panels' own dark, a little of the backdrop's colour
    "uniform vec4 box[" + MAX + "];",       // centre x, y, half width, half height (css px in the picture)
    "uniform vec4 look[" + MAX + "];",      // radius, bevel, darkening, strength
    "const float EDGE = " + EDGE + ".0;",
    "float sd(vec2 p, vec2 b, float r) { vec2 q = abs(p) - b + r; return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r; }",
    "uniform sampler2D back;",              // the backdrop, drawn by BACK, reaching EDGE px past the window
    "vec3 backdrop(vec2 p) { vec2 t = (p + EDGE) / (view + 2.0 * EDGE); return texture2D(back, vec2(t.x, 1.0 - t.y)).rgb; }",
    "void main() {",
    "  vec2 p = vec2(gl_FragCoord.x, canv.y * dpr - gl_FragCoord.y) / dpr;",
    "  vec2 off = vec2(0.0); float split = 0.0, dark = 0.0, add = 0.0, sh = 0.0, shade = 0.0;",
    "  for (int i = 0; i < " + MAX + "; i++) {",
    "    if (i >= count) break;",
    "    vec4 b = box[i], k = look[i];",
    "    vec2 q = p - b.xy, h = b.zw;",
    "    float r = min(k.x, min(h.x, h.y));",
    "    float d = sd(q, h, r);",
    "    if (d > 60.0) continue;",
    "    if (d > 0.0) {",
    "      float ds = max(sd(q - vec2(0.0, 12.0), h, r), 0.0);",
    "      sh = max(sh, 0.42 * exp(-ds / 18.0) * smoothstep(60.0, 0.0, d) * min(k.w, 1.0)); continue;",
    "    }",
    "    vec2 e = vec2(0.75, 0.0);",
    "    vec2 g = vec2(sd(q + e.xy, h, r) - sd(q - e.xy, h, r), sd(q + e.yx, h, r) - sd(q - e.yx, h, r));",
    "    vec2 n = length(g) > 1e-5 ? normalize(g) : vec2(0.0);",
    "    float bw = max(min(k.y, min(h.x, h.y)), 1.0);",
    "    float ub = 1.0 - clamp(-d / bw, 0.0, 1.0);",
    "    float slope = min(ub / sqrt(max(1.0 - ub * ub, 0.02)), 3.0);",
    "    off += -n * slope * k.w * min(bw, 48.0) * 0.85;",                    // the rim: bent inward, a convex edge
    "    vec2 c = q / max(h, vec2(1.0));",
    "    off += -c * dot(c, c) * k.w * min(min(h.x, h.y), 420.0) * 0.16;",    // the shallow lens: lines behind bow
    "    off += -q * vec2(1.0, min(1.0, 420.0 / h.y)) * 0.06 * k.w;",         // a little enlarged, as through a thick slab
    "    split = max(split, (0.05 + ub) * k.w);",
    "    float flat_ = smoothstep(0.12, 0.95, 1.0 - ub);",
    "    dark = 1.0 - (1.0 - dark) * (1.0 - k.z * mix(0.16, 1.0, flat_));",
    "    vec2 L = vec2(0.7071, -0.7071);",                                    // lit from the upper right
    "    float f = dot(n, L);",
    "    float gather = 0.4 + 0.78 * f * f;",
    "    float rim = pow(ub, 8.9);",
    "    add += 0.34 * rim * (max(f, 0.0) * 0.45 + max(-f, 0.0) * 0.18);",
    "    add += 0.52 * smoothstep(1.7, 0.0, -d) * gather;",
    "    add += 0.13 * exp(d / 14.0) * pow(max(f, 0.0), 1.5);",               // the sheen, a little inside the lit edge
    "    shade = max(shade, 0.22 * pow(ub, 2.5) * max(-f, 0.0));",            // the slab's thickness, on the far side
    "  }",
    "  vec2 w = p;",
    "  vec3 col;",
    "  if (split > 0.001) {",
    "    col = vec3(backdrop(w + off * (1.0 + 0.13 * split)).r, backdrop(w + off).g, backdrop(w + off * (1.0 - 0.13 * split)).b);",
    "  } else col = backdrop(w);",
    "  col = mix(col, tint, dark);",
    "  col = col * (1.0 - sh) * (1.0 - shade) + add;",
    "  gl_FragColor = vec4(clamp(col, 0.0, 1.0), 1.0);",
    "}"
  ].join("\n");

  // the light streaks: Studio's beams and flares (liquid_backdrop.frag's light leaks), in three colours
  var BACK = [
    "precision highp float;",
    "uniform vec2 view; uniform float scale; uniform int which;",
    "vec3 hue(float t) { t = clamp(t, 0.0, 1.0); return clamp(vec3(abs(t * 6.0 - 3.0) - 1.0, 2.0 - abs(t * 6.0 - 2.0), 2.0 - abs(t * 6.0 - 4.0)), 0.0, 1.0); }",
    "vec2 along(vec2 p, vec2 o, float a, float w) { vec2 d = vec2(cos(a), sin(a)); return vec2(dot(p - o, vec2(-d.y, d.x)) / w, dot(p - o, d)); }",
    "float reach(float s, float len) { return smoothstep(-len * 0.08, len * 0.05, s) * exp(-max(s - len, 0.0) / (len * 0.35)); }",
    "vec3 beam(vec2 p, vec2 o, float a, float w, float len, vec3 c0, vec3 c1, float k) {",
    "  vec2 u = along(p, o, a, w); return mix(c0, c1, clamp(u.y / len, 0.0, 1.0)) * exp(-u.x * u.x * 1.4) * reach(u.y, len) * k; }",
    "vec3 rainbow(vec2 p, vec2 o, float a, float w, float len, float h0, float h1, float k) {",
    "  vec2 u = along(p, o, a, w); float t = mix(h0, h1, u.x * 0.5 + 0.5); t += 0.045 * sin((t - 0.333) * 6.2832);\n" +
    "  return mix(hue(t), vec3(1.0), 0.08) * exp(-pow(abs(u.x), 3.0) * 0.9) * reach(u.y, len) * k; }",
    "vec3 glow(vec2 uv, vec2 c, vec2 r, vec3 col) { vec2 d = (uv - c) / r; return col * exp(-dot(d, d)); }",
    "vec3 flare(vec2 p, vec2 o, vec2 r, float a, vec3 tint, float k) {",
    "  vec2 d = p - o; vec2 q = vec2(cos(a) * d.x + sin(a) * d.y, -sin(a) * d.x + cos(a) * d.y) / r; float rr = length(q);",
    "  return tint * (exp(-rr * rr * 3.0) + 0.5 * exp(-(rr - 0.6) * (rr - 0.6) * 6.0)) * k * exp(-rr * rr * 0.6); }",
    "void main() {",
    "  vec2 p = vec2(gl_FragCoord.x / scale, view.y + " + 2 * EDGE + ".0 - gl_FragCoord.y / scale) - " + EDGE + ".0;",
    "  vec2 uv = p / view; float W = view.x, S = view.y, t = clamp(uv.y * 0.6 + uv.x * 0.4, 0.0, 1.0); vec3 c;",
    "  if (which == 0) {",                                                     // dark blue
    "    c = mix(vec3(0.030, 0.075, 0.215), vec3(0.010, 0.022, 0.080), t);",
    "    c += glow(uv, vec2(0.95, 0.0), vec2(0.55, 0.60), vec3(0.02, 0.09, 0.30));",
    "    c += beam(p, vec2(W * 0.97, -S * 0.08), 2.30, S * 0.105, S * 1.35, vec3(0.16, 0.42, 1.0), vec3(0.08, 0.20, 0.95), 0.62);",
    "    c += beam(p, vec2(W * 0.90, -S * 0.08), 2.22, S * 0.014, S * 1.25, vec3(0.40, 0.55, 1.0), vec3(0.22, 0.36, 1.0), 0.45);",
    "    c += beam(p, vec2(-W * 0.03, S * 0.30), 0.42, S * 0.045, W * 0.62, vec3(0.10, 0.45, 0.95), vec3(0.22, 0.25, 0.95), 0.50);",
    "    c += beam(p, vec2(-W * 0.03, S * 0.86), -0.10, S * 0.008, W * 0.75, vec3(0.45, 0.85, 1.0), vec3(0.35, 0.50, 1.0), 0.45);",
    "    c += flare(p, vec2(W * 0.90 - S * 0.52, S * 0.61), vec2(S * 0.09, S * 0.024), -0.85, vec3(0.30, 0.55, 1.0), 0.40);",
    "  } else if (which == 1) {",                                              // red
    "    c = mix(vec3(0.225, 0.030, 0.050), vec3(0.075, 0.008, 0.020), t);",
    "    c += glow(uv, vec2(0.85, 0.0), vec2(0.60, 0.55), vec3(0.28, 0.03, 0.03));",
    "    c += beam(p, vec2(W * 0.90, -S * 0.08), 1.98, S * 0.105, S * 1.35, vec3(1.0, 0.20, 0.13), vec3(0.95, 0.08, 0.22), 0.78);",
    "    c += beam(p, vec2(W * 0.83, -S * 0.08), 1.90, S * 0.014, S * 1.25, vec3(1.0, 0.50, 0.34), vec3(1.0, 0.24, 0.24), 0.45);",
    "    c += beam(p, vec2(-W * 0.03, S * 0.74), -0.26, S * 0.045, W * 0.62, vec3(1.0, 0.24, 0.10), vec3(0.85, 0.08, 0.30), 0.52);",
    "    c += beam(p, vec2(-W * 0.03, S * 0.94), -0.10, S * 0.008, W * 0.75, vec3(1.0, 0.60, 0.42), vec3(1.0, 0.28, 0.35), 0.45);",
    "    c += flare(p, vec2(W * 0.83 - S * 0.225, S * 0.58), vec2(S * 0.09, S * 0.024), 1.90, vec3(1.0, 0.42, 0.28), 0.38);",
    "  } else {",                                                             // rainbow
    "    c = mix(vec3(0.085, 0.040, 0.090), vec3(0.030, 0.022, 0.070), t);",
    "    c += glow(uv, vec2(0.0, 0.0), vec2(0.45, 0.55), vec3(0.17, 0.02, 0.05));",
    "    c += rainbow(p, vec2(W * 0.99, -S * 0.10), 2.30, S * 0.165, S * 1.45, 0.76, 0.0, 0.82);",
    "    c += rainbow(p, vec2(-W * 0.03, S * 0.24), 0.36, S * 0.055, W * 0.66, 0.0, 0.76, 0.55);",
    "    c += beam(p, vec2(-W * 0.03, S * 0.90), -0.12, S * 0.008, W * 0.75, vec3(0.50, 0.95, 1.0), vec3(1.0, 0.40, 0.90), 0.45);",
    "  }",
    "  c *= 1.0 - 0.40 * smoothstep(0.25, 0.80, length((uv - 0.5) * vec2(1.0, 1.2)));",
    "  gl_FragColor = vec4(clamp(c, 0.0, 1.0), 1.0);",
    "}"
  ].join("\n");

  // which backdrop: three dots in the caption; kept for the next page and the next visit
  function say(s) { return (window.MANUAL_TEXT || {})[s] || s; }   // the page's language (translate.py)
  var root = document.documentElement, KEY = "manual-backdrop", dots = [];
  var CHOICES = [["blue", "Dark blue"], ["red", "Red"], ["rainbow", "Rainbow"]];
  function kept() { try { return localStorage.getItem(KEY); } catch (e) { return null; } }
  function chosen() { for (var i = 0; i < CHOICES.length; i++) if (CHOICES[i][0] === root.dataset.backdrop) return i; return 0; }
  function choose(name) {
    root.dataset.backdrop = name;
    dots.forEach(function (b, i) { b.setAttribute("aria-pressed", String(i === chosen())); });
  }
  var changed = function () {}, bar = document.querySelector(".caption");
  if (bar) {
    var pick = document.createElement("div");
    pick.className = "backdrops"; pick.setAttribute("role", "group"); pick.setAttribute("aria-label", say("Backdrop"));
    CHOICES.forEach(function (c) {
      var b = document.createElement("button");
      b.type = "button"; b.className = c[0]; b.title = say(c[1] + " backdrop"); b.setAttribute("aria-label", b.title);
      b.addEventListener("click", function () { choose(c[0]); try { localStorage.setItem(KEY, c[0]); } catch (e) {} changed(); });
      dots.push(b); pick.appendChild(b);
    });
    bar.appendChild(pick);
  }
  var first = kept();
  choose(CHOICES.some(function (c) { return c[0] === first; }) ? first : "blue");

  // the film grain: one still tile, a grain to a screen pixel, light and dark, a little coloured
  var film = document.createElement("div");
  film.className = "film"; film.setAttribute("aria-hidden", "true");
  document.body.insertBefore(film, document.body.firstChild);
  (function () {
    var N = 320, t = document.createElement("canvas"), x = t.getContext("2d"), im, d;
    t.width = t.height = N; im = x.createImageData(N, N); d = im.data;
    for (var i = 0; i < d.length; i += 4) {
      var g = (Math.random() + Math.random() + Math.random()) / 1.5 - 1;      // -1 .. 1, mostly small
      if (g > 0) { d[i] = 150 + Math.random() * 105; d[i + 1] = 150 + Math.random() * 105; d[i + 2] = 150 + Math.random() * 105; }
      d[i + 3] = Math.abs(g) * (g > 0 ? 50 : 120);
    }
    x.putImageData(im, 0, 0);
    film.style.backgroundImage = "url(" + t.toDataURL() + ")";
    function fit() { film.style.backgroundSize = N / (window.devicePixelRatio || 1) + "px"; }
    fit(); addEventListener("resize", fit);
  })();

  var holder = document.createElement("div"), cv = document.createElement("canvas");
  holder.className = "glass-back"; holder.setAttribute("aria-hidden", "true"); holder.appendChild(cv);
  var gl = cv.getContext("webgl", { alpha: false, antialias: false, depth: false, powerPreference: "low-power" });
  if (!gl) return;
  function shader(kind, src) {
    var s = gl.createShader(kind); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) { console.warn("manual glass:", gl.getShaderInfoLog(s)); return null; }
    return s;
  }
  function program(src) {
    var v = shader(gl.VERTEX_SHADER, VERT), f = shader(gl.FRAGMENT_SHADER, src), q = gl.createProgram();
    if (!v || !f) return null;
    gl.attachShader(q, v); gl.attachShader(q, f); gl.bindAttribLocation(q, 0, "a"); gl.linkProgram(q);
    return gl.getProgramParameter(q, gl.LINK_STATUS) ? q : null;
  }
  var pr = program(FRAG), pb = program(BACK);
  if (!pr || !pb) return;
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  var tex = gl.createTexture(), fb = gl.createFramebuffer();
  gl.bindTexture(gl.TEXTURE_2D, tex);
  [[gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR]]
    .forEach(function (o) { gl.texParameteri(gl.TEXTURE_2D, o[0], o[1]); });
  var bView = gl.getUniformLocation(pb, "view"), bScale = gl.getUniformLocation(pb, "scale"), bWhich = gl.getUniformLocation(pb, "which"), drawn = "";
  function backdrop(vw, vh) {                            // once a size and a choice: scrolling only looks it up
    var key = vw + "x" + vh + chosen();
    if (key === drawn) return;
    drawn = key;
    var fullW = vw + 2 * EDGE, fullH = vh + 2 * EDGE, k = Math.min(1, gl.getParameter(gl.MAX_TEXTURE_SIZE) / Math.max(fullW, fullH));
    var w = Math.floor(fullW * k), h = Math.floor(fullH * k);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
    gl.useProgram(pb); gl.viewport(0, 0, w, h);
    gl.uniform2f(bView, vw, vh); gl.uniform1f(bScale, k); gl.uniform1i(bWhich, chosen());
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }
  function U(n) { return gl.getUniformLocation(pr, n); }
  var uView = U("view"), uCanv = U("canv"), uDpr = U("dpr"), uCount = U("count"), uBox = U("box"), uLook = U("look"), uTint = U("tint");
  var TINT = [[0.026, 0.042, 0.105], [0.090, 0.028, 0.038], [0.045, 0.040, 0.072]];

  document.body.insertBefore(holder, document.body.firstChild);
  document.documentElement.classList.add("glass-on");

  // the panels, a panel's own panes after it: [selector, bevel, darkening, strength]
  var KINDS = [[".section", 46, 0.66, 1.0], [".tabs", 20, 0.55, 0.8], [".foot a.prev", 16, 0.5, 0.8],
               [".toc .part", 22, 0.0, 0.55], [".pipeline .stage:not(.extra)", 18, 0.0, 0.5]];
  var panels = [];
  KINDS.forEach(function (k) {
    Array.prototype.forEach.call(document.querySelectorAll(k[0]), function (el) { panels.push({ el: el, k: k, r: parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0 }); });
  });
  var box = new Float32Array(MAX * 4), look = new Float32Array(MAX * 4), queued = false, dead = false, W = 0, H = 0, D = 0;
  function draw() {
    queued = false;
    if (dead) return;
    var vw = document.documentElement.clientWidth, vh = holder.clientHeight, dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (vw !== W || vh !== H || dpr !== D) {
      W = vw; H = vh; D = dpr;
      cv.width = Math.round(vw * dpr); cv.height = Math.round(vh * dpr);
      cv.style.width = vw + "px"; cv.style.height = vh + "px";
      panels.forEach(function (p) { p.r = parseFloat(getComputedStyle(p.el).borderTopLeftRadius) || 0; });
    }
    var n = 0;
    for (var i = 0; i < panels.length && n < MAX; i++) {
      var p = panels[i], r = p.el.getBoundingClientRect();
      if (r.width < 2 || r.bottom < -60 || r.top > vh + 60) continue;
      box.set([r.left + r.width / 2, r.top + r.height / 2, r.width / 2, r.height / 2], n * 4);
      look.set([p.r, vw < 760 ? p.k[1] * 0.42 : p.k[1], p.k[2], p.k[3]], n * 4);   // a phone's panels: a rim that stays off the text
      n++;
    }
    backdrop(vw, vh);
    gl.useProgram(pr); gl.viewport(0, 0, cv.width, cv.height);
    gl.uniform2f(uView, vw, vh); gl.uniform2f(uCanv, vw, vh); gl.uniform1f(uDpr, dpr);
    gl.uniform3fv(uTint, TINT[chosen()]);
    gl.uniform1i(uCount, n); gl.uniform4fv(uBox, box); gl.uniform4fv(uLook, look);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  function ask() { if (!queued) { queued = true; requestAnimationFrame(draw); } }
  changed = ask;
  addEventListener("scroll", ask, { passive: true });
  addEventListener("resize", ask);
  addEventListener("load", ask);
  if (window.ResizeObserver) new ResizeObserver(ask).observe(document.body);     // pictures and fonts coming in
  cv.addEventListener("webglcontextlost", function () {                          // back to the plain glass
    dead = true; document.documentElement.classList.remove("glass-on"); holder.remove();
  });
  draw();
})();
