# Jobnova Auto Apply — Part 3

Chrome Extension + Playwright runner that auto-fills and submits a Lever
job application without triggering bot detection.

**Target:** `https://jobs.lever.co/ekimetrics/d9d64766-3d42-4ba9-94d4-f74cdaf20065`

---

## Why Playwright alone gets blocked

Lever detects headless Playwright via:
- `navigator.webdriver = true` (set by Chrome DevTools Protocol)
- CDP injection traces visible to page-level JS
- Browser fingerprint missing extensions, plugins, realistic screen size

## Why the Chrome Extension approach works

- Extension content scripts run as **native browser JavaScript** — not via CDP
- `--disable-blink-features=AutomationControlled` removes the `webdriver` flag
- `--enable-automation` default arg is suppressed — no automation banner
- Real Chrome fingerprint: extension installed, realistic plugins, correct screen size
- Submit click comes from extension context, indistinguishable from a real user

---

## File structure

```
part3_auto_apply/
├── extension/
│   ├── manifest.json       # Chrome MV3 manifest
│   ├── background.js       # Service worker — status relay
│   ├── content_lever.js    # Form filler content script
│   ├── popup.html          # Extension popup UI
│   ├── popup.js            # Popup logic
│   ├── candidate.json      # ← auto-copied here by runner.py
│   └── resume.pdf          # ← auto-copied here by runner.py
├── runner.py               # Python launcher (Playwright)
├── candidate.json          # Edit this with your real info
├── resume.pdf              # Put your actual resume here
└── requirements.txt
```

---

## Setup

```bash
# 1. Install Python deps
pip install -r requirements.txt
playwright install chromium

# 2. Edit candidate profile
nano candidate.json          # fill in your real name, email, etc.

# 3. Add your resume
cp /path/to/your/resume.pdf ./resume.pdf
```

---

## Run

```bash
# Local (visible browser window)
python runner.py

# Dry run — fills form but does not click Submit
python runner.py --no-submit

# Server/EC2 (headless, requires Chrome 112+)
python runner.py --headless

# Custom job URL
python runner.py --url "https://jobs.lever.co/company/job-id/apply"
```

---

## How the content script works

1. **Waits** for the React form to fully render (MutationObserver)
2. **Loads** `candidate.json` from extension web-accessible resources
3. **Loads** `resume.pdf` from extension web-accessible resources
4. **Fills fields** using the React-safe native setter:
   ```js
   // Standard `input.value = x` doesn't trigger React's synthetic events.
   // We must call the original HTMLInputElement setter directly:
   const nativeSetter = Object.getOwnPropertyDescriptor(
     HTMLInputElement.prototype, 'value'
   ).set;
   nativeSetter.call(input, value);
   input.dispatchEvent(new Event('input',  { bubbles: true }));
   input.dispatchEvent(new Event('change', { bubbles: true }));
   ```
5. **Attaches resume** via DataTransfer API:
   ```js
   const dt = new DataTransfer();
   dt.items.add(resumeFile);
   fileInput.files = dt.files;
   fileInput.dispatchEvent(new Event('change', { bubbles: true }));
   ```
6. **Clicks Submit** — a real browser click from extension context

---

## Server-side (EC2)

Chrome 112+ supports `--headless=new` which allows extensions.

```bash
# Install Chrome on Ubuntu/EC2
wget https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
sudo apt install ./google-chrome-stable_current_amd64.deb

# Run headlessly
python runner.py --headless
```

If `--headless=new` still causes issues, use Xvfb instead:

```bash
sudo apt install xvfb
Xvfb :99 -screen 0 1280x900x24 &
DISPLAY=:99 python runner.py
```

---

## Extending to other ATS

| ATS | New file needed | Key differences |
|---|---|---|
| Greenhouse | `content_greenhouse.js` | Form at `/jobs/apply` · different selectors |
| Workday | `content_workday.js` | Multi-step form · iframe handling |
| Ashby | `content_ashby.js` | Similar to Lever |

Add each ATS as a new entry in `manifest.json` under `content_scripts`.
