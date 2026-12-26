/* 通用前端工具(CR-025):fetch 封装、toast、Markdown 简单渲染、通用表单绑定 */
(function () {
  let toastEl = null;
  let toastTimer = null;

  function toast(message, type) {
    if (!toastEl) {
      toastEl = document.createElement('div');
      toastEl.className = 'toast';
      document.body.appendChild(toastEl);
    }
    toastEl.textContent = message;
    toastEl.className = 'toast show' + (type ? ' ' + type : '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toastEl.className = 'toast'; }, 2400);
  }

  async function fetchJSON(url, options) {
    let res;
    try {
      res = await fetch(url, Object.assign({ credentials: 'same-origin' }, options || {}));
    } catch (e) {
      return { ok: false, error: '网络请求失败:' + e.message };
    }
    let data;
    try {
      data = await res.json();
    } catch (e) {
      data = { ok: false, error: '响应解析失败(HTTP ' + res.status + ')' };
    }
    if (data.ok === undefined) data.ok = res.ok;
    if (res.status === 401 && data.ok === false) {
      data.error = data.error || '请先登录';
    }
    return data;
  }

  function postJSON(url, payload) {
    return fetchJSON(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
  }

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function inline(text) {
    return text.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  }

  /* 简单 Markdown 渲染:标题、列表、引用、粗体、换行;先转义防 XSS */
  function renderMarkdown(md) {
    const lines = String(md == null ? '' : md).split(/\r?\n/);
    const out = [];
    let inList = false;
    const closeList = () => { if (inList) { out.push('</ul>'); inList = false; } };
    for (const raw of lines) {
      const line = raw.trimEnd();
      if (/^###\s+/.test(line)) {
        closeList(); out.push('<h3>' + inline(escapeHtml(line.replace(/^###\s+/, ''))) + '</h3>');
      } else if (/^##\s+/.test(line)) {
        closeList(); out.push('<h2>' + inline(escapeHtml(line.replace(/^##\s+/, ''))) + '</h2>');
      } else if (/^\s*[-*]\s+/.test(line)) {
        if (!inList) { out.push('<ul>'); inList = true; }
        out.push('<li>' + inline(escapeHtml(line.replace(/^\s*[-*]\s+/, ''))) + '</li>');
      } else if (/^>\s?/.test(line)) {
        closeList();
        out.push('<blockquote>' + inline(escapeHtml(line.replace(/^>\s?/, ''))) + '</blockquote>');
      } else if (!line.trim()) {
        closeList();
      } else {
        closeList();
        out.push('<p>' + inline(escapeHtml(line)) + '</p>');
      }
    }
    closeList();
    return out.join('\n');
  }

  async function copyText(text, okMsg) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement('textarea');
        ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select();
        try { document.execCommand('copy'); } catch (e) { /* ignore */ }
        document.body.removeChild(ta);
      }
      toast(okMsg || '已复制', 'success');
      return true;
    } catch (e) {
      toast('复制失败,请手动选择文本复制', 'error');
      return false;
    }
  }

  window.App = { toast, fetchJSON, postJSON, escapeHtml, renderMarkdown, copyText };

  document.addEventListener('DOMContentLoaded', function () {
    const logoutBtn = document.getElementById('logout-btn');
    if (logoutBtn) {
      logoutBtn.addEventListener('click', async function () {
        const data = await window.App.fetchJSON('/api/logout', { method: 'POST' });
        window.location.href = (data && data.redirect) || '/login';
      });
    }

    const pwdForm = document.getElementById('password-form');
    if (pwdForm) {
      pwdForm.addEventListener('submit', async function (ev) {
        ev.preventDefault();
        const oldPw = document.getElementById('old-password').value;
        const newPw = document.getElementById('new-password').value;
        const msg = document.getElementById('password-msg');
        const btn = document.getElementById('password-submit');
        if (btn) btn.disabled = true;
        const data = await window.App.postJSON('/api/change-password', {
          old_password: oldPw, new_password: newPw
        });
        if (btn) btn.disabled = false;
        if (data.ok) {
          msg.textContent = '密码已修改,下次登录请使用新密码。';
          msg.style.color = 'var(--primary)';
          pwdForm.reset();
        } else {
          msg.textContent = data.error || '修改失败';
          msg.style.color = 'var(--danger)';
        }
      });
    }

    document.querySelectorAll('.mark-read').forEach(function (btn) {
      btn.addEventListener('click', async function () {
        const id = btn.getAttribute('data-id');
        const data = await window.App.fetchJSON('/api/messages/' + id + '/read', { method: 'POST' });
        if (data.ok) {
          window.location.reload();
        } else {
          window.App.toast(data.error || '操作失败', 'error');
        }
      });
    });
  });
})();
