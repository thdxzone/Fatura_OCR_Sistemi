/* Ortak arayüz bileşenleri. app.js'ten önce yüklenir; HTML metni üretir, veri çekmez.
   Görsel değerler tokens.css'te, stiller components.css'tedir. */
'use strict';

const ui = (() => {
  const escape = (value) =>
    String(value ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
    );
  const attrs = (map = {}) =>
    Object.entries(map)
      .filter(([, v]) => v !== undefined && v !== null && v !== false)
      .map(([k, v]) => (v === true ? ` ${k}` : ` ${k}="${escape(v)}"`))
      .join('');

  /** Cam yüzeyli kart. content güvenilir (önceden kaçışlanmış) HTML'dir. */
  function GlassCard({ tag = 'section', className = '', padded = true, attributes = {}, content = '' } = {}) {
    const cls = ['glass-card', padded ? 'pad' : '', className].filter(Boolean).join(' ');
    return `<${tag} class="${cls}"${attrs(attributes)}>${content}</${tag}>`;
  }

  /** Para metnini simge / ana kısım / küsurat olarak ayırır: "₺28.416.930,40". */
  function splitAmount(text) {
    const match = String(text).match(/^([^\d-]*)(-?[\d.]+)(,\d+)?(.*)$/);
    if (!match) return { prefix: '', main: String(text), decimal: '' };
    return { prefix: (match[1] + match[4]).trim(), main: match[2], decimal: match[3] || '' };
  }

  /** KPI kartı. value biçimlenmiş metindir (money()/sayı); tone: blue|teal|amber|green. */
  function KpiCard({ label, value, note, icon = '', tone = 'blue', wide = false }) {
    const { prefix, main, decimal } = splitAmount(value);
    return GlassCard({
      tag: 'article',
      padded: false,
      className: `kpi-card tone-${tone}${wide ? ' wide' : ''}`,
      content: `<div class="kpi-head"><span>${escape(label)}</span><span class="kpi-icon">${icon}</span></div>
        <div class="kpi-value">${prefix ? `<span class="kpi-prefix">${escape(prefix)}</span>` : ''}<span>${escape(main)}</span>${decimal ? `<span class="kpi-decimal">${escape(decimal)}</span>` : ''}</div>
        <span class="kpi-note"><span class="kpi-dot" aria-hidden="true"></span>${escape(note)}</span>`,
    });
  }

  const STATUS = {
    approved: ['approved', 'Onaylandı'],
    review: ['review', 'İnceleme bekliyor'],
    processing: ['info', 'Okunuyor'],
    duplicate: ['error', 'Zaten kayıtlı'],
  };

  /** Belge durumu çipi; bilinmeyen durum inceleme bekliyor sayılır. */
  function StatusChip(status) {
    const [tone, text] = STATUS[status] || STATUS.review;
    return `<span class="status-chip ${tone}">${text}</span>`;
  }

  /**
   * Yığılmış çubuk grafik.
   * series: [{key, label, color}]  data: [{label, values: {key: number}, title}]
   * format: değer → metin (eksen etiketi için kısa biçim formatAxis).
   */
  function StackedBarChart({ series, data, ariaLabel, formatAxis = (n) => String(Math.round(n)), emptyText = '' }) {
    const width = 650, height = 245, left = 50, right = 15, top = 20, bottom = 33;
    const plot = height - top - bottom;
    const total = (d) => series.reduce((sum, s) => sum + (Number(d.values[s.key]) || 0), 0);
    const upper = Math.max(1, ...data.map(total)) * 1.15;
    const step = data.length ? (width - left - right) / data.length : 0;
    const bar = Math.min(30, step * 0.5);
    const ticks = Array.from({ length: 5 }, (_, i) => {
      const y = top + (plot * i) / 4;
      return `<line x1="${left}" y1="${y}" x2="${width - right}" y2="${y}"/><text x="${left - 10}" y="${y + 4}" text-anchor="end">${escape(formatAxis(upper * (1 - i / 4)))}</text>`;
    }).join('');
    const bars = data
      .map((d, i) => {
        const x = left + step * i + step / 2;
        let base = top + plot;
        const rects = series
          .map((s) => {
            const h = ((Number(d.values[s.key]) || 0) / upper) * plot;
            base -= h;
            return h > 0 ? `<rect x="${x - bar / 2}" y="${base}" width="${bar}" height="${h}" rx="3" fill="${s.color}"/>` : '';
          })
          .join('');
        return `<g class="chart-bar-group" tabindex="0" role="img" aria-label="${escape(d.title || d.label)}"><rect class="hit" x="${x - step / 2 + 2}" y="${top - 5}" width="${step - 4}" height="${plot + 10}" rx="8"/>${rects}<text class="chart-xlabel" x="${x}" y="${height - 8}" text-anchor="middle">${escape(d.label)}</text><title>${escape(d.title || d.label)}</title></g>`;
      })
      .join('');
    const legend = series
      .map((s) => `<li><span class="chart-swatch" style="background:${s.color}" aria-hidden="true"></span>${escape(s.label)}</li>`)
      .join('');
    return `<figure class="chart" style="margin:0"><svg viewBox="0 0 ${width} ${height}" role="group" aria-label="${escape(ariaLabel)}"><g class="chart-axis">${ticks}</g>${bars}</svg><ul class="chart-legend">${legend}</ul>${emptyText ? `<p class="chart-empty-note">${escape(emptyText)}</p>` : ''}</figure>`;
  }

  /**
   * Halka grafik. segments: [{label, value: number, display, color}]
   * centerValue/centerLabel ortadaki metin.
   */
  function DonutChart({ segments, centerValue = '', centerLabel = '', ariaLabel }) {
    const r = 58, c = 2 * Math.PI * r;
    const total = segments.reduce((sum, s) => sum + Math.max(0, Number(s.value) || 0), 0);
    let offset = 0;
    const arcs = total
      ? segments
          .map((s) => {
            const length = (Math.max(0, Number(s.value) || 0) / total) * c;
            const arc = `<circle cx="75" cy="75" r="${r}" fill="none" stroke="${s.color}" stroke-width="14" stroke-dasharray="${length} ${c - length}" stroke-dashoffset="${-offset}" transform="rotate(-90 75 75)"/>`;
            offset += length;
            return arc;
          })
          .join('')
      : '';
    const legend = segments
      .map((s) => `<li><span class="chart-swatch" style="background:${s.color}" aria-hidden="true"></span><span>${escape(s.label)}</span><strong>${escape(s.display ?? s.value)}</strong></li>`)
      .join('');
    return `<figure class="donut-chart" style="margin:0"><svg viewBox="0 0 150 150" role="img" aria-label="${escape(ariaLabel)}"><circle class="donut-track" cx="75" cy="75" r="${r}" fill="none" stroke-width="14"/>${arcs}<text class="donut-center-value" x="75" y="78" text-anchor="middle">${escape(centerValue)}</text><text class="donut-center-label" x="75" y="96" text-anchor="middle">${escape(centerLabel)}</text></svg><ul class="chart-legend">${legend}</ul></figure>`;
  }

  /** Sayfa arka planı: ızgara + OCR köşe işaretleri. Bir kez eklenir. */
  function AppBackground() {
    if (document.querySelector('.app-background')) return;
    document.body.insertAdjacentHTML(
      'afterbegin',
      `<svg class="app-background" aria-hidden="true" focusable="false">
        <defs>
          <pattern id="bg-grid" width="24" height="24" patternUnits="userSpaceOnUse"><path class="grid-line" d="M24 0H0V24" fill="none" stroke-width="1"/></pattern>
          <pattern id="bg-ocr" width="216" height="216" patternUnits="userSpaceOnUse">
            <g class="motif-line" fill="none" stroke-width="1.25" stroke-linecap="round">
              <path d="M24 38v-10h10M98 28h10v10M108 70v10h-10M34 80h-10v-10"/>
              <path d="M38 44h52M38 54h34M38 64h44" stroke-dasharray="2 5"/>
              <path d="M134 150v-8h8M190 142h8v8M198 172v8h-8M142 180h-8v-8"/>
            </g>
            <g class="motif-fill">
              <rect x="146" y="154" width="36" height="3" rx="1.5"/><rect x="146" y="163" width="22" height="3" rx="1.5"/>
              <circle cx="170" cy="40" r="2"/><circle cx="180" cy="40" r="2"/><circle cx="190" cy="40" r="2"/>
              <rect x="30" y="160" width="64" height="2" rx="1"/>
            </g>
          </pattern>
        </defs>
        <rect width="100%" height="100%" fill="url(#bg-grid)"/><rect width="100%" height="100%" fill="url(#bg-ocr)"/>
      </svg>`,
    );
  }

  const token = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const ms = (name) => {
    const value = token(name);
    return value.endsWith('ms') ? parseFloat(value) : parseFloat(value) * 1000 || 0;
  };
  const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /**
   * Alt gezinme — damla geçişi. Aşamalar (tokens.css → "alt menü damlası"):
   *  0 ms dokunuş · ~180 ms gerilme (ana damla hızla çıkar, kuyruk geride kalır, gooey
   *  filtre aralarında köprü oluşturur) · ~400 ms kopma (köprü incelir, ana damla
   *  yatayda ezilir) · 520–780 ms yerleşme (kuyruk emilir, ikon büyür, turkuaz dalga).
   *  Gooey filtre yalnızca damla katmanına uygulanır; yazılar net kalır.
   */
  const NavBar = {
    current: null,
    init() {
      const nav = document.querySelector('.navbar');
      if (!nav || nav.querySelector('.navbar-goo')) return;
      const blur = token('--goo-blur') || '7', alpha = token('--goo-alpha') || '24', shift = token('--goo-shift') || '-11';
      nav.insertAdjacentHTML(
        'afterbegin',
        `<svg class="navbar-filter" width="0" height="0" aria-hidden="true" focusable="false"><filter id="navbar-goo-filter"><feGaussianBlur in="SourceGraphic" stdDeviation="${escape(blur)}" result="blur"/><feColorMatrix in="blur" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 ${escape(alpha)} ${escape(shift)}" result="goo"/><feComposite in="SourceGraphic" in2="goo" operator="atop"/></filter></svg><span class="navbar-goo" aria-hidden="true"><span class="drop-tail"></span><span class="drop-main"></span></span>`,
      );
      nav.classList.add('no-anim');
      // Pencere boyutu değişince damla bulunduğu sekmeye animasyonsuz hizalanır.
      window.addEventListener('resize', () => {
        if (!this.current) return;
        nav.classList.add('no-anim');
        this.place(nav, nav.querySelector(`a[data-page="${this.current}"]`) || nav.querySelector('a[data-page]'));
        requestAnimationFrame(() => nav.classList.remove('no-anim'));
      });
    },
    place(nav, link) {
      const tail = parseFloat(token('--tail-size')) || 40;
      nav.style.setProperty('--drop-w', `${link.offsetWidth}px`);
      nav.style.setProperty('--main-x', `${link.offsetLeft}px`);
      nav.style.setProperty('--tail-x', `${link.offsetLeft + (link.offsetWidth - tail) / 2}px`);
    },
    setActive(page) {
      const nav = document.querySelector('.navbar');
      if (!nav) return;
      if (!nav.querySelector('.navbar-goo')) this.init();
      const links = [...nav.querySelectorAll('a[data-page]')];
      const known = links.some((a) => a.dataset.page === page);
      const target = links.find((a) => a.dataset.page === page) || links[0];
      const previous = this.current ? links.find((a) => a.dataset.page === this.current) : null;
      links.forEach((a) => {
        const active = known && a === target;
        a.classList.toggle('active', active);
        if (active) a.setAttribute('aria-current', 'page');
        else a.removeAttribute('aria-current');
      });
      this.current = page;
      // Alt menüde olmayan sayfada (ör. Yetki Merkezi) damla gösterilmez.
      nav.classList.toggle('no-active', !known);
      const moving = known && previous && previous !== target && this.wasKnown !== false && !reducedMotion();
      this.wasKnown = known;
      if (!moving) {
        nav.classList.add('no-anim');
        this.place(nav, target);
        requestAnimationFrame(() => requestAnimationFrame(() => nav.classList.remove('no-anim')));
        return;
      }
      this.place(nav, target);
      // Ezilme: yolda yatay gerilir, varışta dikey toparlanır.
      nav.querySelector('.drop-main').animate(
        [
          { scale: '1 1' },
          { scale: `${token('--squash-stretch-x')} ${token('--squash-stretch-y')}`, offset: 0.35 },
          { scale: `${token('--squash-settle-x')} ${token('--squash-settle-y')}`, offset: 0.75 },
          { scale: '1 1' },
        ],
        { duration: ms('--squash-dur'), easing: 'ease-in-out' },
      );
      // Dalga + ikon: sınıf yeniden eklenerek animasyon her geçişte baştan oynar.
      links.forEach((a) => a.classList.remove('arrive'));
      void target.offsetWidth;
      target.classList.add('arrive');
      // İçerik geçiş yönünde kayarak gelir.
      const direction = Math.sign(links.indexOf(target) - links.indexOf(previous));
      document.getElementById('app')?.animate(
        [
          { transform: `translateX(${direction * (parseFloat(token('--page-shift')) || 28)}px)`, opacity: 0 },
          { transform: 'none', opacity: 1 },
        ],
        { duration: ms('--page-dur'), easing: token('--ease-out') || 'ease-out' },
      );
    },
  };

  return { GlassCard, KpiCard, StatusChip, StackedBarChart, DonutChart, AppBackground, NavBar, splitAmount };
})();
