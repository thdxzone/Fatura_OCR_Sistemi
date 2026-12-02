/* Giriş ekranı, oturum, kullanıcı menüsü ve Yetki Merkezi.
   app.js'ten sonra yüklenir; uygulamayı boot() başlatır. Yetkiler sunucuda da denetlenir;
   buradaki gizleme yalnızca kullanım kolaylığıdır. */
'use strict';

const ACTION_LABELS = {
  giris: 'Giriş',
  giris_basarisiz: 'Hatalı giriş denemesi',
  giris_kilitli: 'Kilitli hesaba giriş denemesi',
  cikis: 'Çıkış',
  sifre_degistirme: 'Şifre değiştirme',
  sifre_sifirlama: 'Şifre sıfırlama',
  kullanici_ekleme: 'Kullanıcı ekleme',
  kullanici_guncelleme: 'Kullanıcı güncelleme',
  ilk_admin: 'İlk Admin oluşturma',
  fatura_yukleme: 'Fatura yükleme',
  elle_fatura: 'Elle fatura girişi',
  sayfalara_ayirma: 'Sayfalara ayırma',
  taslak_kaydetme: 'Taslak kaydetme',
  fatura_onaylama: 'Fatura onaylama',
  fatura_silme: 'Fatura silme',
  yeniden_okuma: 'Yeniden okuma',
  hizmet_ekleme: 'Hizmet ekleme',
  hizmet_guncelleme: 'Hizmet güncelleme',
};
const DETAIL_LABELS = {
  rol: 'Rol',
  aktif: 'Aktif',
  ad: 'Ad',
  belge_sayisi: 'Belge sayısı',
  satici: 'Satıcı',
  hizmet_id: 'Hizmet',
};
const ACTION_TONE = {
  giris_basarisiz: 'error',
  giris_kilitli: 'error',
  fatura_silme: 'error',
  fatura_onaylama: 'approved',
  kullanici_ekleme: 'info',
  kullanici_guncelleme: 'info',
  sifre_sifirlama: 'review',
};

const can = (permission) => Boolean(state.session?.user?.permissions?.includes(permission));
const roleLabel = (id) => state.session?.roles?.find((r) => r.id === id)?.label || id;
const initials = (name) =>
  (name || '?')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toLocaleUpperCase('tr'))
    .join('');
const dateTime = (value) =>
  value
    ? new Intl.DateTimeFormat('tr-TR', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      }).format(new Date(value))
    : '—';
const jsonPost = (url, body) =>
  api(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

// ---------- Oturum ----------
async function boot() {
  ui.AppBackground();
  ui.NavBar.init();
  try {
    state.session = await api('/api/session');
  } catch (error) {
    if (error.status === 401) return renderLogin();
    app.innerHTML = `<div class="inline-error">${esc(error.message)}<button class="btn btn-light" data-action="reload">Yeniden dene</button></div>`;
    return;
  }
  startSession();
}

function startSession() {
  document.body.classList.remove('auth-screen');
  Object.keys(state.session.permissions || {}).forEach((p) => document.body.classList.toggle(`can-${p}`, can(p)));
  renderAccount();
  state.route = '';
  navigate();
}

// API 401 döndürürse (oturum süresi doldu, hesap pasife alındı) giriş ekranına dönülür.
function sessionExpired(message) {
  if (!state.session) return;
  state.session = null;
  state.dirty = false;
  clearTimeout(state.poll);
  renderLogin(message || 'Oturumunuz sona erdi. Lütfen yeniden giriş yapın.');
}

function renderLogin(notice = '') {
  state.session = null;
  document.body.classList.add('auth-screen');
  closeAccountMenu();
  app.innerHTML = /* HTML */ `<div class="login-wrap">
    ${ui.GlassCard({
      tag: 'section',
      padded: false,
      className: 'login-card',
      attributes: { 'aria-labelledby': 'login-title' },
      content: /* HTML */ `<div class="login-brand">
          <img src="/assets/logo.png" alt="THDX" />
          <span>Fatura<small>YÖNETİM PLATFORMU</small></span>
        </div>
        <div class="login-head">
          <span class="eyebrow">MALİ İŞLER</span>
          <h1 id="login-title">Giriş yapın</h1>
          <p>Hastane kullanıcı adınız ve şifrenizle devam edin.</p>
        </div>
        ${notice ? `<p class="login-notice" role="status">${esc(notice)}</p>` : ''}
        <form id="login-form" novalidate>
          <label class="login-field">
            <span>Kullanıcı adı</span>
            <input name="username" autocomplete="username" autocapitalize="none" spellcheck="false" required />
          </label>
          <label class="login-field">
            <span>Şifre</span>
            <input name="password" type="password" autocomplete="current-password" required />
          </label>
          <p class="login-error" id="login-error" role="alert"></p>
          <button class="btn btn-primary login-submit" type="submit">${icon('lock')}<span>Giriş yap</span></button>
        </form>
        <p class="login-foot">${icon('info')} Şifrenizi unuttuysanız sistem yöneticinize başvurun.</p>`,
    })}
  </div>`;
  const form = $('#login-form');
  form.username.focus();
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const error = $('#login-error');
    const values = Object.fromEntries(new FormData(form));
    if (!values.username.trim() || !values.password) {
      error.textContent = 'Kullanıcı adı ve şifre gerekli.';
      return;
    }
    const submit = form.querySelector('[type="submit"]');
    submit.disabled = true;
    error.textContent = '';
    try {
      state.session = await jsonPost('/api/login', values);
      startSession();
    } catch (e) {
      error.textContent = e.message;
      form.password.value = '';
      form.password.focus();
      submit.disabled = false;
    }
  });
}

