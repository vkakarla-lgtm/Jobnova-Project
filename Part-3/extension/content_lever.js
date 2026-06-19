/**
 * Lever Form Auto-Filler — content_lever.js
 * ==========================================
 * Runs in "world": "MAIN" so it shares the page's window object.
 * Data is injected by runner.py via add_init_script before navigation:
 *   window.__JOBNOVA_CANDIDATE__  — candidate JSON object
 *   window.__JOBNOVA_RESUME_B64__ — resume PDF as base64 string
 *   window.__JOBNOVA_DRY_RUN__    — boolean, skip submit if true
 *
 * All form interaction happens as native browser JS — no CDP injection,
 * no webdriver flag, indistinguishable from a real user.
 */

(async () => {
  const sleep  = ms  => new Promise(r => setTimeout(r, ms));
  // Random delay between min–max ms to mimic human typing cadence
  const jitter = (min, max) => sleep(min + Math.random() * (max - min));
  const log    = msg => console.log('[Jobnova] ' + msg);

  const c      = window.__JOBNOVA_CANDIDATE__;
  const dryRun = window.__JOBNOVA_DRY_RUN__ === true;

  if (!c) { log('No candidate data — runner.py did not inject __JOBNOVA_CANDIDATE__'); return; }

  // ── React-safe value setter ───────────────────────────────────────────────
  function setVal(el, value) {
    if (!el) return;
    const proto = el.tagName === 'TEXTAREA'
      ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
    setter.call(el, value);
    el.dispatchEvent(new Event('input',  { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    el.dispatchEvent(new Event('blur',   { bubbles: true }));
  }

  function setSelect(name, optionText) {
    const el = document.querySelector('select[name="' + name + '"]');
    if (!el) { log('WARN: select not found: ' + name); return; }
    const lower = optionText.toLowerCase();
    for (const opt of el.options) {
      if (opt.text.toLowerCase().includes(lower)) {
        el.value = opt.value;
        el.dispatchEvent(new Event('change', { bubbles: true }));
        return;
      }
    }
    log('WARN: option "' + optionText + '" not found in ' + name);
  }

  function clickRadio(name, labelText) {
    const lower = labelText.toLowerCase();
    for (const r of document.querySelectorAll('input[type="radio"][name="' + name + '"]')) {
      const lbl = r.closest('label') || document.querySelector('label[for="' + r.id + '"]');
      const txt = (lbl?.innerText || r.parentElement?.innerText || '').toLowerCase();
      if (txt.includes(lower)) { r.click(); return; }
    }
    log('WARN: radio "' + labelText + '" not found');
  }

  function attachResume(b64) {
    const input = document.querySelector('input[name="resume"]');
    if (!input) { log('WARN: resume input not found'); return; }
    try {
      const bytes = atob(b64);
      const arr   = new Uint8Array(bytes.length);
      for (let i = 0; i < bytes.length; i++) arr[i] = bytes.charCodeAt(i);
      const file  = new File([arr], 'resume.pdf', { type: 'application/pdf' });
      const dt    = new DataTransfer();
      dt.items.add(file);
      input.files = dt.files;
      input.dispatchEvent(new Event('change', { bubbles: true }));
      log('Resume attached');
    } catch (e) { log('WARN: resume attach failed: ' + e.message); }
  }

  // ── Wait for form to mount ────────────────────────────────────────────────
  log('Waiting for form…');
  const ready = await new Promise(res => {
    const check = () => {
      if (document.querySelector('input[name="name"]')) { res(true); return; }
      setTimeout(check, 400);
    };
    check();
    setTimeout(() => res(false), 15000);
  });
  if (!ready) { log('ERROR: form not found'); return; }
  await sleep(1200);
  log('Form ready — filling…');

  // ── Resume ────────────────────────────────────────────────────────────────
  if (window.__JOBNOVA_RESUME_B64__) {
    attachResume(window.__JOBNOVA_RESUME_B64__);
    await sleep(2000); // let Lever parse and pre-fill name/email
  }

  // ── Standard fields ───────────────────────────────────────────────────────
  if (c.name)            { await jitter(300,700); setVal(document.querySelector('input[name="name"]'),  c.name);  log('name'); }
  if (c.email)           { await jitter(200,500); setVal(document.querySelector('input[name="email"]'), c.email); log('email'); }
  if (c.phone)           { await jitter(200,500); setVal(document.querySelector('input[name="phone"]'), c.phone); log('phone'); }
  if (c.current_company) { await jitter(200,400); setVal(document.querySelector('input[name="org"]'),   c.current_company); log('org'); }

  // Location autocomplete
  if (c.location) {
    const loc = document.querySelector('input[name="location"]');
    if (loc) {
      loc.focus();
      setVal(loc, c.location);
      await sleep(1500);
      const suggestion = document.querySelector('[class*="suggestion"], [class*="autocomplete"] li, [role="option"]');
      if (suggestion) { suggestion.click(); log('location (autocomplete)'); }
      else { log('location (typed)'); }
    }
  }
  await sleep(300);

  // ── Custom questions ──────────────────────────────────────────────────────
  await jitter(400, 800);
  setSelect('cards[b6702442-fce4-4859-834b-21b1af9eb7cd][field0]', c.notice_period  || 'Available now');
  await jitter(300, 600);
  setSelect('cards[b6702442-fce4-4859-834b-21b1af9eb7cd][field1]', c.start_month    || 'August');
  await jitter(300, 600);
  const sal = document.querySelector('input[name="cards[b6702442-fce4-4859-834b-21b1af9eb7cd][field2]"]');
  if (sal) { setVal(sal, c.salary || 'Open to discussion'); log('salary'); }
  await jitter(300, 600);
  setSelect('cards[b6702442-fce4-4859-834b-21b1af9eb7cd][field3]', c.how_heard      || 'Job board');
  await jitter(500, 900);

  clickRadio('cards[f3baa1a0-3405-4889-afa6-5d14e9c74c10][field0]', c.visa_answer   || 'currently authorized');
  await jitter(300, 700);
  const visaTxt = document.querySelector('textarea[name="cards[f3baa1a0-3405-4889-afa6-5d14e9c74c10][field1]"]');
  if (visaTxt) { setVal(visaTxt, c.visa_text || 'N/A'); log('visa text'); }
  await jitter(300, 600);

  clickRadio('cards[cc52355f-705b-40f9-9160-c9ff7fcbf769][field0]', c.nyc_office      || 'Yes');
  await jitter(300, 600);
  clickRadio('cards[0d244917-086e-4ef9-8cdb-4bff8299a9d1][field0]', c.coding_language || 'Python');
  await jitter(400, 800);

  // ── EEO / diversity ───────────────────────────────────────────────────────
  setSelect('cards[0f3c0629-558b-457d-962d-1f442cacdd51][field0]', c.eeo_gender       || 'Prefer not to say');
  await jitter(200, 500);
  setSelect('cards[0f3c0629-558b-457d-962d-1f442cacdd51][field1]', c.eeo_ethnicity    || 'Prefer not to say');
  await jitter(200, 500);
  setSelect('cards[0f3c0629-558b-457d-962d-1f442cacdd51][field2]', c.eeo_age          || 'Prefer not to say');
  await jitter(200, 500);
  setSelect('cards[0f3c0629-558b-457d-962d-1f442cacdd51][field3]', c.diversity_source  || 'LinkedIn');
  await jitter(400, 800);

  // ── Consent checkbox ──────────────────────────────────────────────────────
  const consent = document.querySelector('input[type="checkbox"][name="consent[marketing]"]');
  if (consent && !consent.checked) { consent.click(); log('consent'); }
  await jitter(500, 1000);

  log('All fields filled.');
  document.documentElement.setAttribute('data-jobnova-status', 'filled');

  if (dryRun) {
    log('DRY RUN — skipping submit.');
    document.documentElement.setAttribute('data-jobnova-status', 'done');
    return;
  }

  // ── Submit ────────────────────────────────────────────────────────────────
  await sleep(2000);
  const btn = (
    document.querySelector('button[type=submit]') ||
    [...document.querySelectorAll('button')].find(b => /submit|apply|send/i.test(b.innerText))
  );
  if (!btn) { log('ERROR: Submit button not found'); return; }
  btn.scrollIntoView({ behavior: 'smooth', block: 'center' });
  await sleep(500);
  btn.click();
  log('Submitted!');
  document.documentElement.setAttribute('data-jobnova-status', 'done');
})();
