"""
Jobnova Auto Apply — Ekimetrics / Lever
========================================
Anti-detection architecture:
  1. Chrome launched with extension — removes webdriver flag at the browser level
  2. add_init_script patches remaining fingerprints BEFORE Cloudflare/Lever JS runs
  3. After page.goto(), Playwright makes ZERO further CDP calls to the page —
     no evaluate(), no wait_for_selector(), no mouse/keyboard events via CDP
  4. The extension content script (native browser JS, MAIN world) fills every
     field and clicks Submit — indistinguishable from a real user
  5. Playwright simply waits via asyncio.sleep(), then closes

Usage:
    python3 runner.py              # submit the application
    python3 runner.py --no-submit  # dry run — fills but does not click Submit
    python3 runner.py --headless   # EC2 / server (Chrome 112+ headless=new)
"""

import argparse
import asyncio
import base64
import json
import shutil
from pathlib import Path

from playwright.async_api import async_playwright

# ── Config ────────────────────────────────────────────────────────────────────

DEFAULT_JOB_URL = (
    "https://jobs.lever.co/ekimetrics/d9d64766-3d42-4ba9-94d4-f74cdaf20065/apply"
)

EXTENSION_DIR  = Path(__file__).parent / "extension"
CANDIDATE_FILE = Path(__file__).parent / "candidate.json"
RESUME_FILE    = Path(__file__).parent / "resume.pdf"
PROFILE_DIR    = Path(__file__).parent / ".chrome_profile"

# ── Anti-bot fingerprint patches ──────────────────────────────────────────────
# Injected via add_init_script — runs before ANY page JS including Cloudflare.
# These are the standard signals that Turnstile / Lever's bot detection checks.

STEALTH_SCRIPT = """
// 1. Remove the webdriver property entirely (undefined ≠ false)
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });

// 2. Remove ChromeDriver / Selenium artifacts
for (const key of Object.keys(window)) {
  if (key.startsWith('cdc_') || key.startsWith('$chrome_asyncScriptInfo')) {
    try { delete window[key]; } catch(e) {}
  }
}

// 3. Restore window.chrome so it looks like a real Chrome install
if (!window.chrome) {
  window.chrome = {
    app: { isInstalled: false, InstallState: {}, RunningState: {} },
    runtime: {
      PlatformOs: { MAC: 'mac', WIN: 'win', ANDROID: 'android', LINUX: 'linux' },
      PlatformArch: { ARM: 'arm', X86_32: 'x86-32', X86_64: 'x86-64' },
      RequestUpdateCheckStatus: { THROTTLED: 'throttled', NO_UPDATE: 'no_update', UPDATE_AVAILABLE: 'update_available' },
      OnInstalledReason: { INSTALL: 'install', UPDATE: 'update', CHROME_UPDATE: 'chrome_update', SHARED_MODULE_UPDATE: 'shared_module_update' },
      OnRestartRequiredReason: { APP_UPDATE: 'app_update', OS_UPDATE: 'os_update', PERIODIC: 'periodic' }
    }
  };
}

// 4. Realistic permissions API (headless Chrome returns 'denied' for notifications)
const origQuery = window.navigator.permissions.query.bind(navigator.permissions);
window.navigator.permissions.query = (params) =>
  params.name === 'notifications'
    ? Promise.resolve({ state: Notification.permission, onchange: null })
    : origQuery(params);

// 5. Spoof plugin list (headless has 0 plugins — dead giveaway)
Object.defineProperty(navigator, 'plugins', {
  get: () => {
    const makePlugin = (name, filename, desc, mimeTypes) => {
      const plugin = Object.create(Plugin.prototype);
      Object.defineProperties(plugin, {
        name:        { value: name, enumerable: true },
        filename:    { value: filename, enumerable: true },
        description: { value: desc, enumerable: true },
        length:      { value: mimeTypes.length, enumerable: true },
      });
      mimeTypes.forEach((mt, i) => {
        const m = Object.create(MimeType.prototype);
        Object.defineProperties(m, {
          type:        { value: mt.type, enumerable: true },
          description: { value: mt.desc, enumerable: true },
          suffixes:    { value: mt.suffixes, enumerable: true },
          enabledPlugin: { value: plugin, enumerable: true },
        });
        plugin[i] = m;
        plugin[mt.type] = m;
      });
      return plugin;
    };
    const plugins = [
      makePlugin('PDF Viewer',    'internal-pdf-viewer',    'Portable Document Format',
        [{ type: 'application/pdf', desc: '', suffixes: 'pdf' },
         { type: 'text/pdf',        desc: '', suffixes: 'pdf' }]),
      makePlugin('Chrome PDF Viewer', 'internal-pdf-viewer', 'Portable Document Format',
        [{ type: 'application/pdf', desc: '', suffixes: 'pdf' }]),
      makePlugin('Chromium PDF Viewer', 'internal-pdf-viewer', 'Portable Document Format',
        [{ type: 'application/pdf', desc: '', suffixes: 'pdf' }]),
      makePlugin('Microsoft Edge PDF Viewer', 'internal-pdf-viewer', 'Portable Document Format',
        [{ type: 'application/pdf', desc: '', suffixes: 'pdf' }]),
      makePlugin('WebKit built-in PDF', 'internal-pdf-viewer', 'Portable Document Format',
        [{ type: 'application/pdf', desc: '', suffixes: 'pdf' }]),
    ];
    const list = Object.create(PluginArray.prototype);
    plugins.forEach((p, i) => { list[i] = p; list[p.name] = p; });
    Object.defineProperty(list, 'length', { value: plugins.length });
    list[Symbol.iterator] = Array.prototype[Symbol.iterator].bind(plugins);
    list.item  = i => plugins[i];
    list.namedItem = n => list[n];
    list.refresh = () => {};
    return list;
  }
});

// 6. Realistic language settings
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });

// 7. Realistic hardware concurrency and memory
Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });
if ('deviceMemory' in navigator)
  Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });
"""


