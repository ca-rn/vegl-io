/* Vegl-IO — mappa a tasselli (OpenStreetMap o un altro servizio scelto nelle impostazioni), senza librerie esterne.
   Proiezione di Mercatore come tutte le mappe web. Trascina per spostare; rotella, pizzico, doppio clic
   o i pulsanti + e − per lo zoom; frecce e + − da tastiera quando la mappa è selezionata.
   Le posizioni si scrivono con le proprietà di stile (mai attributi «style»: la pagina li vieta). */
"use strict";

const TILE = 256;
const SVG_NS = "http://www.w3.org/2000/svg";
const MAX_LAT = 85.05112878;

function mapProject(lat, lon, z) {
  const s = TILE * 2 ** z;
  const sin = Math.sin(Math.max(-MAX_LAT, Math.min(MAX_LAT, lat)) * Math.PI / 180);
  return { x: (lon + 180) / 360 * s, y: (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * s };
}
function mapUnproject(x, y, z) {
  const s = TILE * 2 ** z;
  const n = Math.PI - 2 * Math.PI * y / s;
  return { lat: 180 / Math.PI * Math.atan(Math.sinh(n)), lon: x / s * 360 - 180 };
}
// metri rappresentati da un pixel alla latitudine data (per il cerchio di precisione)
const mapMetersPerPixel = (lat, z) => 40075016.686 * Math.cos(lat * Math.PI / 180) / (TILE * 2 ** z);

class TileMap {
  constructor(el, opts) {
    this.el = el;
    this.opts = { minZoom: 3, maxZoom: 19, ...opts };
    this.lat = 42.5; this.lon = 12.5; this.z = 6;            // Italia, finché non ci sono punti
    this.tiles = new Map();
    this.marks = new Map();
    this.layers = { circles: [], lines: [], markers: [] };
    this.loaded = 0; this.failed = 0;
    el.classList.add("tmap");
    this.tileEl = this.add("div", "tmap-tiles");
    this.svg = document.createElementNS(SVG_NS, "svg");
    this.svg.setAttribute("class", "tmap-svg");
    el.appendChild(this.svg);
    this.markEl = this.add("div", "tmap-marks");
    this.msg = this.add("div", "tmap-msg hidden");
    const ctl = this.add("div", "tmap-ctl");
    for (const [dz, label, txt] of [[1, "Avvicina", "+"], [-1, "Allontana", "−"]]) {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = txt; b.setAttribute("aria-label", label); b.title = label;
      b.addEventListener("click", () => this.zoomAt(dz, el.clientWidth / 2, el.clientHeight / 2));
      ctl.appendChild(b);
    }
    if (this.opts.onFit) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "wide"; b.textContent = "Tutti"; b.title = "Mostra tutte le guardie e gli impianti";
      b.addEventListener("click", () => this.opts.onFit());
      ctl.appendChild(b);
    }
    this.pick = document.createElement("select");
    this.pick.className = "tmap-pick hidden";
    this.pick.setAttribute("aria-label", "Tipo di mappa");
    this.pick.addEventListener("change", () => {
      localStorage.setItem("mapStyle", this.pick.value);           // la scelta resta su questo dispositivo
      this.setStyle(this.styles.find((s) => s.id === this.pick.value));
    });
    el.appendChild(this.pick);
    this.attr = this.add("div", "tmap-attr");
    // la pagina può caricare immagini solo dal servizio scelto quando è stata aperta
    document.addEventListener("securitypolicyviolation", (e) => {
      if (e.effectiveDirective === "img-src" && !this.loaded) {
        this.blocked = true;
        this.showMsg("Il servizio di mappe è cambiato: ricarica la pagina per vedere la mappa nuova.");
      }
    });
    this.setConfig(this.opts.map || {});
    this.bind();
    new ResizeObserver(() => this.redraw()).observe(el);
  }

  add(tag, cls) {
    const n = document.createElement(tag);
    n.className = cls;
    this.el.appendChild(n);
    return n;
  }

  // ------------------------------------------------------------------ servizio e tipo di mappa
  setConfig(cfg) {
    const key = JSON.stringify(cfg);
    if (key === this.cfgKey) return;
    this.cfgKey = key;
    this.styles = cfg.styles || [];
    this.pick.replaceChildren(...this.styles.map((s) => new Option(s.name, s.id)));
    this.pick.classList.toggle("hidden", this.styles.length < 2);
    const want = (id) => this.styles.find((s) => s.id === id);
    const st = want(localStorage.getItem("mapStyle")) || want(cfg.provider) || this.styles[0];
    if (st) { this.pick.value = st.id; this.setStyle(st); }
  }

  setStyle(st) {
    if (!st) return;
    this.opts.tiles = st.tiles; this.opts.maxZoom = st.max_zoom || 19;
    this.z = Math.min(this.z, this.opts.maxZoom);
    this.el.classList.toggle("no-invert", !st.invert);             // satellite e mappe già scure restano come sono
    for (const img of this.tiles.values()) { img.onload = img.onerror = null; img.remove(); }
    this.tiles.clear();
    this.loaded = this.failed = 0; this.blocked = false;
    this.msg.classList.add("hidden");
    this.attr.replaceChildren();
    (st.credits || []).forEach((c, i) => {
      if (i) this.attr.append(" · ");
      if (!/^https:\/\//.test(c.url || "")) { this.attr.append(c.text); return; }
      const a = document.createElement("a");
      a.href = c.url; a.target = "_blank"; a.rel = "noopener noreferrer"; a.textContent = c.text;
      this.attr.append(a);
    });
    this.redraw();
  }

  // ------------------------------------------------------------------ vista
  setView(lat, lon, z = this.z) {
    this.lat = lat; this.lon = lon;
    this.z = Math.max(this.opts.minZoom, Math.min(this.opts.maxZoom, Math.round(z)));
    this.redraw();
  }

  fit(points, maxZoom = 17) {
    const pts = points.filter((p) => Number.isFinite(p.lat) && Number.isFinite(p.lon));
    if (!pts.length) return false;
    const w = Math.max(100, this.el.clientWidth - 90), h = Math.max(100, this.el.clientHeight - 90);
    let z = maxZoom;
    for (; z > this.opts.minZoom; z--) {
      const ps = pts.map((p) => mapProject(p.lat, p.lon, z));
      const xs = ps.map((p) => p.x), ys = ps.map((p) => p.y);
      if (Math.max(...xs) - Math.min(...xs) <= w && Math.max(...ys) - Math.min(...ys) <= h) break;
    }
    const ps = pts.map((p) => mapProject(p.lat, p.lon, z));
    const xs = ps.map((p) => p.x), ys = ps.map((p) => p.y);
    const c = mapUnproject((Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2, z);
    this.setView(c.lat, c.lon, z);
    return true;
  }

  panBy(dx, dy) {
    const c = mapProject(this.lat, this.lon, this.z);
    const s = TILE * 2 ** this.z;
    const ll = mapUnproject(c.x - dx, Math.max(0, Math.min(s, c.y - dy)), this.z);
    this.lat = ll.lat;
    this.lon = ((ll.lon + 540) % 360) - 180;
    this.schedule();
  }

  zoomAt(dz, px, py) {
    const nz = Math.max(this.opts.minZoom, Math.min(this.opts.maxZoom, this.z + dz));
    if (nz === this.z) return;
    const w = this.el.clientWidth, h = this.el.clientHeight;
    const c = mapProject(this.lat, this.lon, this.z);
    const under = mapUnproject(c.x - w / 2 + px, c.y - h / 2 + py, this.z);        // il punto sotto il dito resta lì
    const p = mapProject(under.lat, under.lon, nz);
    const ll = mapUnproject(p.x - px + w / 2, p.y - py + h / 2, nz);
    this.lat = ll.lat; this.lon = ll.lon; this.z = nz;
    this.redraw();
  }

  schedule() {
    if (this.raf) return;
    this.raf = requestAnimationFrame(() => { this.raf = 0; this.redraw(); });
  }

  // ------------------------------------------------------------------ disegno
  redraw() {
    const w = this.el.clientWidth, h = this.el.clientHeight;
    if (!w || !h || !this.opts.tiles) return;
    const c = mapProject(this.lat, this.lon, this.z);
    this.ox = c.x - w / 2; this.oy = c.y - h / 2;
    const n = 2 ** this.z;
    const keep = new Set();
    const y0 = Math.max(0, Math.floor(this.oy / TILE)), y1 = Math.min(n - 1, Math.floor((this.oy + h) / TILE));
    for (let ty = y0; ty <= y1; ty++) {
      for (let tx = Math.floor(this.ox / TILE); tx <= Math.floor((this.ox + w) / TILE); tx++) {
        const key = `${this.z}/${tx}/${ty}`;
        keep.add(key);
        let img = this.tiles.get(key);
        if (!img) {
          img = new Image(TILE, TILE);
          img.alt = ""; img.draggable = false; img.decoding = "async"; img.className = "tmap-tile";
          img.referrerPolicy = "strict-origin-when-cross-origin";       // i servizi di mappe chiedono da quale sito
          img.onload = () => { img.classList.add("in"); this.loaded++; this.msg.classList.add("hidden"); };
          img.onerror = () => { this.failed++; if (!this.loaded && this.failed > 3) this.showMsg(); };
          img.src = this.opts.tiles.replace("{z}", this.z).replace("{x}", ((tx % n) + n) % n).replace("{y}", ty);
          this.tiles.set(key, img);
          this.tileEl.appendChild(img);
        }
        img.style.transform = `translate(${Math.round(tx * TILE - this.ox)}px, ${Math.round(ty * TILE - this.oy)}px)`;
      }
    }
    for (const [k, img] of this.tiles) if (!keep.has(k)) { img.remove(); this.tiles.delete(k); }
    this.drawLayers(w, h);
  }

  showMsg(text) {
    if (this.blocked && !text) return;
    this.msg.textContent = text || "La mappa non si carica: controlla la connessione a Internet o il servizio di mappe "
      + "in Gestione › Mappe. Guardie e impianti restano nell'elenco a lato.";
    this.msg.classList.remove("hidden");
  }

  px(lat, lon) {
    const p = mapProject(lat, lon, this.z);
    return { x: p.x - this.ox, y: p.y - this.oy };
  }

  setLayers(layers) {
    this.layers = { circles: [], lines: [], markers: [], ...layers };
    if (this.ox !== undefined) this.drawLayers(this.el.clientWidth, this.el.clientHeight); else this.redraw();
  }

  drawLayers(w, h) {
    this.svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    this.svg.setAttribute("width", w); this.svg.setAttribute("height", h);
    const nodes = [];
    for (const l of this.layers.lines) {
      const pl = document.createElementNS(SVG_NS, "polyline");
      pl.setAttribute("points", l.pts.map(([a, b]) => { const p = this.px(a, b); return `${p.x.toFixed(1)},${p.y.toFixed(1)}`; }).join(" "));
      pl.setAttribute("class", `tl ${l.cls || ""}`);
      nodes.push(pl);
    }
    for (const c of this.layers.circles) {
      const p = this.px(c.lat, c.lon), r = c.m / mapMetersPerPixel(c.lat, this.z);
      if (r < 5 || r > 4000) continue;                   // più piccolo del segnaposto o più grande dello schermo
      const ci = document.createElementNS(SVG_NS, "circle");
      ci.setAttribute("cx", p.x.toFixed(1)); ci.setAttribute("cy", p.y.toFixed(1)); ci.setAttribute("r", r.toFixed(1));
      ci.setAttribute("class", `tc ${c.cls || ""}`);
      nodes.push(ci);
    }
    this.svg.replaceChildren(...nodes);
    const seen = new Set();
    for (const m of this.layers.markers) {
      seen.add(m.id);
      let el = this.marks.get(m.id);
      if (!el) {
        el = document.createElement("button");
        el.type = "button";
        el.dataset.id = m.id;
        el.append(document.createElement("i"), document.createElement("span"));
        this.markEl.appendChild(el);
        this.marks.set(m.id, el);
      }
      el.className = `tmap-mark ${m.cls || ""}`;
      el.title = m.title || "";
      el.setAttribute("aria-label", m.title || m.label || "");
      el.lastChild.textContent = m.label || "";
      const p = this.px(m.lat, m.lon);
      el.hidden = p.x < -60 || p.y < -60 || p.x > w + 60 || p.y > h + 60;
      el.style.transform = `translate(${Math.round(p.x)}px, ${Math.round(p.y)}px)`;
    }
    for (const [id, el] of this.marks) if (!seen.has(id)) { el.remove(); this.marks.delete(id); }
  }

  // ------------------------------------------------------------------ mouse, dita e tastiera
  bind() {
    const el = this.el, pts = new Map();
    let pinch = 0, moved = 0;
    const dist = () => { const [a, b] = [...pts.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
    const local = (x, y) => { const r = el.getBoundingClientRect(); return [x - r.left, y - r.top]; };
    el.addEventListener("pointerdown", (e) => {
      if (e.button > 0 || e.target.closest(".tmap-ctl, .tmap-attr, .tmap-pick")) return;
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      moved = 0;
      if (pts.size === 2) pinch = dist();
    });
    el.addEventListener("pointermove", (e) => {
      const prev = pts.get(e.pointerId);
      if (!prev) return;
      const dx = e.clientX - prev.x, dy = e.clientY - prev.y;
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pts.size === 1) {
        moved += Math.abs(dx) + Math.abs(dy);
        if (moved > 4) {
          // la cattura parte solo quando si trascina: un tocco su un segnaposto resta un clic sul segnaposto
          if (!el.hasPointerCapture(e.pointerId)) el.setPointerCapture(e.pointerId);
          el.classList.add("dragging");
          this.panBy(dx, dy);
        }
      } else if (pts.size === 2 && pinch) {
        moved = 99;
        const d = dist(), [a, b] = [...pts.values()];
        const [mx, my] = local((a.x + b.x) / 2, (a.y + b.y) / 2);
        if (d / pinch > 1.4) { this.zoomAt(1, mx, my); pinch = d; } else if (d / pinch < 0.7) { this.zoomAt(-1, mx, my); pinch = d; }
      }
    });
    const up = (e) => {
      pts.delete(e.pointerId);
      if (pts.size < 2) pinch = 0;
      if (!pts.size) el.classList.remove("dragging");
    };
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
    el.addEventListener("click", (e) => {
      if (moved > 4) { e.stopPropagation(); e.preventDefault(); return; }
      const m = e.target.closest(".tmap-mark");
      if (m && this.opts.onSelect) this.opts.onSelect(m.dataset.id);
      else if (!e.target.closest(".tmap-ctl, .tmap-attr, .tmap-pick") && this.opts.onSelect) this.opts.onSelect(null);
    }, true);
    el.addEventListener("dblclick", (e) => {
      if (e.target.closest(".tmap-mark, .tmap-ctl, .tmap-attr, .tmap-pick")) return;
      e.preventDefault();
      this.zoomAt(1, ...local(e.clientX, e.clientY));
    });
    let last = 0;
    el.addEventListener("wheel", (e) => {
      e.preventDefault();
      if (Date.now() - last < 220 || !e.deltaY) return;
      last = Date.now();
      this.zoomAt(e.deltaY < 0 ? 1 : -1, ...local(e.clientX, e.clientY));
    }, { passive: false });
    el.addEventListener("keydown", (e) => {
      if (e.target !== el) return;
      const k = { ArrowLeft: [100, 0], ArrowRight: [-100, 0], ArrowUp: [0, 100], ArrowDown: [0, -100] }[e.key];
      if (k) { e.preventDefault(); this.panBy(...k); }
      else if (e.key === "+" || e.key === "=") this.zoomAt(1, el.clientWidth / 2, el.clientHeight / 2);
      else if (e.key === "-") this.zoomAt(-1, el.clientWidth / 2, el.clientHeight / 2);
    });
  }
}
