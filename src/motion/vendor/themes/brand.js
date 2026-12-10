// THEME brand: the user's own brand as the look. A motion plan -- the brand (name, colours, font,
// logo) and a list of scenes (a hook, a product, a list, a number, an offer, a quote, a before and
// after, a call to action) -- is drawn in 2D with the brand's colours, fitted to any shape, and
// moved scene by scene. Everything is a function of the second asked for.

const FAMILIES = {
  sans: '"Liberation Sans", "DejaVu Sans", Arial, sans-serif',
  serif: '"Bitstream Charter", "Liberation Serif", "DejaVu Serif", Georgia, serif',
  mono: '"Liberation Mono", "DejaVu Sans Mono", monospace',
};
const LOOKS = {
  bold: { weight: 800, radius: 1.2, deco: 'bars' },
  soft: { weight: 700, radius: 4, deco: 'blobs' },
  clean: { weight: 600, radius: 2, deco: 'dots' },
};
const DEFAULT_TONE = { hook: 'accent', product: 'dark', list: 'dark', stat: 'accent', offer: 'accent', quote: 'light', compare: 'dark', cta: 'dark' };
export const KINDS = Object.keys(DEFAULT_TONE);

const clamp01 = (x) => Math.min(1, Math.max(0, x));
const lerp = (a, b, k) => a + (b - a) * k;
const prog = (t, start, duration) => clamp01((t - start) / duration);
const E = {
  out: (x) => 1 - Math.pow(1 - clamp01(x), 3),
  in: (x) => Math.pow(clamp01(x), 3),
  inOut: (x) => { x = clamp01(x); return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; },
  back: (x) => { x = clamp01(x); return 1 + 2.70158 * Math.pow(x - 1, 3) + 1.70158 * Math.pow(x - 1, 2); },
  bounce: (x) => {
    x = clamp01(x);
    const n = 7.5625, d = 2.75;
    if (x < 1 / d) return n * x * x;
    if (x < 2 / d) return n * (x -= 1.5 / d) * x + 0.75;
    if (x < 2.5 / d) return n * (x -= 2.25 / d) * x + 0.9375;
    return n * (x -= 2.625 / d) * x + 0.984375;
  },
};
function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const parse = (hex) => {
  let h = String(hex).replace('#', '');
  if (h.length === 3) h = h.split('').map((c) => c + c).join('');
  const n = parseInt(h, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
};
const toHex = (rgb) => '#' + rgb.map((v) => Math.round(v).toString(16).padStart(2, '0')).join('');
const mix = (a, b, k) => { const pb = parse(b); return toHex(parse(a).map((v, i) => v + (pb[i] - v) * k)); };
const lum = (hex) => {
  const [r, g, b] = parse(hex).map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
const alpha = (hex, a) => { const [r, g, b] = parse(hex); return `rgba(${r},${g},${b},${a})`; };

export const play = (plan) => {
  const seconds = Number(plan.seconds);
  const brand = plan.brand ?? {};
  const C = brand.colors ?? {};
  const family = FAMILIES[brand.font] ?? FAMILIES.sans;
  const look = LOOKS[plan.look] ?? LOOKS.bold;
  const scenes = (plan.scenes ?? []).map((s, i) => ({ ...s, from: Number(s.from), to: Number(s.to), i }));

  const W = innerWidth;
  const H = innerHeight;
  const portrait = H > W * 1.05;
  const u = Math.min(W / 100, H / 56);
  const safe = portrait
    ? { x: W * 0.07, y: H * 0.11, w: W * 0.86, h: H * 0.67 }
    : { x: W * 0.06, y: H * 0.1, w: W * 0.88, h: H * 0.8 };

  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  Object.assign(document.body.style, { margin: '0', overflow: 'hidden', background: '#000' });
  canvas.style.display = 'block';
  document.body.appendChild(canvas);
  const ctx = canvas.getContext('2d');

  const images = {};
  const wanted = [...new Set([brand.logo, ...scenes.map((s) => s.image)].filter(Boolean))];
  window.sceneReady = Promise.all(wanted.map(async (src) => {
    const img = new Image();
    img.src = src;
    try { await img.decode(); images[src] = img; } catch { /* a picture that cannot load is left out */ }
  }));
  const sizeOf = (img) => ({ w: img.naturalWidth || 300, h: img.naturalHeight || 150 });

  // how light the logo is, so it can be kept readable on whatever it is drawn on
  const logoLight = new Map();
  const lightOf = (img) => {
    if (logoLight.has(img)) return logoLight.get(img);
    let found = null;
    try {
      const side = 48;
      const probe = document.createElement('canvas');
      probe.width = side; probe.height = side;
      const c = probe.getContext('2d', { willReadFrequently: true });
      c.drawImage(img, 0, 0, side, side);
      const px = c.getImageData(0, 0, side, side).data;
      let sum = 0, count = 0;
      for (let i = 0; i < px.length; i += 4) {
        if (px[i + 3] < 60) continue;
        sum += lum(toHex([px[i], px[i + 1], px[i + 2]]));
        count++;
      }
      if (count > 20) found = sum / count;
    } catch { /* an image the page may not read is drawn as it is */ }
    logoLight.set(img, found);
    return found;
  };
  // a dark logo on a dark scene (or a light one on a light scene) is drawn in the colour that stands out
  function drawLogo(img, x, y, w, h, bg) {
    const light = lightOf(img);
    ctx.save();
    if (light !== null) {
      const back = lum(bg);
      if ((Math.max(light, back) + 0.05) / (Math.min(light, back) + 0.05) < 3) ctx.filter = back < 0.5 ? 'brightness(0) invert(1)' : 'brightness(0)';
    }
    ctx.drawImage(img, x, y, w, h);
    ctx.restore();
  }

  const palette = (tone) => {
    if (tone === 'light') {
      const bg = C.text;
      let hi = C.accent;
      for (let k = 0; k < 8 && contrast(hi, bg) < 3; k++) hi = mix(hi, C.background, 0.18);
      return { tone, bg, fg: C.background, hi, panel: mix(bg, C.background, 0.08), mute: alpha(C.background, 0.62) };
    }
    if (tone === 'accent') {
      const bg = C.accent;
      const fg = contrast(C.text, bg) >= contrast(C.background, bg) ? C.text : C.background;
      return { tone, bg, fg, hi: fg, panel: mix(bg, fg, 0.16), mute: alpha(fg, 0.72) };
    }
    const bg = C.background;
    let hi = C.accent;
    for (let k = 0; k < 8 && contrast(hi, bg) < 3; k++) hi = mix(hi, C.text, 0.18);
    return { tone: 'dark', bg, fg: C.text, hi, panel: mix(bg, C.text, 0.1), mute: alpha(C.text, 0.66) };
  };
  const toneOf = (s) => palette(s.tone ?? DEFAULT_TONE[s.kind] ?? 'dark');

  const font = (size, weight = look.weight) => `${weight} ${size}px ${family}`;

  function layout(text, maxW, maxH, size, min, weight = look.weight, lhK = 1.12) {
    let s = size;
    for (;;) {
      ctx.font = font(s, weight);
      const space = ctx.measureText(' ').width;
      const lines = [];
      let cur = { words: [], w: 0 };
      for (const word of String(text).split(/\s+/).filter(Boolean)) {
        const w = ctx.measureText(word).width;
        if (cur.words.length && cur.w + space + w > maxW) { lines.push(cur); cur = { words: [], w: 0 }; }
        cur.w += (cur.words.length ? space : 0) + w;
        cur.words.push({ t: word, w });
      }
      if (cur.words.length) lines.push(cur);
      const widest = Math.max(0, ...lines.map((l) => l.w));
      const h = lines.length * s * lhK;
      if ((widest <= maxW + 1 && h <= maxH) || s <= min) {
        for (const l of lines) { let x = 0; for (const w of l.words) { w.x = x; x += w.w + space; } }
        return { lines, size: s, lh: s * lhK, h, space, weight };
      }
      s *= 0.93;
    }
  }

  function drawBlock(L, x, y, w, { align = 'center', color, alphaOf = () => 1, offsetOf = () => 0 } = {}) {
    ctx.font = font(L.size, L.weight);
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'left';
    const outer = ctx.globalAlpha;
    let k = 0;
    L.lines.forEach((line, li) => {
      const left = align === 'center' ? x + (w - line.w) / 2 : align === 'right' ? x + w - line.w : x;
      for (const word of line.words) {
        ctx.globalAlpha = outer * alphaOf(k, li);
        ctx.fillStyle = typeof color === 'function' ? color(word, k) : color;
        ctx.fillText(word.t, left + word.x, y + li * L.lh + L.lh / 2 + offsetOf(k, li));
        k++;
      }
    });
    ctx.globalAlpha = outer;
  }

  const round = (x, y, w, h, r) => { ctx.beginPath(); ctx.roundRect(x, y, w, h, Math.min(r, h / 2, w / 2)); };

  function decorate(pal, i, t) {
    const r = rng(i * 7919 + 17);
    ctx.save();
    if (look.deco === 'bars') {
      ctx.fillStyle = pal.panel;
      for (let k = 0; k < 3; k++) {
        const x = r() * W + Math.sin(t * 0.3 + k * 2) * W * 0.04;
        const w = W * (0.08 + r() * 0.16);
        ctx.beginPath();
        ctx.moveTo(x, 0); ctx.lineTo(x + w, 0); ctx.lineTo(x + w - H * 0.35, H); ctx.lineTo(x - H * 0.35, H);
        ctx.closePath();
        ctx.fill();
      }
    } else if (look.deco === 'blobs') {
      for (let k = 0; k < 3; k++) {
        const cx = r() * W + Math.sin(t * 0.35 + k * 2.1) * W * 0.06;
        const cy = r() * H + Math.cos(t * 0.3 + k * 1.7) * H * 0.05;
        const rad = Math.max(W, H) * (0.28 + r() * 0.2);
        const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, rad);
        g.addColorStop(0, alpha(pal.tone === 'accent' ? pal.fg : pal.hi, 0.2));
        g.addColorStop(1, alpha(pal.tone === 'accent' ? pal.fg : pal.hi, 0));
        ctx.fillStyle = g;
        ctx.fillRect(0, 0, W, H);
      }
    } else {
      ctx.fillStyle = alpha(pal.fg, 0.14);
      const step = 6 * u;
      const drift = (t * 0.6 * u) % step;
      for (let x = step / 2 + drift; x < W; x += step) for (let y = step / 2; y < H; y += step) { ctx.beginPath(); ctx.arc(x, y, 0.2 * u, 0, 7); ctx.fill(); }
    }
    ctx.restore();
  }

  function mark(pal, s) {
    if (s.kind === 'cta' || s.mark === false) return;
    const y = portrait ? safe.y * 0.5 : H * 0.05;
    const logo = images[brand.logo];
    ctx.save();
    ctx.globalAlpha = 0.85;
    if (logo) {
      const { w, h } = sizeOf(logo);
      const hh = 4.6 * u;
      drawLogo(logo, safe.x, y - hh / 2, (hh * w) / h, hh, pal.bg);
    } else {
      ctx.font = font(3.2 * u, 800);
      ctx.textBaseline = 'middle';
      ctx.textAlign = 'left';
      ctx.fillStyle = pal.fg;
      ctx.fillText(String(brand.name ?? '').toUpperCase(), safe.x, y);
    }
    ctx.restore();
  }

  function captions(s, lt, d, pal) {
    const L = layout(s.say, safe.w * 0.94, 3 * 4.4 * u * 1.2, 4.4 * u, 3 * u, 700);
    const padX = 2.2 * u, padY = 1.5 * u;
    const w = Math.max(...L.lines.map((l) => l.w)) + padX * 2;
    const h = L.h + padY * 2;
    const x = safe.x + (safe.w - w) / 2;
    const y = safe.y + safe.h - h;
    const appear = E.out(prog(lt, 0.15, 0.3));
    ctx.save();
    ctx.globalAlpha = appear;
    ctx.fillStyle = alpha(C.background, 0.88);
    round(x, y + (1 - appear) * 2 * u, w, h, look.radius * u * 2);
    ctx.fill();
    const total = L.lines.reduce((n, l) => n + l.words.length, 0);
    const now = Math.floor(prog(lt, 0.2, Math.max(0.5, d - 0.5)) * total * 0.999);
    const lit = palette('dark').hi;
    drawBlock(L, x + padX, y + padY + (1 - appear) * 2 * u, w - padX * 2, {
      color: (_word, k) => (k === now ? lit : C.text),
      alphaOf: (k) => (k <= now ? 1 : 0.55),
    });
    ctx.restore();
  }

  // ---- scenes: each draws into the area A at the scene's own time e (entry clock) ----------

  const DRAW = {
    hook(s, e, pal, A, d) {
      const L = layout(s.text, A.w, A.h * (s.sub ? 0.58 : 0.7), (portrait ? 15 : 10.5) * u, 4.5 * u);
      const sub = s.sub ? layout(s.sub, A.w * 0.92, A.h * 0.2, 4.4 * u, 2.6 * u, 500) : null;
      const gap = sub ? 3.2 * u : 0;
      const bar = 3.6 * u;
      const total = L.h + bar + (sub ? gap + sub.h : 0);
      const y0 = A.y + (A.h - total) / 2;
      const em = new Set((s.em ?? []).map((w) => w.toLowerCase()));
      const strip = (w) => w.replace(/[.,!?;:¡¿"“”]/g, '').toLowerCase();
      const lastWord = L.lines.at(-1).words.at(-1);
      const isEm = (word) => (em.size ? em.has(strip(word.t)) : word === lastWord);
      let k = 0;
      L.lines.forEach((line, li) => {
        const top = y0 + li * L.lh;
        const left = A.x + (A.w - line.w) / 2;
        ctx.save();
        ctx.beginPath();
        ctx.rect(A.x - 3 * u, top - L.lh * 0.1, A.w + 6 * u, L.lh * 1.2);
        ctx.clip();
        ctx.font = font(L.size, L.weight);
        ctx.textBaseline = 'middle';
        ctx.textAlign = 'left';
        for (const word of line.words) {
          const start = 0.04 + k * 0.1;
          const p = prog(e, start, 0.5);
          const dy = (1 - E.back(p)) * L.size * 1.05;
          const x = left + word.x;
          const em1 = isEm(word);
          if (em1 && pal.tone === 'accent') {
            ctx.fillStyle = pal.fg;
            round(x - L.size * 0.16, top + L.lh * 0.08 + dy, word.w + L.size * 0.32, L.lh * 0.84, look.radius * u);
            ctx.fill();
            ctx.fillStyle = pal.bg;
          } else ctx.fillStyle = em1 ? pal.hi : pal.fg;
          ctx.fillText(word.t, x, top + L.lh / 2 + dy);
          k++;
        }
        ctx.restore();
      });
      const barW = A.w * 0.26 * E.out(prog(e, 0.5, 0.5));
      ctx.fillStyle = pal.tone === 'accent' ? pal.fg : pal.hi;
      round(A.x + (A.w - barW) / 2, y0 + L.h + 1.4 * u, barW, 1 * u, 1 * u);
      ctx.fill();
      if (sub) {
        const p = E.out(prog(e, 0.6, 0.5));
        ctx.fillStyle = pal.mute;
        drawBlock(sub, A.x + (A.w - A.w * 0.92) / 2, y0 + L.h + bar + gap + (1 - p) * 2 * u, A.w * 0.92, { color: pal.fg, alphaOf: () => p * 0.85 });
      }
    },

    product(s, e, pal, A, d, lt) {
      const img = images[s.image];
      const ratio = img ? Math.min(1.4, Math.max(0.75, sizeOf(img).w / sizeOf(img).h)) : 1;
      let title = null;
      let card;
      if (portrait) {
        title = s.title ? layout(s.title, A.w, A.h * 0.16, 6.4 * u, 3.4 * u) : null;
        const top = A.y + (title ? title.h + 2.5 * u : 0);
        const maxH = A.h - (top - A.y) - (s.caption ? 6 * u : 0);
        let w = A.w * 0.94;
        let h = w / ratio;
        if (h > maxH) { h = maxH; w = h * ratio; }
        card = { x: A.x + (A.w - w) / 2, y: top + (maxH - h) / 2, w, h };
      } else {
        let w = A.w * 0.5;
        let h = w / ratio;
        if (h > A.h * 0.92) { h = A.h * 0.92; w = h * ratio; }
        card = { x: A.x, y: A.y + (A.h - h) / 2, w, h };
        title = s.title ? layout(s.title, A.w - w - 5 * u, A.h * 0.5, 7 * u, 3.4 * u) : null;
      }
      const pop = prog(e, 0.0, 0.7);
      const sc = lerp(0.84, 1, E.back(pop));
      ctx.save();
      ctx.translate(card.x + card.w / 2, card.y + card.h / 2);
      ctx.rotate(lerp(-0.05, 0, E.out(pop)));
      ctx.scale(sc, sc);
      ctx.globalAlpha = E.out(prog(e, 0, 0.3));
      ctx.shadowColor = 'rgba(0,0,0,0.38)';
      ctx.shadowBlur = 5 * u;
      ctx.shadowOffsetY = 1.6 * u;
      ctx.fillStyle = pal.panel;
      round(-card.w / 2, -card.h / 2, card.w, card.h, look.radius * u * 1.6);
      ctx.fill();
      ctx.shadowColor = 'transparent';
      ctx.save();
      round(-card.w / 2, -card.h / 2, card.w, card.h, look.radius * u * 1.6);
      ctx.clip();
      if (img) {
        const { w, h } = sizeOf(img);
        const zoom = 1.04 + 0.1 * (lt / d);
        const k = Math.max(card.w / w, card.h / h) * zoom;
        ctx.drawImage(img, -(w * k) / 2, -(h * k) / 2, w * k, h * k);
      }
      ctx.restore();
      ctx.restore();

      if (title) {
        const tx = portrait ? A.x : card.x + card.w + 5 * u;
        const tw = portrait ? A.w : A.x + A.w - tx;
        const ty = portrait ? A.y : A.y + (A.h - title.h) / 2 - (s.caption ? 3 * u : 0);
        const p = E.out(prog(e, 0.15, 0.5));
        drawBlock(title, tx, ty + (1 - p) * 3 * u, tw, { align: portrait ? 'center' : 'left', color: pal.fg, alphaOf: () => p });
        if (!portrait && s.caption) {
          const cap = layout(s.caption, tw, A.h * 0.3, 4 * u, 2.6 * u, 500);
          const q = E.out(prog(e, 0.7, 0.5));
          drawBlock(cap, tx, ty + title.h + 2 * u + (1 - q) * 2 * u, tw, { align: 'left', color: pal.mute, alphaOf: () => q });
        }
      }
      if (portrait && s.caption) {
        const cap = layout(s.caption, A.w, 8 * u, 4.2 * u, 2.6 * u, 500);
        const q = E.out(prog(e, 0.7, 0.5));
        drawBlock(cap, A.x, A.y + A.h - cap.h + (1 - q) * 2 * u, A.w, { color: pal.mute, alphaOf: () => q });
      }
      (s.callouts ?? []).forEach((c, k) => {
        const start = 0.9 + k * 0.5;
        const p = E.back(prog(e, start, 0.45));
        if (p <= 0) return;
        const dx = card.x + c.at[0] * card.w;
        const dy = card.y + c.at[1] * card.h;
        ctx.font = font(3.6 * u, 700);
        const tw = ctx.measureText(c.text).width + 4 * u;
        const th = 6.4 * u;
        const up = c.at[1] < 0.5;
        const px = Math.min(A.x + A.w - tw / 2, Math.max(A.x + tw / 2, dx));
        const py = dy + (up ? -(th / 2 + 3.2 * u) : th / 2 + 3.2 * u);
        ctx.save();
        ctx.globalAlpha = clamp01(p);
        ctx.strokeStyle = pal.hi;
        ctx.lineWidth = 0.5 * u;
        ctx.beginPath();
        ctx.moveTo(dx, dy);
        ctx.lineTo(px, py + (up ? th / 2 : -th / 2));
        ctx.stroke();
        const ring = 1 + 0.5 * ((e * 1.6) % 1);
        ctx.fillStyle = pal.hi;
        ctx.beginPath(); ctx.arc(dx, dy, 1.1 * u, 0, 7); ctx.fill();
        ctx.strokeStyle = alpha(pal.hi, 1 - (ring - 1) * 2);
        ctx.beginPath(); ctx.arc(dx, dy, 1.1 * u * ring * 1.6, 0, 7); ctx.stroke();
        ctx.translate(px, py);
        ctx.scale(lerp(0.7, 1, p), lerp(0.7, 1, p));
        ctx.fillStyle = pal.hi;
        round(-tw / 2, -th / 2, tw, th, th / 2);
        ctx.fill();
        ctx.fillStyle = pal.bg;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(c.text, 0, 0.1 * u);
        ctx.restore();
      });
    },

    list(s, e, pal, A) {
      const n = s.items.length;
      const title = s.title ? layout(s.title, A.w, A.h * 0.16, 5.2 * u, 3 * u, 800) : null;
      const headH = title ? title.h + 3 * u : 0;
      const rowH = Math.min(16 * u, (A.h - headH) / n);
      const lift = Math.max(0, (A.h - headH - rowH * n) * 0.4);
      const top = A.y + lift + headH;
      if (title) {
        const p = E.out(prog(e, 0, 0.45));
        drawBlock(title, A.x, A.y + lift + (1 - p) * 3 * u, A.w, { align: 'left', color: pal.hi, alphaOf: () => p });
      }
      s.items.forEach((text, k) => {
        const start = 0.2 + k * 0.32;
        const p = E.out(prog(e, start, 0.5));
        const y = top + k * rowH;
        const h = rowH * 0.84;
        const slide = (1 - p) * A.w * 0.35;
        ctx.save();
        ctx.globalAlpha = p;
        ctx.translate(slide, 0);
        ctx.fillStyle = pal.panel;
        round(A.x, y, A.w, h, look.radius * u * 1.4);
        ctx.fill();
        const r = h * 0.3;
        const cx = A.x + h * 0.5;
        const cy = y + h / 2;
        ctx.fillStyle = pal.hi;
        ctx.beginPath(); ctx.arc(cx, cy, r, 0, 7); ctx.fill();
        ctx.fillStyle = pal.bg;
        if (s.marker === 'check') {
          ctx.strokeStyle = pal.bg; ctx.lineWidth = r * 0.28; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
          ctx.beginPath(); ctx.moveTo(cx - r * 0.42, cy + r * 0.02); ctx.lineTo(cx - r * 0.1, cy + r * 0.34); ctx.lineTo(cx + r * 0.46, cy - r * 0.34); ctx.stroke();
        } else {
          ctx.font = font(r * 1.15, 800);
          ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
          ctx.fillText(String(k + 1), cx, cy + r * 0.05);
        }
        const L = layout(text, A.w - h * 1.25, h * 0.86, Math.min(6.2 * u, h * 0.46), 2.6 * u, 700, 1.1);
        drawBlock(L, A.x + h * 1.05, y + (h - L.h) / 2, A.w - h * 1.25, { align: 'left', color: pal.fg });
        ctx.restore();
      });
    },

    stat(s, e, pal, A) {
      const m = /^(\D*?)(\d[\d.,]*)(.*)$/.exec(String(s.value));
      const grow = E.out(prog(e, 0.05, 1.1));
      let shown = String(s.value);
      let fraction = 1;
      if (m) {
        const target = parseFloat(m[2].replace(/,/g, ''));
        const decimals = (m[2].split('.')[1] ?? '').length;
        const now = target * grow;
        let text = decimals ? now.toFixed(decimals) : String(Math.round(now));
        if (m[2].includes(',')) text = text.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
        shown = m[1] + text + m[3];
        if (m[3].trim().startsWith('%') && target <= 100) fraction = target / 100;
      }
      const label = layout(s.label, A.w * 0.9, A.h * 0.2, 5.4 * u, 3 * u, 600);
      const V = layout(String(s.value), A.w * 0.8, A.h * 0.4, (portrait ? 24 : 20) * u, 8 * u, 900);
      const ringR = Math.min(A.w, A.h * 0.7) * 0.46;
      const cx = A.x + A.w / 2;
      const cy = A.y + A.h * 0.42;
      ctx.save();
      ctx.lineCap = 'round';
      ctx.lineWidth = 1.4 * u;
      ctx.strokeStyle = alpha(pal.fg, 0.2);
      ctx.beginPath(); ctx.arc(cx, cy, ringR, 0, 7); ctx.stroke();
      ctx.strokeStyle = pal.hi;
      ctx.beginPath(); ctx.arc(cx, cy, ringR, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * fraction * grow); ctx.stroke();
      ctx.restore();
      ctx.font = font(V.size, 900);
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillStyle = pal.fg;
      const pop = 1 + 0.04 * Math.sin(prog(e, 1.1, 0.4) * Math.PI);
      ctx.save();
      ctx.translate(cx, cy);
      ctx.scale(pop, pop);
      ctx.fillText(shown, 0, 0);
      ctx.restore();
      const p = E.out(prog(e, 0.7, 0.5));
      drawBlock(label, A.x, cy + ringR + 3 * u + (1 - p) * 2 * u, A.w, { color: pal.fg, alphaOf: () => p });
    },

    offer(s, e, pal, A) {
      const R = Math.min(A.w * 0.34, A.h * 0.24);
      const cx = A.x + A.w / 2;
      const cy = A.y + R + A.h * 0.04;
      const pop = E.bounce(prog(e, 0.05, 0.8));
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(-0.12 + Math.sin(e * 2.4) * 0.025);
      ctx.scale(pop, pop);
      const spikes = 14;
      ctx.fillStyle = pal.fg;
      ctx.beginPath();
      for (let k = 0; k < spikes * 2; k++) {
        const a = (k / (spikes * 2)) * Math.PI * 2;
        const rr = k % 2 ? R * 0.88 : R;
        ctx.lineTo(Math.cos(a) * rr, Math.sin(a) * rr);
      }
      ctx.closePath();
      ctx.fill();
      const B = layout(s.badge, R * 1.5, R * 1.1, R * 0.95, R * 0.3, 900);
      ctx.fillStyle = pal.bg;
      drawBlock(B, -R * 0.75, -B.h / 2, R * 1.5, { color: pal.bg });
      ctx.restore();
      const textTop = cy + R + 4 * u;
      const T = layout(s.text, A.w, A.h * 0.26, 6.6 * u, 3.4 * u, look.weight);
      const p = E.out(prog(e, 0.5, 0.5));
      drawBlock(T, A.x, textTop + (1 - p) * 3 * u, A.w, { color: pal.fg, alphaOf: () => p });
      let y = textTop + T.h + 3 * u;
      if (s.code) {
        const q = E.back(prog(e, 0.9, 0.5));
        ctx.save();
        ctx.globalAlpha = clamp01(q);
        ctx.font = `800 ${4.6 * u}px ${FAMILIES.mono}`;
        const label = String(s.code);
        const w = ctx.measureText(label).width + 8 * u;
        const h = 8 * u;
        ctx.translate(cx, y + h / 2);
        ctx.scale(lerp(0.8, 1, q), lerp(0.8, 1, q));
        ctx.setLineDash([1.4 * u, 1 * u]);
        ctx.lineWidth = 0.5 * u;
        ctx.strokeStyle = pal.fg;
        round(-w / 2, -h / 2, w, h, 1.6 * u);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = pal.fg;
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillText(label, 0, 0.2 * u);
        ctx.restore();
        y += h + 2.4 * u;
      }
      if (s.until) {
        const U = layout(s.until, A.w, 6 * u, 3.6 * u, 2.4 * u, 500);
        drawBlock(U, A.x, y, A.w, { color: pal.mute, alphaOf: () => E.out(prog(e, 1.1, 0.4)) });
      }
    },

    quote(s, e, pal, A, d) {
      const L = layout(s.text, A.w, A.h * 0.6, 8 * u, 3.8 * u, 700, 1.2);
      const by = s.by ? layout(s.by, A.w * 0.8, 8 * u, 4 * u, 2.6 * u, 600) : null;
      const glyph = 22 * u;
      const total = glyph * 0.5 + L.h + (by ? 5 * u + by.h : 0);
      const y0 = A.y + (A.h - total) / 2;
      const gp = E.back(prog(e, 0, 0.6));
      ctx.save();
      ctx.font = font(glyph, 900);
      ctx.fillStyle = pal.hi;
      ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
      ctx.translate(A.x, y0 + glyph * 0.62);
      ctx.scale(gp, gp);
      ctx.fillText('“', 0, 0);
      ctx.restore();
      const n = L.lines.reduce((c, l) => c + l.words.length, 0);
      const span = Math.min(d - 1.2, n * 0.18);
      drawBlock(L, A.x, y0 + glyph * 0.5, A.w, {
        align: 'left', color: pal.fg,
        alphaOf: (k) => E.out(prog(e, 0.35 + (k / n) * span, 0.35)),
        offsetOf: (k) => (1 - E.out(prog(e, 0.35 + (k / n) * span, 0.35))) * 1.6 * u,
      });
      if (by) {
        const p = E.out(prog(e, 0.5 + span, 0.5));
        ctx.fillStyle = pal.hi;
        round(A.x, y0 + glyph * 0.5 + L.h + 3 * u, 6 * u * p, 0.8 * u, 0.4 * u);
        ctx.fill();
        drawBlock(by, A.x, y0 + glyph * 0.5 + L.h + 5 * u, A.w, { align: 'left', color: pal.mute, alphaOf: () => p });
      }
    },

    compare(s, e, pal, A) {
      const gap = 3 * u;
      const boxes = portrait
        ? [{ x: A.x, y: A.y, w: A.w, h: (A.h - gap) / 2 }, { x: A.x, y: A.y + (A.h + gap) / 2, w: A.w, h: (A.h - gap) / 2 }]
        : [{ x: A.x, y: A.y, w: (A.w - gap) / 2, h: A.h }, { x: A.x + (A.w + gap) / 2, y: A.y, w: (A.w - gap) / 2, h: A.h }];
      [s.before, s.after].forEach((side, k) => {
        const box = boxes[k];
        const p = E.out(prog(e, 0.05 + k * 0.7, 0.55));
        const from = portrait ? { x: 0, y: (k ? 1 : -1) * A.h * 0.25 } : { x: (k ? 1 : -1) * A.w * 0.3, y: 0 };
        ctx.save();
        ctx.globalAlpha = p;
        ctx.translate(from.x * (1 - p), from.y * (1 - p));
        const after = k === 1;
        ctx.fillStyle = after ? pal.hi : pal.panel;
        round(box.x, box.y, box.w, box.h, look.radius * u * 1.8);
        ctx.fill();
        const ink = after ? pal.bg : pal.fg;
        const chip = side.label ? layout(side.label, box.w * 0.8, 6 * u, 3.4 * u, 2.4 * u, 800) : null;
        const T = layout(side.text, box.w - 8 * u, box.h - (chip ? chip.h + 10 * u : 8 * u), 7 * u, 3 * u, 700);
        const blockH = (chip ? chip.h + 2.4 * u : 0) + T.h;
        let y = box.y + (box.h - blockH) / 2;
        if (chip) {
          ctx.globalAlpha = p * 0.8;
          drawBlock(chip, box.x + 4 * u, y, box.w - 8 * u, { align: 'left', color: ink });
          ctx.globalAlpha = p;
          y += chip.h + 2.4 * u;
        }
        drawBlock(T, box.x + 4 * u, y, box.w - 8 * u, { align: 'left', color: ink });
        ctx.restore();
      });
    },

    cta(s, e, pal, A) {
      const logo = images[brand.logo];
      const T = layout(s.text, A.w, A.h * 0.4, (portrait ? 12 : 9) * u, 4.4 * u);
      const pillText = s.action ? layout(s.action, A.w * 0.8, 8 * u, 4.8 * u, 3 * u, 800) : null;
      const pillW = pillText ? Math.max(...pillText.lines.map((l) => l.w)) + 10 * u : 0;
      const pillH = pillText ? pillText.h + 4.6 * u : 0;
      const markH = logo ? 9 * u : 5 * u;
      const total = T.h + (pillText ? 5 * u + pillH : 0) + 7 * u + markH;
      let y = A.y + (A.h - total) / 2;
      const p = E.out(prog(e, 0, 0.55));
      drawBlock(T, A.x, y + (1 - p) * 4 * u, A.w, { color: pal.fg, alphaOf: () => p });
      y += T.h + 5 * u;
      if (pillText) {
        const q = E.back(prog(e, 0.4, 0.55));
        const pulse = 1 + 0.025 * Math.sin(e * 5);
        ctx.save();
        ctx.translate(A.x + A.w / 2, y + pillH / 2);
        ctx.scale(lerp(0.7, 1, q) * pulse, lerp(0.7, 1, q) * pulse);
        ctx.globalAlpha = clamp01(q);
        ctx.fillStyle = pal.hi;
        round(-pillW / 2, -pillH / 2, pillW, pillH, pillH / 2);
        ctx.fill();
        ctx.fillStyle = pal.bg;
        drawBlock(pillText, -pillW / 2, -pillText.h / 2, pillW, { color: pal.bg });
        ctx.restore();
        y += pillH;
      }
      y += 7 * u;
      const r = E.out(prog(e, 0.7, 0.5));
      ctx.save();
      ctx.globalAlpha = r;
      if (logo) {
        const { w, h } = sizeOf(logo);
        const hh = markH;
        const ww = (hh * w) / h;
        drawLogo(logo, A.x + (A.w - ww) / 2, y, ww, hh, pal.bg);
      } else {
        ctx.font = font(5 * u, 800);
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillStyle = pal.fg;
        ctx.fillText(String(brand.name ?? '').toUpperCase(), A.x + A.w / 2, y + markH / 2);
      }
      ctx.restore();
    },
  };

  const sceneAt = (t) => {
    for (let k = scenes.length - 1; k >= 0; k--) if (t >= scenes[k].from - 1e-6) return k;
    return 0;
  };

  function drawScene(index, t) {
    const s = scenes[index];
    const pal = toneOf(s);
    const lt = Math.max(0, t - s.from);
    const d = s.to - s.from;
    ctx.fillStyle = pal.bg;
    ctx.fillRect(0, 0, W, H);
    decorate(pal, index, t);
    mark(pal, s);
    const withCaption = plan.captions && s.say;
    const A = { x: safe.x, y: safe.y, w: safe.w, h: safe.h - (withCaption ? 13 * u : 0) };
    const draw = DRAW[s.kind];
    if (draw) draw(s, lt - 0.08, pal, A, d, lt);
    if (withCaption) captions(s, lt, d, pal);
  }

  const TRANSITION = 0.2;
  window.renderFrame = (time) => {
    const t = Math.min(Math.max(0, time), seconds - 1e-4);
    let index = sceneAt(t);
    let wipe = null;
    for (let k = 1; k < scenes.length; k++) {
      const b = scenes[k].from;
      if (Math.abs(t - b) < TRANSITION) {
        const p = (t - (b - TRANSITION)) / (2 * TRANSITION);
        index = p < 0.5 ? k - 1 : k;
        wipe = { p, k };
        break;
      }
    }
    drawScene(index, t);
    if (wipe) {
      const { p, k } = wipe;
      const next = toneOf(scenes[k]);
      const color = next.bg === C.accent ? C.background : C.accent;
      const cover = p < 0.5 ? E.inOut(p * 2) : 1 - E.inOut(p * 2 - 1);
      const dir = k % 3;
      ctx.save();
      ctx.fillStyle = color;
      if (dir === 0) {
        const left = p < 0.5 ? W * (1 - cover) : 0;
        const right = p < 0.5 ? W : W * (1 - cover);
        ctx.fillRect(left, 0, right - left, H);
      } else if (dir === 1) {
        const top = p < 0.5 ? H * (1 - cover) : 0;
        const bottom = p < 0.5 ? H : H * (1 - cover);
        ctx.fillRect(0, top, W, bottom - top);
      } else {
        const r = Math.hypot(W, H) * 0.5 * cover;
        ctx.beginPath();
        ctx.arc(W / 2, H / 2, r, 0, 7);
        ctx.fill();
      }
      ctx.restore();
    }
  };
};