# ── Helpers ───────────────────────────────────────────────────────────────────

def sync_and_load():
    """Copy files to extension dir; return (candidate dict, resume base64)."""
    if CANDIDATE_FILE.exists():
        shutil.copy(CANDIDATE_FILE, EXTENSION_DIR / "candidate.json")
    if RESUME_FILE.exists():
        shutil.copy(RESUME_FILE, EXTENSION_DIR / "resume.pdf")

    candidate  = json.loads(CANDIDATE_FILE.read_text())
    resume_b64 = ""
    if RESUME_FILE.exists():
        resume_b64 = base64.b64encode(RESUME_FILE.read_bytes()).decode()
        print(f"  Resume: {RESUME_FILE.name} ({RESUME_FILE.stat().st_size // 1024} KB)")
    else:
        print("  [WARN] resume.pdf not found — upload will be skipped")
    return candidate, resume_b64


def build_chrome_args(headless: bool, ext_path: str) -> list[str]:
    args = [
        # Load the extension (the only form of automation that looks native)
        f"--disable-extensions-except={ext_path}",
        f"--load-extension={ext_path}",

        # Critical: removes navigator.webdriver at the Blink level
        "--disable-blink-features=AutomationControlled",

        "--disable-infobars",
        "--window-size=1280,900",

        # Realistic audio / media stack (missing in naive headless)
        "--autoplay-policy=user-gesture-required",

        # Prevent "restore session" dialogs from previous profile
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if headless:
        # Chrome 112+ headless supports extensions; old --headless does not
        args += [
            "--headless=new",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
        ]
        print("  Mode: headless=new (EC2/server)")
    else:
        print("  Mode: visible browser window")
    return args


# ── Main ──────────────────────────────────────────────────────────────────────

async def run(job_url: str, headless: bool, dry_run: bool):
    print("\n[Setup] Loading candidate and resume…")
    candidate, resume_b64 = sync_and_load()

    PROFILE_DIR.mkdir(exist_ok=True)
    ext_path     = str(EXTENSION_DIR.resolve())
    profile_path = str(PROFILE_DIR.resolve())

    if dry_run:
        print("\n  DRY RUN — form will be filled but Submit will NOT be clicked")

    print(f"\n[1/3] Launching Chrome with Jobnova extension…")

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=profile_path,
            # Always False here — headless=new is passed via args instead.
            # Playwright's headless=True uses the old headless mode that blocks extensions.
            headless=False,
            args=build_chrome_args(headless, ext_path),
            # Drop --enable-automation: it sets navigator.webdriver and shows the
            # "Chrome is being controlled by automated software" banner
            ignore_default_args=["--enable-automation"],
            viewport={"width": 1280, "height": 900},
        )

        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        # Mirror [Jobnova] content-script logs to stdout
        page.on("console", lambda m: print(f"  {m.text}") if "[Jobnova]" in m.text else None)

        # ── Fingerprint patches + data injection (BEFORE page JS runs) ────────
        # add_init_script registers via Page.addScriptToEvaluateOnNewDocument —
        # it fires before any page or extension scripts, so Cloudflare cannot
        # see the automation artifacts it's looking for.
        await page.add_init_script(STEALTH_SCRIPT)
        await page.add_init_script(f"""
            window.__JOBNOVA_CANDIDATE__  = {json.dumps(candidate)};
            window.__JOBNOVA_RESUME_B64__ = "{resume_b64}";
            window.__JOBNOVA_DRY_RUN__    = {"true" if dry_run else "false"};
        """)

        print(f"\n[2/3] Navigating to apply page…")
        print(f"  {job_url}")
        await page.goto(job_url, wait_until="load", timeout=30_000)

        # ── ZERO CDP after this point ─────────────────────────────────────────
        # The extension content script (MAIN world) handles all field filling
        # and the Submit click — no evaluate(), no click(), no type() from
        # Playwright. We simply wait for the extension to finish.
        #
        # Wait time breakdown:
        #   ~2s  — React mounts the form
        #   ~2s  — resume parse (Lever reads the PDF)
        #   ~5s  — field fills + consent + pre-submit delay
        #   ~30s — Turnstile / submission round-trip
        # Total: 60s is comfortable headroom.

        wait_secs = 30 if dry_run else 60
        print(f"\n[3/3] Extension is filling the form… (waiting {wait_secs}s)")
        print("      (No further Playwright interaction — pure native browser JS)")
        await asyncio.sleep(wait_secs)

        if dry_run:
            print("\n✅ Dry run window open — check the browser to verify all fields.")
            print("   Close the browser or press Ctrl+C when done.")
            # Keep open so user can inspect
            try:
                await asyncio.sleep(120)
            except asyncio.CancelledError:
                pass
        else:
            print("\n   Check the browser for confirmation. Closing in 15s…")
            await asyncio.sleep(15)

        await ctx.close()
        print("Done.")


def parse_args():
    parser = argparse.ArgumentParser(description="Jobnova Auto Apply — Ekimetrics")
    parser.add_argument("--url", default=DEFAULT_JOB_URL)
    parser.add_argument("--headless", action="store_true",
                        help="Server/EC2 mode — Chrome headless=new")
    parser.add_argument("--no-submit", dest="dry_run", action="store_true",
                        help="Fill form but do not click Submit")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    asyncio.run(run(args.url, args.headless, args.dry_run))
