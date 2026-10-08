// Fetch job: start it, then poll until it finishes.
async function startFetch(btn) {
  btn.disabled = true;
  const r = await fetch('/fetch', {method: 'POST'});
  const j = await r.json();
  if (!j.ok) { alert(j.message); btn.disabled = false; return; }
  poll();
}
async function poll() {
  const el = document.getElementById('fetch-status');
  const r = await fetch('/fetch/status');
  const j = await r.json();
  if (el) {
    el.className = j.state === 'error' ? 'error' : (j.state === 'idle' || j.state === 'done' ? '' : 'running');
    el.textContent = j.messages.length ? j.messages[j.messages.length - 1] : '';
  }
  if (j.state === 'login' || j.state === 'running') { setTimeout(poll, 2000); return; }
  if (j.state === 'done' && j.date) { location.href = '/?d=' + j.date; }
  const btn = document.getElementById('fetch-btn');
  if (btn) btn.disabled = false;
}
document.addEventListener('DOMContentLoaded', () => {
  const el = document.getElementById('fetch-status');
  if (el && (el.dataset.state === 'login' || el.dataset.state === 'running')) poll();
});
