/* 病虫害辅助诊断页交互(CR-025) */
document.addEventListener('DOMContentLoaded', function () {
  const form = document.getElementById('diag-form');
  const resultBox = document.getElementById('diag-result');
  const spinner = document.getElementById('diag-spinner');
  const submitBtn = document.getElementById('diag-submit');
  const tbody = document.getElementById('diag-records');

  async function loadRecords() {
    if (!tbody) return;
    const data = await window.App.fetchJSON('/api/diagnosis/records');
    if (!data.ok) return;
    if (!data.rows || !data.rows.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="empty">暂无记录</td></tr>';
      return;
    }
    tbody.innerHTML = data.rows.map(function (r) {
      const conf = (r[4] === '' || r[4] == null) ? '-' : (Number(r[4]) * 100).toFixed(0) + '%';
      return '<tr><td>' + r[0] + '</td><td>' + window.App.escapeHtml(r[1] || '') +
        '</td><td>' + window.App.escapeHtml(r[2] || '') +
        '</td><td>' + window.App.escapeHtml(r[3] || '') +
        '</td><td>' + conf + '</td><td>' + window.App.escapeHtml(r[5] || '') + '</td></tr>';
    }).join('');
  }

  if (form) {
    form.addEventListener('submit', async function (ev) {
      ev.preventDefault();
      const fd = new FormData(form);
      if (spinner) spinner.hidden = false;
      if (submitBtn) submitBtn.disabled = true;
      resultBox.innerHTML = '<div class="empty">正在诊断,请稍候…</div>';
      const data = await window.App.fetchJSON('/api/diagnosis', { method: 'POST', body: fd });
      if (spinner) spinner.hidden = true;
      if (submitBtn) submitBtn.disabled = false;
      if (data.ok) {
        resultBox.innerHTML = window.App.renderMarkdown(data.markdown);
        window.App.toast('诊断完成,已保存记录', 'success');
        loadRecords();
      } else {
        resultBox.innerHTML = '<div class="alert alert-error">' +
          window.App.escapeHtml(data.error || '诊断失败') + '</div>' +
          (data.markdown ? window.App.renderMarkdown(data.markdown) : '');
      }
    });
  }

  const refreshBtn = document.getElementById('diag-refresh');
  if (refreshBtn) refreshBtn.addEventListener('click', loadRecords);
  loadRecords();
});