// ---------- Başlıktaki kullanıcı menüsü ----------
function renderAccount() {
  const user = state.session.user;
  const box = $('.account');
  if (!box) return;
  const items = [
    can('users') || can('logs')
      ? `<a role="menuitem" href="#access">${icon('shield')}Yetki Merkezi</a>`
      : '',
    state.session.login_required
      ? `<button role="menuitem" type="button" data-account="password">${icon('lock')}Şifremi değiştir</button>`
      : '',
    state.session.login_required
      ? `<button role="menuitem" type="button" data-account="logout">${icon('external')}Çıkış yap</button>`
      : '',
  ].join('');
  box.innerHTML = /* HTML */ `<button type="button" class="account-button" aria-haspopup="menu" aria-expanded="false" ${items ? '' : 'disabled'}>
      <span class="avatar">${esc(initials(user.name))}</span>
      <span class="account-text">${esc(user.name)}<small>${esc(user.role_label)}</small></span>
      ${items ? `<span class="account-caret">${icon('chevron')}</span>` : ''}
    </button>
    <div class="account-menu" role="menu" hidden>${items}</div>`;
  const button = $('.account-button', box);
  const menu = $('.account-menu', box);
  button.onclick = () => (menu.hidden ? openAccountMenu() : closeAccountMenu());
  menu.addEventListener('click', async (e) => {
    const act = e.target.closest('[data-account]')?.dataset.account;
    if (e.target.closest('a')) closeAccountMenu();
    if (!act) return;
    closeAccountMenu();
    if (act === 'password') passwordDialog();
    if (act === 'logout') {
      if (state.dirty && !(await canLeave())) return;
      try {
        await jsonPost('/api/logout', {});
      } finally {
        state.dirty = false;
        renderLogin('Çıkış yaptınız.');
      }
    }
  });
  menu.addEventListener('keydown', (e) => {
    const entries = [...menu.querySelectorAll('[role="menuitem"]')];
    const index = entries.indexOf(document.activeElement);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      entries[(index + (e.key === 'ArrowDown' ? 1 : -1) + entries.length) % entries.length]?.focus();
    }
    if (e.key === 'Escape') {
      closeAccountMenu();
      button.focus();
    }
  });
}

function openAccountMenu() {
  const menu = $('.account-menu');
  if (!menu) return;
  menu.hidden = false;
  $('.account-button').setAttribute('aria-expanded', 'true');
  menu.querySelector('[role="menuitem"]')?.focus();
}

function closeAccountMenu() {
  const menu = $('.account-menu');
  if (!menu || menu.hidden) return;
  menu.hidden = true;
  $('.account-button')?.setAttribute('aria-expanded', 'false');
}

document.addEventListener('mousedown', (e) => {
  if (!e.target.closest('.account')) closeAccountMenu();
});

