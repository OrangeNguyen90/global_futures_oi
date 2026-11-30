(function () {
  'use strict';
  const root = document.documentElement;
  const themeButton = document.getElementById('theme-toggle');
  let theme = 'light';
  try { theme = localStorage.getItem('futures-theme') || 'light'; } catch (_) {}
  function applyTheme(value) {
    root.dataset.theme = value;
    if (themeButton) themeButton.setAttribute('aria-pressed', String(value === 'dark'));
    document.dispatchEvent(new Event('futures-theme-change'));
  }
  applyTheme(theme);
  if (themeButton) themeButton.addEventListener('click', function () {
    const next = root.dataset.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('futures-theme', next); } catch (_) {}
    applyTheme(next);
  });
  const toggle = document.getElementById('nav-toggle');
  const nav = document.getElementById('workspace-nav');
  function closeNav() { nav.classList.remove('is-open'); toggle.setAttribute('aria-expanded', 'false'); }
  if (toggle && nav) {
    toggle.addEventListener('click', function () {
      const opened = nav.classList.toggle('is-open');
      toggle.setAttribute('aria-expanded', String(opened));
    });
    document.addEventListener('keydown', event => { if (event.key === 'Escape') closeNav(); });
    document.addEventListener('click', event => { if (!nav.contains(event.target) && !toggle.contains(event.target)) closeNav(); });
  }
  document.querySelectorAll('form[data-busy]').forEach(form => {
    form.addEventListener('submit', function () {
      const button = form.querySelector('button[type=submit]');
      if (button) { button.disabled = true; button.textContent = form.dataset.busy; }
    });
  });
  document.querySelectorAll('form[data-collector]').forEach(form => {
    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      const button = form.querySelector('button[type=submit]');
      const status = document.querySelector('[data-collector-status]');
      button.disabled = true; status.textContent = 'Đang thu thập và kiểm tra dữ liệu…';
      try {
        const response = await fetch(form.action, { method: 'POST', body: new FormData(form), headers: { 'Accept': 'application/json' } });
        if (response.redirected) { status.textContent = 'Phiên đăng nhập đã hết hạn. Đăng nhập lại để tiếp tục.'; return; }
        const data = await response.json();
        if (!response.ok || !data.ok) throw new Error(data.error || 'Không thể đồng bộ dữ liệu.');
        status.textContent = 'Đồng bộ hoàn tất. Đang cập nhật trang…';
        location.reload();
      } catch (error) { status.textContent = 'Đồng bộ chưa hoàn tất: ' + error.message; }
      finally { button.disabled = false; }
    });
  });
  // Keep all existing analytical tables readable on narrow screens.
  document.querySelectorAll('main table').forEach(table => {
    if (table.parentElement.classList.contains('table-wrap') || table.parentElement.style.overflowX) return;
    const wrapper = document.createElement('div'); wrapper.className = 'table-wrap';
    table.before(wrapper); wrapper.appendChild(table);
  });
}());
