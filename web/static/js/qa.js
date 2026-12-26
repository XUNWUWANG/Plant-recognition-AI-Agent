/* 识别 / 问答页交互(CR-025) */
document.addEventListener('DOMContentLoaded', function () {
  const form = document.getElementById('qa-form');
  if (!form) return;
  const resultBox = document.getElementById('qa-result');
  const spinner = document.getElementById('qa-spinner');
  const submitBtn = document.getElementById('qa-submit');
  const feedbackBox = document.getElementById('qa-feedback');
  const copyBtn = document.getElementById('qa-copy');
  const feedbackBtn = document.getElementById('qa-feedback-submit');
  const feedbackMsg = document.getElementById('qa-feedback-msg');
  const imageInput = document.getElementById('qa-image');
  const imageName = document.getElementById('qa-image-name');
  let lastQaId = null;

  if (imageInput) {
    imageInput.addEventListener('change', function () {
      imageName.textContent = imageInput.files && imageInput.files[0]
        ? '已选择:' + imageInput.files[0].name : '';
    });
  }

  form.addEventListener('submit', async function (ev) {
    ev.preventDefault();
    const fd = new FormData(form);
    if (spinner) spinner.hidden = false;
    if (submitBtn) submitBtn.disabled = true;
    resultBox.innerHTML = '<div class="empty">正在处理,请稍候…</div>';
    const data = await window.App.fetchJSON('/api/qa', { method: 'POST', body: fd });
    if (spinner) spinner.hidden = true;
    if (submitBtn) submitBtn.disabled = false;
    if (data.ok) {
      resultBox.innerHTML = window.App.renderMarkdown(data.markdown);
      lastQaId = data.qa_id;
      if (feedbackBox) feedbackBox.hidden = !lastQaId;
      if (feedbackMsg) feedbackMsg.textContent = '';
    } else {
      resultBox.innerHTML = '<div class="alert alert-error">' +
        window.App.escapeHtml(data.error || '请求失败') + '</div>';
      if (feedbackBox) feedbackBox.hidden = true;
    }
  });

  form.addEventListener('reset', function () {
    lastQaId = null;
    if (imageName) imageName.textContent = '';
    if (feedbackBox) feedbackBox.hidden = true;
    resultBox.innerHTML = '<div class="empty">结果将显示在这里</div>';
  });

  if (copyBtn) {
    copyBtn.addEventListener('click', function () {
      const text = (resultBox.innerText || resultBox.textContent || '').trim();
      if (!text) { window.App.toast('暂无可复制的结果', 'error'); return; }
      window.App.copyText(text);
    });
  }

  if (feedbackBtn) {
    feedbackBtn.addEventListener('click', async function () {
      if (!lastQaId) { window.App.toast('请先提问', 'error'); return; }
      const rating = parseInt(document.getElementById('qa-rating').value, 10);
      const comment = document.getElementById('qa-comment').value;
      const data = await window.App.postJSON('/api/feedback', {
        qa_id: lastQaId, rating: rating, comment: comment
      });
      if (data.ok) {
        feedbackMsg.textContent = '反馈已提交,谢谢!';
        feedbackMsg.style.color = 'var(--primary)';
      } else {
        feedbackMsg.textContent = data.error || '提交失败';
        feedbackMsg.style.color = 'var(--danger)';
      }
    });
  }
});