// ---------- Ortak form penceresi ----------
function formDialog({ title, body, submitText, onSubmit }) {
  const box = document.createElement('dialog');
  box.className = 'service-dialog account-dialog';
  box.setAttribute('aria-labelledby', 'account-dialog-title');
  box.innerHTML = /* HTML */ `<form novalidate>
    <h2 id="account-dialog-title">${esc(title)}</h2>
    ${body}
    <p class="service-dialog-error" role="alert"></p>
    <div class="approval-actions">
      <button type="button" class="btn btn-light" data-cancel>Vazgeç</button
      ><button class="btn btn-primary" type="submit">${esc(submitText)}</button>
    </div>
  </form>`;
  document.body.append(box);
  const previous = document.activeElement;
  box.querySelector('[data-cancel]').onclick = () => box.close();
  box.addEventListener('close', () => {
    box.remove();
    previous?.focus?.();
  });
  box.querySelector('form').onsubmit = async (event) => {
    event.preventDefault();
    const submit = box.querySelector('[type="submit"]');
    submit.disabled = true;
    try {
      await onSubmit(Object.fromEntries(new FormData(event.target)), event.target);
      box.close();
    } catch (error) {
      box.querySelector('[role="alert"]').textContent = error.message;
      submit.disabled = false;
    }
  };
  box.showModal();
  box.querySelector('input:not([disabled]), select')?.focus();
  return box;
}

const passwordFields = (current = true) => /* HTML */ `${current
    ? `<label class="field"><span>Mevcut şifre</span><input name="current" type="password" autocomplete="current-password" required /></label>`
    : ''}
  <label class="field"><span>Yeni şifre</span><input name="new" type="password" autocomplete="new-password" minlength="10" required /></label>
  <label class="field"><span>Yeni şifre (tekrar)</span><input name="repeat" type="password" autocomplete="new-password" minlength="10" required /></label>
  <p class="field-hint">En az 10 karakter. Şifre değişince açık oturumlar kapanır.</p>`;

function checkRepeat(values) {
  if ((values.new || '').length < 10) throw new Error('Şifre en az 10 karakter olmalı.');
  if (values.new !== values.repeat) throw new Error('Yeni şifreler aynı değil.');
}

function passwordDialog() {
  formDialog({
    title: 'Şifremi değiştir',
    body: passwordFields(true),
    submitText: 'Şifreyi değiştir',
    onSubmit: async (values) => {
      checkRepeat(values);
      await jsonPost('/api/password', { current: values.current, new: values.new });
      renderLogin('Şifreniz değiştirildi. Yeni şifrenizle giriş yapın.');
    },
  });
}

// ---------- Yetki Merkezi ----------
state.access = { tab: null, users: null, log: null, logFilter: { user: '', action: '' }, logOffset: 0 };
const LOG_PAGE = 50;

async function renderAccess() {
  if (!can('users') && !can('logs')) {
    app.innerHTML = `<div class="inline-error">Bu sayfayı görüntüleme yetkiniz yok.</div>`;
    return;
  }
  const a = state.access;
  if (!a.tab || (a.tab === 'users' && !can('users')) || (a.tab === 'logs' && !can('logs')))
    a.tab = can('users') ? 'users' : 'logs';
  const tabs = [
    can('users') ? ['users', 'Kullanıcılar', 'files'] : null,
    can('logs') ? ['logs', 'İşlem kayıtları', 'clock'] : null,
  ].filter(Boolean);
  app.innerHTML = /* HTML */ `<div class="page v2 access-page">
    ${heading(
      'YETKİ MERKEZİ',
      'Kullanıcılar ve yetkiler',
      'Kimin hangi işlemi yapabileceğini yönetin; yapılan işlemleri izleyin.',
      can('users') ? button('Yeni kullanıcı', 'plus', 'user-new') : '',
    )}
    <div class="access-tabs" role="tablist" aria-label="Yetki Merkezi bölümleri">
      ${tabs
        .map(
          ([id, label, i]) => /* HTML */ `<button type="button" role="tab" id="tab-${id}" data-action="access-tab"
            data-value="${id}" aria-selected="${a.tab === id}" aria-controls="access-panel" tabindex="${a.tab === id ? 0 : -1}">
            ${icon(i)}<span>${label}</span></button>`,
        )
        .join('')}
    </div>
    <div id="access-panel" role="tabpanel" aria-labelledby="tab-${a.tab}">
      <div class="initial-loader">Yükleniyor…</div>
    </div>
  </div>`;
  try {
    if (a.tab === 'users') {
      a.users = await api('/api/users');
      if (state.route === 'access') $('#access-panel').innerHTML = usersPanel();
    } else {
      if (can('users') && !a.users) a.users = await api('/api/users');
      await loadLog();
    }
  } catch (error) {
    if (state.route === 'access')
      $('#access-panel').innerHTML = `<div class="inline-error">${esc(error.message)}</div>`;
  }
}

