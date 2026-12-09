/* Speed Trade Technologies — site interactions.
   The page runs under a CSP without 'unsafe-inline': never write a style attribute
   from here; use classes, CSSOM properties (el.style.x) or custom properties. */
(function () {
  "use strict";

  document.documentElement.classList.remove("no-js");
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var SVGNS = "http://www.w3.org/2000/svg";

  function debounce(fn, ms) {
    var t;
    return function () { clearTimeout(t); t = setTimeout(fn, ms); };
  }
  function fmt(n, dp) {
    return Number(n).toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });
  }
  function fixed(n, dp) { return Number(n).toFixed(dp); }

  /* ---------- Header + mobile navigation ---------- */
  var header = document.getElementById("header");
  function onScroll() { header.classList.toggle("is-scrolled", window.scrollY > 20); }
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  var nav = document.getElementById("nav");
  var toggle = document.getElementById("navToggle");
  function setMenu(open) {
    nav.classList.toggle("is-open", open);
    header.classList.toggle("menu-open", open);
    toggle.setAttribute("aria-expanded", String(open));
    toggle.setAttribute("aria-label", open ? "Close menu" : "Open menu");
  }
  toggle.addEventListener("click", function () { setMenu(toggle.getAttribute("aria-expanded") !== "true"); });
  nav.addEventListener("click", function (e) { if (e.target.closest("a")) setMenu(false); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") setMenu(false); });

  /* ---------- Reveal on scroll ---------- */
  var revealEls = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window && !reduceMotion) {
    var revealIO = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        var el = entry.target;
        var sibs = Array.prototype.filter.call(el.parentElement.children, function (c) {
          return c.classList.contains("reveal");
        });
        el.style.transitionDelay = Math.min(sibs.indexOf(el) * 80, 400) + "ms";
        el.classList.add("is-visible");
        // The stagger delay must not linger on hover transitions afterwards.
        setTimeout(function () { el.style.transitionDelay = ""; }, 1300);
        revealIO.unobserve(el);
      });
    }, { threshold: 0.12, rootMargin: "0px 0px -40px 0px" });
    revealEls.forEach(function (el) { revealIO.observe(el); });
  } else {
    revealEls.forEach(function (el) { el.classList.add("is-visible"); });
  }

  /* ---------- Headline word rotator ---------- */
  var rotator = document.getElementById("rotator");
  if (rotator) {
    var words = rotator.querySelectorAll(".rotator__word");
    var wi = 0;
    // The box animates to the active word's width so the centred line never
    // carries the blank space of the longest word.
    var fit = function () { rotator.style.width = Math.ceil(words[wi].getBoundingClientRect().width) + "px"; };
    var startRotator = function () {
      fit();
      if (reduceMotion || words.length < 2) return;
      setInterval(function () {
        if (document.hidden) return;
        var prev = words[wi];
        wi = (wi + 1) % words.length;
        prev.classList.remove("is-active");
        prev.classList.add("is-leaving");
        words[wi].classList.remove("is-leaving");
        words[wi].classList.add("is-active");
        fit();
        setTimeout(function () { prev.classList.remove("is-leaving"); }, 600);
      }, 2800);
    };
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(startRotator);
    else startRotator();
    window.addEventListener("resize", debounce(fit, 150));
  }

  /* ---------- Hero figure: drifts slower than the page (Kalks-style parallax) ---------- */
  var heroPar = document.getElementById("heroPar");
  if (heroPar && !reduceMotion) {
    var parTick = false;
    var parUpdate = function () {
      parTick = false;
      var y = window.scrollY || window.pageYOffset;
      if (y > window.innerHeight * 1.5) return;
      heroPar.style.transform = "translate3d(0," + Math.min(y * 0.1, 60).toFixed(1) + "px,0)";
    };
    window.addEventListener("scroll", function () { if (!parTick) { parTick = true; requestAnimationFrame(parUpdate); } }, { passive: true });
    parUpdate();
  }

  /* ---------- Hero stage: tilts back, straightens as it scrolls into view ---------- */
  var stage = document.getElementById("heroStage");
  if (stage && !reduceMotion) {
    var tiltQueued = false;
    var tilt = function () {
      tiltQueued = false;
      var top = stage.getBoundingClientRect().top;
      var vh = window.innerHeight;
      var p = Math.min(1, Math.max(0, (vh * 0.9 - top) / (vh * 0.55)));
      stage.style.setProperty("--tilt", (16 * (1 - p)).toFixed(2));
    };
    window.addEventListener("scroll", function () {
      if (!tiltQueued) { tiltQueued = true; requestAnimationFrame(tilt); }
    }, { passive: true });
    window.addEventListener("resize", debounce(tilt, 100));
    tilt();
  }

  /* ---------- SVG candlestick charts ---------- */
  function svgEl(parent, name, attrs) {
    var n = document.createElementNS(SVGNS, name);
    for (var k in attrs) if (Object.prototype.hasOwnProperty.call(attrs, k)) n.setAttribute(k, attrs[k]);
    parent.appendChild(n);
    return n;
  }
  function ema(values, n) {
    var k = 2 / (n + 1), prev = values[0];
    return values.map(function (v, i) { prev = i ? v * k + prev * (1 - k) : v; return prev; });
  }
  function rng(seed) {
    return function () { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; };
  }
  // Illustrative series for mockups (and the fallback when live data is unavailable).
  function fakeBars(n, end, vol, seed, drift) {
    var r = rng(seed), out = [], p = 1000;
    for (var i = 0; i < n; i++) {
      var o = p, c = o + (r() - 0.5 + (drift || 0)) * vol * 2;
      out.push({ o: o, h: Math.max(o, c) + r() * vol * 0.7, l: Math.min(o, c) - r() * vol * 0.7, c: c });
      p = c;
    }
    var shift = end - p;
    return out.map(function (b) { return { o: b.o + shift, h: b.h + shift, l: b.l + shift, c: b.c + shift }; });
  }

  function drawChart(svg, bars, opts) {
    opts = opts || {};
    var W = 600, H = 300, pad = 16;
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    var closes = bars.map(function (b) { return b.c; });
    var lines = opts.ema ? [ema(closes, 9), ema(closes, 21)] : [];
    var lo = Infinity, hi = -Infinity;
    bars.forEach(function (b) { lo = Math.min(lo, b.l); hi = Math.max(hi, b.h); });
    lines.forEach(function (ln) { ln.forEach(function (v) { lo = Math.min(lo, v); hi = Math.max(hi, v); }); });
    if (!(hi > lo)) { hi = lo + 1; }
    var span = hi - lo;
    lo -= span * 0.04; hi += span * 0.04;
    var y = function (v) { return pad + (hi - v) / (hi - lo) * (H - pad * 2); };
    var step = W / bars.length, bw = Math.max(1, step * 0.6);

    if (opts.grid !== false) {
      for (var g = 1; g < 5; g++) svgEl(svg, "line", { x1: 0, x2: W, y1: H * g / 5, y2: H * g / 5, "class": "c-grid", "vector-effect": "non-scaling-stroke" });
    }
    bars.forEach(function (b, i) {
      var x = i * step + step / 2, cls = b.c >= b.o ? "c-up" : "c-dn";
      svgEl(svg, "line", { x1: x, x2: x, y1: y(b.h), y2: y(b.l), "class": "c-wick " + cls, "vector-effect": "non-scaling-stroke" });
      var t = y(Math.max(b.o, b.c)), btm = y(Math.min(b.o, b.c));
      svgEl(svg, "rect", { x: x - bw / 2, y: t, width: bw, height: Math.max(1, btm - t), "class": "c-body " + cls });
    });
    lines.forEach(function (ln, li) {
      var d = ln.map(function (v, i) { return (i ? "L" : "M") + (i * step + step / 2).toFixed(1) + " " + y(v).toFixed(1); }).join("");
      svgEl(svg, "path", { d: d, "class": li ? "c-ema-b" : "c-ema-a", "vector-effect": "non-scaling-stroke" });
    });
    if (opts.lastLine) {
      var ly = y(closes[closes.length - 1]);
      svgEl(svg, "line", { x1: 0, x2: W, y1: ly, y2: ly, "class": "c-last", "vector-effect": "non-scaling-stroke" });
    }
    return { y: y, lo: lo, hi: hi, H: H };
  }

  // Mockup charts in the tabs and the indicator spotlight
  var MOCKS = {
    trade: { n: 56, end: 3604, vol: 4.2, seed: 11, drift: 0.07, ema: true },
    indicator: { n: 64, end: 1.0862, vol: 0.0009, seed: 29, drift: 0.05, ema: true },
    "brand-a": { n: 40, end: 100, vol: 1.1, seed: 5, drift: 0.08, grid: false },
    "brand-b": { n: 40, end: 100, vol: 1.1, seed: 17, drift: 0.06, grid: false },
    "brand-c": { n: 40, end: 100, vol: 1.1, seed: 41, drift: 0.07, grid: false }
  };
  document.querySelectorAll("svg[data-chart]").forEach(function (svg) {
    var m = MOCKS[svg.getAttribute("data-chart")];
    if (m) drawChart(svg, fakeBars(m.n, m.end, m.vol, m.seed, m.drift), { ema: m.ema, grid: m.grid });
  });

  /* ---------- Hero terminal: prices from the platform's own public feed ---------- */
  // Same-origin endpoints (allowed by connect-src 'self'). Anything that fails —
  // offline, file://, API down — leaves the static snapshot in the markup.
  var API = "/api/v1/instruments";
  var CHART_SYM = "XAUUSD", CHART_DP = 2, BARS_SHOWN = 72;
  var chartSvg = document.getElementById("termChart");
  var axis = document.getElementById("termAxis");
  var lastTag = document.getElementById("termLast");
  var badge = document.getElementById("liveBadge");
  var wlRows = Array.prototype.slice.call(document.querySelectorAll("#watchlist .wl__row[data-sym]"));
  var phoneRows = Array.prototype.slice.call(document.querySelectorAll(".q[data-sym]"));
  var posRows = Array.prototype.slice.call(document.querySelectorAll("#positions .pos__row[data-sym]"));
  var tickRows = Array.prototype.slice.call(document.querySelectorAll(".tk[data-sym]"));
  var ticker = document.getElementById("ticker");
  var tickerState = document.getElementById("tickerState");
  var MARGIN_USED = 1085.42;
  var quotes = {};
  var bars = null;

  wlRows.forEach(function (r) { if (r.getAttribute("data-sym") === CHART_SYM) r.classList.add("is-active"); });

  function renderHeroChart() {
    if (!chartSvg || !bars) return;
    var s = drawChart(chartSvg, bars, { ema: true, lastLine: true });
    while (axis.firstChild) axis.removeChild(axis.firstChild);
    for (var i = 1; i < 5; i++) {
      var span = document.createElement("span");
      var v = s.hi - (s.hi - s.lo) * i / 5;
      span.textContent = fixed(v, CHART_DP);
      span.style.top = (i * 20) + "%";
      axis.appendChild(span);
    }
    var last = bars[bars.length - 1].c;
    lastTag.style.top = (s.y(last) / s.H * 100) + "%";
    lastTag.querySelector("span").textContent = fixed(last, CHART_DP);
  }

  // Static fallback chart, ending at the snapshot price in the markup
  var tSellEl = document.getElementById("tSell");
  var snapshot = (tSellEl && parseFloat(tSellEl.textContent)) || 3605.47;
  bars = fakeBars(BARS_SHOWN, snapshot, 4.5, 7, 0.03);
  renderHeroChart();

  function setText(el, txt) { if (el && el.textContent !== txt) el.textContent = txt; }

  function setBadge(state) {
    if (badge) {
      badge.setAttribute("data-state", state);
      badge.querySelector("em").textContent = state === "live" ? "Live prices" : state === "closed" ? "Markets closed" : "Prices";
    }
    if (ticker) {
      ticker.classList.toggle("is-live", state === "live");
      ticker.classList.toggle("is-closed", state === "closed");
      setText(tickerState, state === "live" ? "Streaming" : state === "closed" ? "Markets closed" : "Speed Trade feed");
    }
  }

  function sparkPath(seed, up) {
    var r = rng(seed), p = 10, pts = [];
    for (var i = 0; i <= 20; i++) { p += (r() - (up ? 0.38 : 0.62)) * 3; pts.push(p); }
    var lo = Math.min.apply(null, pts), hi = Math.max.apply(null, pts);
    return pts.map(function (v, i) {
      return (i ? "L" : "M") + (i * 3) + " " + (2 + (hi - v) / ((hi - lo) || 1) * 16).toFixed(1);
    }).join("");
  }
  phoneRows.forEach(function (row, i) {
    var up = i % 3 !== 1;
    row.classList.toggle("is-down", !up);
    row.querySelector(".q__spark path").setAttribute("d", sparkPath(i * 13 + 3, up));
  });

  function applyQuotes(list) {
    var anyLive = false;
    list.forEach(function (q) {
      var prev = quotes[q.symbol];
      var bid = Number(q.bid), ask = Number(q.ask);
      quotes[q.symbol] = { bid: bid, ask: ask, stale: !!q.stale, dir: prev ? (bid > prev.bid ? 1 : bid < prev.bid ? -1 : 0) : 0 };
    });

    wlRows.forEach(function (row) {
      var q = quotes[row.getAttribute("data-sym")];
      if (!q) return;
      var dp = +row.getAttribute("data-dp");
      setText(row.querySelector(".wl__bid"), fixed(q.bid, dp));
      setText(row.querySelector(".wl__ask"), fixed(q.ask, dp));
      row.classList.toggle("is-stale", q.stale);
      if (q.dir) {
        row.classList.toggle("is-up", q.dir > 0);
        row.classList.toggle("is-dn", q.dir < 0);
        row.classList.add("flash");
        setTimeout(function () { row.classList.remove("flash"); }, 450);
      }
      if (!q.stale) anyLive = true;
    });

    phoneRows.concat(tickRows).forEach(function (row) {
      var q = quotes[row.getAttribute("data-sym")];
      if (!q) return;
      setText(row.querySelector(".q__px, .tk__px"), fixed(q.bid, +row.getAttribute("data-dp")));
      if (q.dir) { row.classList.toggle("is-up", q.dir > 0); row.classList.toggle("is-dn", q.dir < 0); }
    });
    updateMarkets();

    var cq = quotes[CHART_SYM];
    if (cq) {
      setText(document.getElementById("tSell"), fixed(cq.bid, CHART_DP));
      setText(document.getElementById("tBuy"), fixed(cq.ask, CHART_DP));
      if (bars && bars.length) {
        var b = bars[bars.length - 1];
        b.c = cq.bid; b.h = Math.max(b.h, cq.bid); b.l = Math.min(b.l, cq.bid);
        renderHeroChart();
      }
    }

    // Illustrative positions, opened relative to the first live price seen
    var equity = 25000;
    posRows.forEach(function (row) {
      var q = quotes[row.getAttribute("data-sym")];
      var dp = +row.getAttribute("data-dp");
      if (!q) return;
      if (!row.hasAttribute("data-open")) {
        row.setAttribute("data-open", (q.bid * (1 + parseFloat(row.getAttribute("data-offset")))).toFixed(dp));
        setText(row.querySelector(".pos__open"), row.getAttribute("data-open"));
      }
      var open = parseFloat(row.getAttribute("data-open"));
      var buy = row.getAttribute("data-side") === "buy";
      var px = buy ? q.bid : q.ask;
      var pl = (buy ? px - open : open - px) * parseFloat(row.getAttribute("data-size")) * parseFloat(row.getAttribute("data-vol"));
      equity += pl;
      setText(row.querySelector(".pos__px"), fixed(px, dp));
      var plEl = row.querySelector(".pos__pl");
      setText(plEl, (pl >= 0 ? "+" : "-") + fmt(Math.abs(pl), 2));
      plEl.classList.toggle("up", pl >= 0);
      plEl.classList.toggle("dn", pl < 0);
    });
    setText(document.getElementById("tEquity"), fmt(equity, 2));
    var pl = equity - 25000;
    setText(document.getElementById("mEquity"), fmt(equity, 2));
    setText(document.getElementById("mFree"), fmt(equity - MARGIN_USED, 2));
    var mPL = document.getElementById("mPL");
    if (mPL) {
      setText(mPL, (pl >= 0 ? "+" : "-") + fmt(Math.abs(pl), 2));
      mPL.classList.toggle("up", pl >= 0);
      mPL.classList.toggle("dn", pl < 0);
    }
    setBadge(anyLive ? "live" : "closed");
  }

  /* ---------- Markets board: every configured instrument, quoted live ---------- */
  var mktRowsEl = document.getElementById("mktRows");
  var mktTabs = Array.prototype.slice.call(document.querySelectorAll("#mktTabs [data-seg]"));
  var mktSeg = "all";
  var mktRows = [];

  function applyFilter() {
    var rows = mktRowsEl ? mktRowsEl.children : [];
    for (var i = 0; i < rows.length; i++) {
      rows[i].hidden = mktSeg !== "all" && rows[i].getAttribute("data-seg") !== mktSeg;
    }
  }
  mktTabs.forEach(function (btn) {
    btn.addEventListener("click", function () {
      mktSeg = btn.getAttribute("data-seg");
      mktTabs.forEach(function (b) { b.setAttribute("aria-pressed", String(b === btn)); });
      applyFilter();
    });
  });

  function cell(cls, text) {
    var s = document.createElement("span");
    s.className = cls;
    if (text) s.textContent = text;
    return s;
  }

  function buildMarkets(list) {
    if (!mktRowsEl || !list.length) return;
    var counts = { all: list.length };
    while (mktRowsEl.firstChild) mktRowsEl.removeChild(mktRowsEl.firstChild);
    mktRows = list.map(function (ins) {
      counts[ins.segment] = (counts[ins.segment] || 0) + 1;
      var row = document.createElement("div");
      row.className = "mrow";
      row.setAttribute("data-seg", ins.segment);
      var sym = cell("mrow__sym");
      var b = document.createElement("b"); b.textContent = ins.symbol;
      var sm = document.createElement("small"); sm.textContent = ins.display_name || "";
      sym.appendChild(b); sym.appendChild(sm);
      var st = cell("mrow__st");
      var tag = document.createElement("i"); tag.className = "last"; tag.textContent = "—";
      st.appendChild(tag);
      row.appendChild(sym);
      row.appendChild(cell("mrow__bid", "—"));
      row.appendChild(cell("mrow__ask", "—"));
      row.appendChild(cell("mrow__spr", "—"));
      row.appendChild(st);
      mktRowsEl.appendChild(row);
      return { el: row, sym: ins.symbol, dp: ins.digits || 2, pip: parseFloat(ins.pip_size) || 0 };
    });
    mktTabs.forEach(function (btn) {
      var em = btn.querySelector("em");
      setText(em, String(counts[btn.getAttribute("data-seg")] || 0));
    });
    applyFilter();
    updateMarkets();
  }

  function updateMarkets() {
    if (!mktRows.length) return;
    var live = 0;
    mktRows.forEach(function (r) {
      var q = quotes[r.sym];
      if (!q) return;
      setText(r.el.children[1], fixed(q.bid, r.dp));
      setText(r.el.children[2], fixed(q.ask, r.dp));
      setText(r.el.children[3], r.pip ? ((q.ask - q.bid) / r.pip).toFixed(1) : "—");
      var tag = r.el.children[4].firstChild;
      tag.className = q.stale ? "last" : "live";
      setText(tag, q.stale ? "Last price" : "Live");
      if (q.dir) { r.el.classList.toggle("is-up", q.dir > 0); r.el.classList.toggle("is-dn", q.dir < 0); }
      if (!q.stale) live++;
    });
    if (live) {
      setText(document.getElementById("mktLive"), String(live));
      setText(document.getElementById("mktLiveLabel"), "instruments streaming on the feed right now");
    }
  }

  function loadInstruments() {
    if (!mktRowsEl) return Promise.resolve();
    return fetch(API, { credentials: "omit" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (list) {
        if (Array.isArray(list)) buildMarkets(list.filter(function (i) { return i.is_active !== false; }));
      })
      .catch(function () { /* keep the snapshot rows */ });
  }

  function loadBars() {
    if (!chartSvg) return Promise.resolve();
    var to = Math.floor(Date.now() / 1000);
    return fetch(API + "/" + CHART_SYM + "/bars?resolution=60&live=1&to=" + to, { credentials: "omit" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        var list = (d && d.bars) || [];
        if (list.length < 30) return;
        bars = list.slice(-BARS_SHOWN).map(function (b) { return { o: +b.open, h: +b.high, l: +b.low, c: +b.close }; });
        renderHeroChart();
      })
      .catch(function () { /* keep the illustrative chart */ });
  }

  var pollTimer = null, failures = 0, started = false;
  function poll() {
    fetch(API + "/prices/all", { cache: "no-store", credentials: "omit" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (list) { failures = 0; if (Array.isArray(list)) applyQuotes(list); })
      .catch(function () { if (++failures >= 3) stopPolling(); });
  }
  function startPolling() {
    if (pollTimer || failures >= 3) return;
    if (!started) { started = true; Promise.all([loadBars(), loadInstruments()]).then(poll); }
    else poll();
    pollTimer = setInterval(function () { if (!document.hidden) poll(); }, reduceMotion ? 10000 : 2000);
  }
  function stopPolling() { clearInterval(pollTimer); pollTimer = null; }

  // Poll only while at least one live region (hero, ticker, phone, markets) is on screen.
  var liveEls = Array.prototype.slice.call(document.querySelectorAll("[data-live]"));
  if (liveEls.length && window.fetch && location.protocol.indexOf("http") === 0) {
    if ("IntersectionObserver" in window) {
      var onScreen = [];
      var liveIO = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) {
          var i = onScreen.indexOf(e.target);
          if (e.isIntersecting && i < 0) onScreen.push(e.target);
          if (!e.isIntersecting && i >= 0) onScreen.splice(i, 1);
        });
        if (onScreen.length) startPolling(); else stopPolling();
      }, { rootMargin: "150px 0px" });
      liveEls.forEach(function (el) { liveIO.observe(el); });
    } else {
      startPolling();
    }
  }

  /* ---------- Tabs (WAI-ARIA tabs pattern) ---------- */
  var tabBtns = Array.prototype.slice.call(document.querySelectorAll('#tabs [role="tab"]'));
  function selectTab(tab, focus) {
    tabBtns.forEach(function (t) {
      var on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
    });
    if (focus) tab.focus();
  }
  tabBtns.forEach(function (t, i) {
    t.addEventListener("click", function () { selectTab(t); });
    t.addEventListener("keydown", function (e) {
      var n = tabBtns.length, j = null;
      if (e.key === "ArrowRight") j = (i + 1) % n;
      else if (e.key === "ArrowLeft") j = (i - 1 + n) % n;
      else if (e.key === "Home") j = 0;
      else if (e.key === "End") j = n - 1;
      if (j !== null) { e.preventDefault(); selectTab(tabBtns[j], true); }
    });
  });

  /* ---------- Terminal hotspots <-> part cards ---------- */
  var hots = Array.prototype.slice.call(document.querySelectorAll(".hot[data-part]"));
  var partCards = Array.prototype.slice.call(document.querySelectorAll(".part[data-part]"));
  function setPart(n) {
    hots.concat(partCards).forEach(function (el) { el.classList.toggle("is-on", el.getAttribute("data-part") === n); });
  }
  hots.forEach(function (h) {
    var n = h.getAttribute("data-part");
    h.addEventListener("mouseenter", function () { setPart(n); });
    h.addEventListener("focus", function () { setPart(n); });
    // Highlight in place instead of jumping away from the screenshot.
    h.addEventListener("click", function (e) { e.preventDefault(); setPart(n); });
  });
  partCards.forEach(function (c) {
    c.addEventListener("mouseenter", function () { setPart(c.getAttribute("data-part")); });
  });
  var partsScreen = document.getElementById("partsScreen");
  if (partsScreen) partsScreen.addEventListener("mouseleave", function () { setPart(null); });

  /* ---------- Pointer glow on audience cards ---------- */
  if (window.matchMedia("(hover: hover)").matches) {
    document.querySelectorAll(".aud__card").forEach(function (card) {
      card.addEventListener("pointermove", function (e) {
        var r = card.getBoundingClientRect();
        card.style.setProperty("--mx", ((e.clientX - r.left) / r.width * 100).toFixed(1) + "%");
        card.style.setProperty("--my", ((e.clientY - r.top) / r.height * 100).toFixed(1) + "%");
      });
    });
  }

  /* ---------- Active nav link ---------- */
  var navLinks = nav.querySelectorAll('a[href^="#"]:not(.btn)');
  if ("IntersectionObserver" in window) {
    var sectionIO = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        navLinks.forEach(function (link) {
          link.classList.toggle("is-active", link.getAttribute("href") === "#" + entry.target.id);
        });
      });
    }, { rootMargin: "-45% 0px -50% 0px" });
    document.querySelectorAll("main section[id]").forEach(function (s) { sectionIO.observe(s); });
  }

  /* ---------- Footer year ---------- */
  document.getElementById("year").textContent = new Date().getFullYear();

  /* ---------- Contact form ---------- */
  // No server backend: validates, then opens the visitor's email app with the message pre-filled.
  var form = document.getElementById("contactForm");
  var note = document.getElementById("formNote");
  var CONTACT_EMAIL = "info@speedtrade.com.my";

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var invalid = [];
    form.querySelectorAll("[required]").forEach(function (field) {
      var ok = field.value.trim() !== "" && (field.type !== "email" || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(field.value));
      field.classList.toggle("is-invalid", !ok);
      if (!ok) invalid.push(field);
    });
    if (invalid.length) {
      note.className = "form-note is-error";
      note.textContent = "Please fill in your name, a valid email and a message.";
      invalid[0].focus();
      return;
    }
    var data = new FormData(form);
    var subject = "Website enquiry: " + data.get("service");
    var body = [
      "Name: " + data.get("name"),
      "Company: " + (data.get("company") || "-"),
      "Email: " + data.get("email"),
      "Phone: " + (data.get("phone") || "-"),
      "I am a: " + data.get("role"),
      "Interested in: " + data.get("service"),
      "",
      data.get("message")
    ].join("\n");
    window.location.href = "mailto:" + CONTACT_EMAIL + "?subject=" + encodeURIComponent(subject) + "&body=" + encodeURIComponent(body);
    note.className = "form-note is-success";
    note.textContent = "Your email app should open with your message ready to send.";
  });
  form.addEventListener("input", function (e) { e.target.classList.remove("is-invalid"); });
})();
