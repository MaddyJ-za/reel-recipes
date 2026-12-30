// Only loaded when Reel Recipes is opened directly, not in the Home Assistant sidebar.
navigator.serviceWorker?.register('/sw.js').catch(() => {});  // needs https

const installed = navigator.standalone || matchMedia('(display-mode: standalone)').matches;
const note = (el, where, text) => {
  const p = document.createElement('p');
  p.className = 'muted';
  p.textContent = text;
  el.insertAdjacentElement(where, p);
};

const add = document.querySelector('form.add');
if (add && navigator.clipboard?.readText) {
  const paste = document.createElement('button');
  paste.type = 'button';
  paste.className = 'quiet';
  paste.textContent = 'Paste';
  paste.onclick = async () => {
    try { add.url.value = await navigator.clipboard.readText(); } catch (e) { return add.url.focus(); }
    if (/instagram\.com\//.test(add.url.value)) add.requestSubmit();
  };
  add.url.after(paste);
}

if (installed) {
  const cart = document.querySelector('a[href*="#reelrecipes="]');
  if (cart) note(cart.parentElement, 'afterend', 'If nothing is added, tap the compass button at the bottom to open the page in Safari, where the script runs.');
  let left = 0;  // an app left in the background shows an old list when it comes back
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) left = Date.now();
    else if (add && !add.url.value && Date.now() - left > 60000) location.reload();
  });
} else if (/iPhone|iPad/.test(navigator.userAgent) && add) {
  note(add, 'afterend', 'To install: tap Share, then Add to Home Screen.');
}