function usersPanel() {
  const { users, roles, permissions } = state.access.users;
  const me = state.session.user.id;
  const rows = users
    .map(
      (u) => /* HTML */ `<tr class="${u.active ? '' : 'inactive'}">
        <td>
          <div class="vendor">
            <span class="vendor-badge user-initials" aria-hidden="true">${esc(initials(u.name))}</span>
            <div class="vendor-text"><strong>${esc(u.name)}${u.id === me ? ' <em>(siz)</em>' : ''}</strong><span>${esc(u.username)}</span></div>
          </div>
        </td>
        <td><span class="role-pill role-${esc(u.role)}">${esc(u.role_label)}</span></td>
        <td><span class="status-chip ${u.active ? 'approved' : 'error'}">${u.active ? 'Aktif' : 'Pasif'}</span></td>
        <td class="nowrap">${dateTime(u.last_login)}</td>
        <td class="num-col">
          <div class="row-actions">
            <button type="button" class="btn btn-light btn-small" data-action="user-edit" data-id="${esc(u.id)}">${icon('pen')}<span>Düzenle</span></button>
            <button type="button" class="btn btn-light btn-small" data-action="user-password" data-id="${esc(u.id)}">${icon('lock')}<span>Şifre sıfırla</span></button>
          </div>
        </td>
      </tr>`,
    )
    .join('');
  const matrix = /* HTML */ `<div class="data-table-wrap">
    <table class="data-table role-matrix">
      <caption class="sr-only">Rollere göre yetkiler</caption>
      <thead><tr><th scope="col">Yetki</th>${roles.map((r) => `<th scope="col">${esc(r.label)}</th>`).join('')}</tr></thead>
      <tbody>
        ${Object.entries(permissions)
          .map(
            ([key, label]) => /* HTML */ `<tr><th scope="row">${esc(label)}</th>${roles
              .map((r) =>
                r.permissions.includes(key)
                  ? `<td class="yes">${icon('check')}<span class="sr-only">Var</span></td>`
                  : `<td class="no"><span aria-hidden="true">—</span><span class="sr-only">Yok</span></td>`,
              )
              .join('')}</tr>`,
          )
          .join('')}
      </tbody>
    </table>
  </div>`;
  return /* HTML */ `<div class="section-row top">
    ${ui.GlassCard({
      padded: false,
      className: 'access-card wide',
      attributes: { 'aria-labelledby': 'users-title' },
      content: /* HTML */ `<div class="access-card-head card-title">
          <h3 id="users-title">Kullanıcılar</h3>
          <span>${users.filter((u) => u.active).length} aktif · ${users.length} toplam</span>
        </div>
        <div class="data-table-wrap">
          <table class="data-table users-table">
            <thead><tr>
              <th scope="col">Kullanıcı</th><th scope="col">Rol</th><th scope="col">Durum</th>
              <th scope="col">Son giriş</th><th scope="col" class="num-col"><span class="sr-only">İşlemler</span></th>
            </tr></thead>
            <tbody>${rows}</tbody>
          </table>
        </div>`,
    })}
    ${ui.GlassCard({
      padded: false,
      className: 'access-card',
      attributes: { 'aria-labelledby': 'matrix-title' },
      content: /* HTML */ `<div class="access-card-head card-title">
          <h3 id="matrix-title">Rol yetkileri</h3>
          <span>Roller sabittir; kullanıcıya rol atanır.</span>
        </div>
        ${matrix}`,
    })}
  </div>`;
}

function roleOptions(selected) {
  return state.access.users.roles
    .map((r) => `<option value="${esc(r.id)}"${r.id === selected ? ' selected' : ''}>${esc(r.label)}</option>`)
    .join('');
}

