import html
import time

_STARTED = time.time()

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>ForgeMend</title>
<style>
:root{--bg:#0b1020;--card:rgba(255,255,255,.06);--line:rgba(255,255,255,.12);--fg:#e8ecf8;--mut:#9aa6c4;--ok:#34d399;--bad:#f87171;--acc:#818cf8}
@media(prefers-color-scheme:light){:root{--bg:#f4f6fc;--card:#fff;--line:#e2e6f0;--fg:#141a2e;--mut:#5b6785}}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:1.5rem;color:var(--fg);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
background:radial-gradient(60rem 30rem at 15% -10%,rgba(129,140,248,.25),transparent),radial-gradient(40rem 25rem at 100% 100%,rgba(52,211,153,.15),transparent),var(--bg)}
main{width:min(36rem,100%);animation:rise .6s cubic-bezier(.2,.8,.2,1) both}
h1{font-size:clamp(1.8rem,5vw,2.4rem);margin:0 0 .25rem;letter-spacing:-.02em;
background:linear-gradient(90deg,var(--acc),var(--ok));-webkit-background-clip:text;background-clip:text;color:transparent}
.sub{color:var(--mut);margin:0 0 1.5rem}
.card{background:var(--card);border:1px solid var(--line);border-radius:1rem;padding:1.1rem 1.25rem;margin-bottom:.85rem;
backdrop-filter:blur(8px);animation:rise .6s cubic-bezier(.2,.8,.2,1) both;transition:transform .2s,border-color .2s}
.card:hover{transform:translateY(-2px);border-color:var(--acc)}
.card:nth-of-type(2){animation-delay:.08s}.card:nth-of-type(3){animation-delay:.16s}
h2{font-size:.78rem;text-transform:uppercase;letter-spacing:.09em;color:var(--mut);margin:0 0 .6rem}
.row{display:flex;justify-content:space-between;align-items:center;gap:1rem;padding:.3rem 0}
.pill{display:inline-flex;align-items:center;gap:.45rem;font-weight:600;font-size:.9rem}
.dot{width:.6rem;height:.6rem;border-radius:50%;background:var(--bad)}.ok .dot{background:var(--ok);animation:pulse 2s infinite}
@keyframes rise{from{opacity:0;transform:translateY(14px)}}
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(52,211,153,.6)}70%{box-shadow:0 0 0 .6rem rgba(52,211,153,0)}100%{box-shadow:0 0 0 0 rgba(52,211,153,0)}}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style></head><body><main>
<h1>ForgeMend</h1><p class="sub">Telegram bot · AI code generation &amp; APK builder</p>
<section class="card"><h2>Service</h2>
<div class="row"><span>Bot</span><span class="pill ok"><i class="dot"></i>online</span></div>
<div class="row"><span>Mode</span><span>__MODE__</span></div>
<div class="row"><span>Uptime</span><span>__UPTIME__</span></div></section>
<section class="card"><h2>AI providers</h2>__PROVIDERS__</section>
<section class="card"><h2>APK builds</h2>
<div class="row"><span>GitHub integration</span><span class="pill __GH_CLASS__"><i class="dot"></i>__GH__</span></div></section>
</main></body></html>"""


def _uptime() -> str:
    s = int(time.time() - _STARTED)
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, _ = divmod(s, 60)
    return f"{d}d {h}h {m}m" if d else f"{h}h {m}m"


def render_status_page(mode: str, providers: list[str], github_ok: bool) -> str:
    if providers:
        prov = "".join(f'<div class="row"><span>{html.escape(p)}</span><span class="pill ok"><i class="dot"></i>ready</span></div>'
                       for p in providers)
    else:
        prov = '<div class="row"><span>No valid API key</span><span class="pill"><i class="dot"></i>not configured</span></div>'
    return (PAGE.replace("__MODE__", html.escape(mode)).replace("__UPTIME__", _uptime())
            .replace("__PROVIDERS__", prov).replace("__GH__", "configured" if github_ok else "not configured")
            .replace("__GH_CLASS__", "ok" if github_ok else ""))