function userDialog(user = null) {
  const self = user && user.id === state.session.user.id;
  formDialog({
    title: user ? 'Kullanıcıyı düzenle' : 'Yeni kullanıcı',
    submitText: user ? 'Kaydet' : 'Kullanıcıyı ekle',
    body: /* HTML */ `<label class="field"><span>Ad soyad</span>
        <input name="name" maxlength="120" required value="${esc(user?.name || '')}" /></label>
      <label class="field"><span>Kullanıcı adı</span>
        <input name="username" maxlength="40" required autocapitalize="none" spellcheck="false"
          pattern="[a-z0-9._-]{3,40}" value="${esc(user?.username || '')}" ${user ? 'disabled' : ''} /></label>
      ${user ? '' : '<p class="field-hint">Küçük harf, rakam, nokta, tire veya alt çizgi (örn. ad.soyad).</p>'}
      <label class="field"><span>Rol</span>
        <select name="role" ${self ? 'disabled' : ''}>${roleOptions(user?.role || 'goruntuleyici')}</select></label>
      ${user
        ? `<label class="check-field"><input type="checkbox" name="active" ${user.active ? 'checked' : ''} ${self ? 'disabled' : ''} /> Hesap aktif</label>`
        : passwordFields(false)}
      ${self ? '<p class="field-hint">Kendi rolünüzü ve hesap durumunuzu değiştiremezsiniz.</p>' : ''}`,
    onSubmit: async (values, form) => {
      if (user) {
        const payload = { name: values.name };
        if (!self) {
          payload.role = values.role;
          payload.active = form.active.checked;
        }
        await jsonPost(`/api/users/${user.id}/save`, payload);
        toast('Kullanıcı güncellendi.');
      } else {
        checkRepeat(values);
        await jsonPost('/api/users', {
          name: values.name,
          username: values.username.trim().toLowerCase(),
          role: values.role,
          password: values.new,
        });
        toast('Kullanıcı eklendi.');
      }
      state.access.users = null;
      renderAccess();
    },
  });
}

function resetPasswordDialog(user) {
  formDialog({
    title: `${user.name} · şifre sıfırla`,
    submitText: 'Şifreyi sıfırla',
    body: passwordFields(false),
    onSubmit: async (values) => {
      checkRepeat(values);
      await jsonPost(`/api/users/${user.id}/password`, { password: values.new });
      toast('Şifre sıfırlandı; kullanıcının açık oturumları kapatıldı.');
    },
  });
}

async function loadLog() {
  const a = state.access;
  const params = new URLSearchParams({ limit: LOG_PAGE, offset: a.logOffset });
  if (a.logFilter.user) params.set('user', a.logFilter.user);
  if (a.logFilter.action) params.set('action', a.logFilter.action);
  a.log = await api(`/api/audit?${params}`);
  if (state.route === 'access' && a.tab === 'logs') $('#access-panel').innerHTML = logPanel();
}

function detailText(row) {
  const detail = row.detail || {};
  const parts = Object.entries(detail)
    .filter(([key]) => key !== 'belge_id')
    .map(([key, value]) => {
      const shown = key === 'rol' ? roleLabel(value) : value === true ? 'evet' : value === false ? 'hayır' : value;
      return `${esc(DETAIL_LABELS[key] || key)}: ${esc(shown)}`;
    });
  if (detail.belge_id && row.action !== 'fatura_silme')
    parts.push(`<a href="#document/${esc(detail.belge_id)}">Faturayı aç</a>`);
  return parts.join(' · ') || '—';
}

function logPanel() {
  const a = state.access;
  const { rows, total } = a.log;
  const users = a.users?.users || [];
  const page = Math.floor(a.logOffset / LOG_PAGE) + 1;
  const pages = Math.max(1, Math.ceil(total / LOG_PAGE));
  const userFilter = users.length
    ? `<select id="log-user" class="filter-select" aria-label="Kullanıcıya göre süz"><option value="">Tüm kullanıcılar</option>${users
        .map((u) => `<option value="${esc(u.username)}"${a.logFilter.user === u.username ? ' selected' : ''}>${esc(u.name)} (${esc(u.username)})</option>`)
        .join('')}</select>`
    : `<input id="log-user" class="filter-select" placeholder="Kullanıcı adı" aria-label="Kullanıcı adına göre süz" value="${esc(a.logFilter.user)}" />`;
  const body = rows.length
    ? rows
        .map(
          (r) => /* HTML */ `<tr>
            <td class="nowrap">${dateTime(r.at)}</td>
            <td>${esc(r.username || '—')}</td>
            <td><span class="status-chip ${ACTION_TONE[r.action] || 'info'}">${esc(ACTION_LABELS[r.action] || r.action)}</span></td>
            <td class="log-target">${esc(r.target || '—')}</td>
            <td class="log-detail">${detailText(r)}</td>
          </tr>`,
        )
        .join('')
    : `<tr><td colspan="5" class="log-empty">Bu filtreyle eşleşen kayıt yok.</td></tr>`;
  return ui.GlassCard({
    padded: false,
    className: 'access-card wide',
    attributes: { 'aria-labelledby': 'log-title' },
    content: /* HTML */ `<div class="access-card-head card-title">
        <h3 id="log-title">İşlem kayıtları</h3>
        <span>Kim, ne zaman, hangi işlemi yaptı. Kayıtlar değiştirilemez ve silinemez.</span>
      </div>
      <div class="log-filters">
        ${userFilter}
        <select id="log-action" class="filter-select" aria-label="İşleme göre süz">
          <option value="">Tüm işlemler</option>
          ${Object.entries(ACTION_LABELS)
            .map(([key, label]) => `<option value="${key}"${a.logFilter.action === key ? ' selected' : ''}>${esc(label)}</option>`)
            .join('')}
        </select>
        <span class="result-count">${total} kayıt</span>
      </div>
      <div class="data-table-wrap">
        <table class="data-table log-table">
          <thead><tr><th scope="col">Zaman</th><th scope="col">Kullanıcı</th><th scope="col">İşlem</th><th scope="col">Hedef</th><th scope="col">Ayrıntı</th></tr></thead>
          <tbody>${body}</tbody>
        </table>
      </div>
      ${pages > 1
        ? /* HTML */ `<nav class="pager" aria-label="İşlem kaydı sayfaları">
            <span class="pager-info">${a.logOffset + 1}–${Math.min(a.logOffset + LOG_PAGE, total)} / ${total}</span>
            <div class="pager-buttons">
              <button class="btn btn-light pager-button" data-action="log-page" data-value="-1" ${page === 1 ? 'disabled' : ''}>‹ Önceki</button>
              <button class="btn btn-light pager-button" data-action="log-page" data-value="1" ${page === pages ? 'disabled' : ''}>Sonraki ›</button>
            </div>
          </nav>`
        : ''}`,
  });
}

document.addEventListener('click', (e) => {
  const target = e.target.closest('[data-action]');
  if (!target || state.route !== 'access') return;
  const action = target.dataset.action;
  const a = state.access;
  const find = () => a.users?.users.find((u) => u.id === target.dataset.id);
  if (action === 'access-tab' && a.tab !== target.dataset.value) {
    a.tab = target.dataset.value;
    renderAccess().then(() => $(`#tab-${a.tab}`)?.focus());
  }
  if (action === 'user-new') userDialog();
  if (action === 'user-edit' && find()) userDialog(find());
  if (action === 'user-password' && find()) resetPasswordDialog(find());
  if (action === 'log-page') {
    a.logOffset = Math.max(0, a.logOffset + Number(target.dataset.value) * LOG_PAGE);
    loadLog().catch((error) => toast(error.message));
  }
});

// Sekmeler arasında ok tuşlarıyla geçiş (WAI-ARIA tabs).
document.addEventListener('keydown', (e) => {
  const tab = e.target.closest?.('[role="tab"][data-action="access-tab"]');
  if (!tab || !['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
  const tabs = [...document.querySelectorAll('[data-action="access-tab"]')];
  const next = tabs[(tabs.indexOf(tab) + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length];
  next.click();
});

document.addEventListener('change', (e) => {
  if (state.route !== 'access') return;
  if (e.target.id === 'log-user' || e.target.id === 'log-action') {
    state.access.logFilter[e.target.id === 'log-user' ? 'user' : 'action'] = e.target.value.trim();
    state.access.logOffset = 0;
    loadLog().catch((error) => toast(error.message));
  }
});

boot();
