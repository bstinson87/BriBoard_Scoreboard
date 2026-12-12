"""
Look and feel of the control panel: one shared stylesheet, a few icons, and
the page templates. Kept apart from server.py (which holds the routes) so the
design can be changed without touching the logic.

Templates are Jinja strings; the context variables each one expects are the
same ones the routes in server.py already pass.
"""

from markupsafe import Markup

BASE_CSS = """
:root{
  --bg:#0d1117; --surface:#151b23; --surface-2:#1c242e; --line:#252e3a;
  --text:#e8edf3; --muted:#8a96a6;
  --accent:#4f9cff; --accent-ink:#06111f; --accent-soft:rgba(79,156,255,.14);
  --ok:#3fb27f; --danger:#e5604f; --danger-soft:rgba(229,96,79,.12); --warn:#e0a63a;
  --radius:14px;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html{background:var(--bg)}
body{margin:0;background:var(--bg);color:var(--text);
  font:16px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  padding:max(20px,env(safe-area-inset-top)) 16px max(40px,env(safe-area-inset-bottom));}
.wrap{max-width:560px;margin:0 auto}
a{color:var(--accent);text-decoration:none}
h1{font-size:24px;line-height:1.2;font-weight:650;margin:0;letter-spacing:-.01em}
h2.sec{font-size:12px;font-weight:600;letter-spacing:.09em;text-transform:uppercase;color:var(--muted);margin:30px 4px 10px}
p{margin:0}
.muted{color:var(--muted)} .small{font-size:13.5px}
.top{margin:6px 0 22px}
.top .eyebrow{font-size:12px;letter-spacing:.09em;text-transform:uppercase;color:var(--muted);margin-bottom:4px}
.back{display:inline-flex;align-items:center;gap:2px;color:var(--muted);font-size:15px;margin:0 0 14px -4px;padding:6px 8px 6px 2px}
.back svg{width:18px;height:18px}
.back:hover{color:var(--text)}
.top .sub{color:var(--muted);margin-top:6px;font-size:15px}

.card{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:16px}
.card + .card{margin-top:12px}
.card h3{font-size:15px;font-weight:600;margin:0 0 12px}

/* now-showing */
.now{display:flex;align-items:center;gap:12px}
.now .dot{width:9px;height:9px;border-radius:50%;background:var(--ok);box-shadow:0 0 0 4px rgba(63,178,127,.16);flex:none}
.now.off .dot{background:var(--muted);box-shadow:0 0 0 4px rgba(138,150,166,.14)}
.now .label{font-size:12px;letter-spacing:.07em;text-transform:uppercase;color:var(--muted)}
.now .value{font-size:18px;font-weight:600}

/* mode tiles */
.tiles{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.tile,.chip,.btn,.row-btn{font:inherit;color:inherit;cursor:pointer}
.tile{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:14px;text-align:left;min-height:68px;
  display:flex;flex-direction:column;justify-content:center;gap:2px;transition:border-color .12s,background .12s}
.tile b{font-size:15px;font-weight:600}
.tile span{font-size:12.5px;color:var(--muted)}
.tile:active{background:var(--surface-2)}
.tile[aria-pressed=true]{border-color:var(--accent);background:var(--accent-soft)}
.tile.danger[aria-pressed=true]{border-color:var(--danger);background:var(--danger-soft)}
.tile.wide{grid-column:1/-1}

/* league chips */
.chips{display:flex;flex-wrap:wrap;gap:8px}
.chip{background:var(--surface);border:1px solid var(--line);border-radius:999px;padding:9px 15px;font-size:14.5px;line-height:1.2;
  transition:background .12s,border-color .12s}
.chip:active{background:var(--surface-2)}
.chip[aria-pressed=true]{background:var(--accent);border-color:var(--accent);color:var(--accent-ink);font-weight:600}
.chip.pending{color:var(--muted);border-style:dashed}
.chip small{display:block;font-size:11px;color:var(--muted);margin-top:1px}

/* list rows */
.list{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);overflow:hidden}
.list > a,.list > form > button,.list > .row{display:flex;align-items:center;gap:14px;width:100%;padding:14px 16px;background:none;border:0;
  color:inherit;text-align:left;font:inherit;cursor:pointer;min-height:58px}
.list > * + *{border-top:1px solid var(--line)}
.list > a:active,.list > form > button:active{background:var(--surface-2)}
.ico{width:36px;height:36px;border-radius:10px;background:var(--surface-2);display:grid;place-items:center;flex:none;color:var(--accent)}
.ico svg{width:19px;height:19px}
.row-main{flex:1;min-width:0}
.row-main b{display:block;font-weight:600;font-size:15.5px}
.row-main span{display:block;color:var(--muted);font-size:13px;margin-top:1px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.chev{width:18px;height:18px;color:var(--muted);flex:none}
.list .active{background:var(--accent-soft)}

/* forms */
label.f{display:block;font-size:13px;color:var(--muted);margin:14px 0 6px}
label.f:first-of-type{margin-top:0}
input[type=text],input[type=password],input[list],select,input[type=file]{width:100%;font:inherit;font-size:16px;color:var(--text);background:var(--surface-2);
  border:1px solid var(--line);border-radius:12px;padding:12px 13px;min-height:46px;appearance:none;-webkit-appearance:none}
select{background-image:linear-gradient(45deg,transparent 50%,var(--muted) 50%),linear-gradient(135deg,var(--muted) 50%,transparent 50%);
  background-position:calc(100% - 19px) 20px,calc(100% - 14px) 20px;background-size:5px 5px;background-repeat:no-repeat;padding-right:34px}
input:focus,select:focus{outline:2px solid var(--accent);outline-offset:1px;border-color:transparent}
input[type=file]{padding:10px;color:var(--muted)}
input[type=file]::file-selector-button{font:inherit;background:var(--surface);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 10px;margin-right:10px}
.check{display:flex;align-items:center;gap:9px;font-size:14px;color:var(--muted);margin-top:12px}
.check input{width:18px;height:18px;accent-color:var(--accent)}
.btn{display:block;width:100%;border:0;border-radius:12px;padding:13px 16px;min-height:48px;font-weight:600;font-size:16px;margin-top:16px;
  background:var(--accent);color:var(--accent-ink);text-align:center}
.btn:active{filter:brightness(.92)}
.btn.secondary{background:var(--surface-2);color:var(--text);border:1px solid var(--line)}
.btn.danger{background:var(--danger-soft);color:var(--danger);border:1px solid rgba(229,96,79,.35)}
.btn.inline{display:inline-block;width:auto;margin:0;min-height:38px;padding:8px 13px;font-size:14px}
.seg{display:flex;background:var(--surface-2);border:1px solid var(--line);border-radius:12px;padding:3px;gap:3px}
.seg label{flex:1;position:relative}
.seg input{position:absolute;opacity:0;inset:0;cursor:pointer}
.seg span{display:block;text-align:center;padding:9px 6px;border-radius:9px;font-size:14.5px;color:var(--muted)}
.seg input:checked + span{background:var(--accent);color:var(--accent-ink);font-weight:600}
.seg input:focus-visible + span{outline:2px solid var(--accent)}
.swatches{display:flex;flex-wrap:wrap;gap:12px}
.swatches label{position:relative;cursor:pointer}
.swatches input{position:absolute;opacity:0;inset:0}
.swatches span{display:block;width:34px;height:34px;border-radius:50%;border:2px solid transparent;box-shadow:inset 0 0 0 2px var(--surface)}
.swatches input:checked + span{border-color:var(--text)}
.swatches input:focus-visible + span{outline:2px solid var(--accent);outline-offset:2px}

/* messages */
.msg{border-radius:12px;padding:12px 14px;margin:0 0 16px;font-size:14.5px;border:1px solid var(--line);background:var(--surface-2)}
.msg.ok{background:rgba(63,178,127,.12);border-color:rgba(63,178,127,.35);color:#9be0c0}
.msg.err{background:var(--danger-soft);border-color:rgba(229,96,79,.35);color:#f3a99f}
.msg.info{background:var(--accent-soft);border-color:rgba(79,156,255,.35);color:#b6d6ff}
.empty{padding:22px 16px;text-align:center;color:var(--muted);font-size:14.5px}
.badge{font-size:12px;color:var(--muted);background:var(--surface-2);border-radius:999px;padding:3px 9px}
.live{display:inline-flex;align-items:center;gap:6px;color:#ff8f82;font-weight:600;font-size:13px}
.live::before{content:"";width:7px;height:7px;border-radius:50%;background:#ff5c4d}

details.card{padding:0}
details.card > summary{list-style:none;display:flex;align-items:center;gap:10px;padding:15px 16px;cursor:pointer;font-weight:600;min-height:54px}
details.card > summary::-webkit-details-marker{display:none}
details.card > summary .badge{margin-left:auto}
details.card > summary::after{content:"";width:8px;height:8px;border-right:2px solid var(--muted);border-bottom:2px solid var(--muted);transform:rotate(45deg);margin:-3px 2px 0 6px;transition:transform .15s}
details.card[open] > summary::after{transform:rotate(-135deg);margin-top:3px}
details.card .body{padding:0 16px 16px}
.pick{display:inline-flex;align-items:center;gap:6px;background:var(--surface-2);border:1px solid var(--line);border-radius:999px;padding:5px 5px 5px 12px;font-size:14px}
.pick button{width:24px;height:24px;border-radius:50%;border:0;background:var(--line);color:var(--text);font-size:15px;line-height:1;cursor:pointer}
.addrow{display:flex;gap:8px;margin-top:12px}
.addrow input{flex:1;min-width:0}
.addrow .btn{width:auto;margin:0;padding:0 18px}

.toast{position:fixed;left:50%;bottom:max(22px,env(safe-area-inset-bottom));transform:translate(-50%,20px);opacity:0;pointer-events:none;
  background:#e8edf3;color:#0d1117;padding:11px 18px;border-radius:999px;font-size:14.5px;font-weight:600;box-shadow:0 8px 30px rgba(0,0,0,.45);transition:.2s;max-width:90vw}
.toast.show{opacity:1;transform:translate(-50%,0)}
.toast.err{background:var(--danger);color:#fff}
@media (min-width:640px){body{padding-top:48px}}
"""

_ICONS = {
    "target": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r=".8" fill="currentColor"/>',
    "edit": '<path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
    "star": '<path d="M12 3.5l2.7 5.6 6.1.9-4.4 4.3 1 6.1-5.4-2.9-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z"/>',
    "wifi": '<path d="M2.5 9a14 14 0 0 1 19 0"/><path d="M5.7 12.4a9.5 9.5 0 0 1 12.6 0"/><path d="M8.9 15.7a5 5 0 0 1 6.2 0"/><circle cx="12" cy="19" r="1" fill="currentColor"/>',
    "update": '<path d="M12 4v11"/><path d="M7.5 10.5L12 15l4.5-4.5"/><path d="M5 19h14"/>',
    "display": '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h.01M11 10h.01M15 10h.01"/>',
    "chev": '<path d="M9 5l7 7-7 7"/>',
    "back": '<path d="M15 5l-7 7 7 7"/>',
}


def icon(name, cls=""):
    return Markup(f'<svg class="{cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
                  f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{_ICONS[name]}</svg>')


def install(app):
    app.jinja_env.globals["BASE_CSS"] = Markup(BASE_CSS)
    app.jinja_env.globals["icon"] = icon


_HEAD = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0d1117">
<title>__TITLE__</title>
<style>{{ BASE_CSS }}</style>
</head>
<body><div class="wrap">
"""
_BACK = """<a class="back" href="/">{{ icon('back') }}Back</a>
"""


def _page(title, body, back=True, extra_script=""):
    html = _HEAD.replace("__TITLE__", title) + (_BACK if back else "") + body + "\n</div>\n" + extra_script + "\n</body>\n</html>\n"
    return html


# ------------------------------------------------------------------ home
PAGE = _page("Scoreboard", """
<header class="top">
  <div class="eyebrow">LED Scoreboard</div>
  <h1>Control</h1>
</header>

<section class="card now {{ 'off' if current == 'off' else '' }}" aria-live="polite">
  <span class="dot"></span>
  <div><div class="label">Now showing</div><div class="value" id="now-label">{{ current_label }}</div></div>
</section>

<h2 class="sec">Modes</h2>
<div class="tiles">
  <button class="tile" data-mode="auto" data-label="Auto" aria-pressed="{{ 'true' if current == 'auto' else 'false' }}"><b>Auto</b><span>Follows the season</span></button>
  <button class="tile" data-mode="favorites" data-label="My teams only" aria-pressed="{{ 'true' if current == 'favorites' else 'false' }}"><b>My teams</b><span>Favorites only</span></button>
  <button class="tile" data-mode="sports" data-label="All sports" aria-pressed="{{ 'true' if current == 'sports' else 'false' }}"><b>All sports</b><span>Every league</span></button>
  {% set fantasy_ok = fantasy_buttons|selectattr("connected")|list %}
  {% if fantasy_ok %}
  <button class="tile" data-mode="fantasy" data-label="Fantasy football" aria-pressed="{{ 'true' if current == 'fantasy' else 'false' }}"><b>Fantasy</b><span>All your leagues</span></button>
  {% endif %}
  <button class="tile danger {{ 'wide' if fantasy_ok else '' }}" data-mode="off" data-label="Off" aria-pressed="{{ 'true' if current == 'off' else 'false' }}"><b>Off</b><span>Blank the display</span></button>
</div>

{% if fantasy_buttons %}
<h2 class="sec">Fantasy leagues</h2>
<div class="chips">
  {% for btn in fantasy_buttons %}
  <button class="chip {{ 'pending' if not btn.connected else '' }}" data-mode="{{ btn.key }}" data-label="{{ btn.label }}" aria-pressed="{{ 'true' if current == btn.key else 'false' }}">
    {{ btn.label }}{% if not btn.connected %}<small>Waiting for Yahoo</small>{% endif %}
  </button>
  {% endfor %}
</div>
{% endif %}

<h2 class="sec">Leagues</h2>
<div class="chips">
  {% for btn in league_buttons %}
  <button class="chip" data-mode="{{ btn.key }}" data-label="{{ btn.label }}" aria-pressed="{{ 'true' if current == btn.key else 'false' }}">{{ btn.label }}</button>
  {% endfor %}
</div>

{% if racing_buttons or rankings_buttons %}
<h2 class="sec">Racing &amp; rankings</h2>
<div class="chips">
  {% for btn in racing_buttons %}
  <button class="chip" data-mode="{{ btn.key }}" data-label="{{ btn.label }}" aria-pressed="{{ 'true' if current == btn.key else 'false' }}">{{ btn.label }}</button>
  {% endfor %}
  {% for btn in rankings_buttons %}
  <button class="chip" data-mode="{{ btn.key }}" data-label="{{ btn.label }}" aria-pressed="{{ 'true' if current == btn.key else 'false' }}">{{ btn.label }}</button>
  {% endfor %}
</div>
{% endif %}

<h2 class="sec">Tools</h2>
<nav class="list">
  <a href="/game"><span class="ico">{{ icon('target') }}</span><span class="row-main"><b>Watch one game</b><span>Live score, clock and situation</span></span>{{ icon('chev', 'chev') }}</a>
  <a href="/custom"><span class="ico">{{ icon('edit') }}</span><span class="row-main"><b>Message or picture</b><span>Put your own content on the board</span></span>{{ icon('chev', 'chev') }}</a>
  <a href="/favorites"><span class="ico">{{ icon('star') }}</span><span class="row-main"><b>Favorite teams</b><span>Used for alerts and My teams</span></span>{{ icon('chev', 'chev') }}</a>
  <a href="/wifi"><span class="ico">{{ icon('wifi') }}</span><span class="row-main"><b>Wi-Fi</b><span>Network settings</span></span>{{ icon('chev', 'chev') }}</a>
  <a href="/setup"><span class="ico">{{ icon('display') }}</span><span class="row-main"><b>Display setup</b><span>Panels, brightness, time zone</span></span>{{ icon('chev', 'chev') }}</a>
  <a href="/update"><span class="ico">{{ icon('update') }}</span><span class="row-main"><b>Software</b><span>Version {{ sw_version }}{% if sw_update %} &middot; update available{% endif %}</span></span>{% if sw_update %}<span class="badge" style="color:var(--accent);background:var(--accent-soft)">New</span>{% endif %}{{ icon('chev', 'chev') }}</a>
</nav>

<div class="toast" id="toast" role="status"></div>
""", back=False, extra_script="""<script>
  var toastTimer;
  function toast(text, isErr) {
    var t = document.getElementById('toast');
    t.textContent = text; t.className = 'toast show' + (isErr ? ' err' : '');
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { t.className = 'toast'; }, 1800);
  }
  document.addEventListener('click', function (e) {
    var btn = e.target.closest('[data-mode]');
    if (!btn) return;
    var mode = btn.dataset.mode;
    fetch('/set_mode', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({mode: mode})})
      .then(function (r) { return r.json(); })
      .then(function (data) {
        // Update in place (no reload) so a cached page can never show the wrong selection.
        document.querySelectorAll('[data-mode]').forEach(function (b) {
          b.setAttribute('aria-pressed', b.dataset.mode === data.mode ? 'true' : 'false');
        });
        var active = document.querySelector('[data-mode="' + data.mode + '"]');
        var label = active ? active.dataset.label : data.mode;
        document.getElementById('now-label').textContent = label;
        document.querySelector('.now').classList.toggle('off', data.mode === 'off');
        toast(data.mode === 'off' ? 'Display off' : 'Showing ' + label);
      })
      .catch(function () { toast("Couldn't reach the scoreboard", true); });
  });
</script>""")


# ------------------------------------------------------------------ message / picture
CUSTOM_PAGE = _page("Message or picture", """
<header class="top">
  <h1>Message or picture</h1>
  <p class="sub">Put your own text or image on the board.</p>
</header>

{% if msg %}<div class="msg err">{{ msg }}</div>{% endif %}
{% if showing %}
<div class="card now" style="margin-bottom:16px">
  <span class="dot"></span>
  <div style="flex:1"><div class="label">On the board</div><div class="value" style="font-size:16px">Your {{ showing }}</div></div>
  <form method="post" action="/custom/stop"><button class="btn inline secondary" type="submit">Stop</button></form>
</div>
{% endif %}

<form class="card" method="post" action="/custom/text">
  <h3>Text message</h3>
  <label class="f" for="text">Message</label>
  <input type="text" id="text" name="text" maxlength="{{ max_len }}" placeholder="Happy Birthday!" value="{{ last_text }}" required autocomplete="off">
  <label class="f">Colour</label>
  <div class="swatches">
    {% for name, hex in colors.items() %}
    <label title="{{ name }}"><input type="radio" name="color" value="{{ hex }}" aria-label="{{ name }}" {{ 'checked' if loop.first else '' }}><span style="background: {{ hex }}"></span></label>
    {% endfor %}
  </div>
  <label class="f">Size</label>
  <div class="seg">
    <label><input type="radio" name="size" value="small"><span>Small</span></label>
    <label><input type="radio" name="size" value="medium" checked><span>Medium</span></label>
    <label><input type="radio" name="size" value="large"><span>Large</span></label>
  </div>
  <label class="f" for="duration">Show for</label>
  <select id="duration" name="duration">{% for label, secs in durations.items() %}<option value="{{ secs or 0 }}">{{ label }}</option>{% endfor %}</select>
  <button class="btn" type="submit">Show on board</button>
  <p class="muted small" style="margin-top:10px">Long messages scroll across. Emoji are drawn in colour if the emoji font is installed.</p>
</form>

<form class="card" method="post" action="/custom/image" enctype="multipart/form-data">
  <h3>Picture</h3>
  <label class="f" for="image">PNG, JPG, GIF (animated works) or WebP, up to 8 MB</label>
  <input type="file" id="image" name="image" accept="image/png,image/jpeg,image/gif,image/webp" required>
  <label class="f" for="fit">How to fit it</label>
  <select id="fit" name="fit">
    <option value="fit" selected>Fit - keep proportions</option>
    <option value="fill">Fill - stretch to the whole board</option>
    <option value="scroll">Scroll - full height, scrolls if wide</option>
  </select>
  <label class="f" for="duration2">Show for</label>
  <select id="duration2" name="duration">{% for label, secs in durations.items() %}<option value="{{ secs or 0 }}">{{ label }}</option>{% endfor %}</select>
  <button class="btn" type="submit">Upload and show</button>
  <p class="muted small" style="margin-top:10px">A picture sized {{ width }}&times;{{ height }} pixels looks sharpest.</p>
</form>
""")


# ------------------------------------------------------------------ favorite teams
FAVORITES_PAGE = _page("Favorite teams", """
<header class="top">
  <h1>Favorite teams</h1>
  <p class="sub">Used for score alerts, highlighting, and the My teams mode. Saved on this board only.</p>
</header>

{% for lg in leagues %}
<details class="card">
  <summary>{{ lg.label }}<span class="badge">{{ lg.current|length }} picked</span></summary>
  <div class="body">
    {% if lg.current %}
    <div class="chips" style="margin-bottom:4px">
      {% for abbr in lg.current %}
      <form method="post" action="/favorites/remove" class="pick">
        <input type="hidden" name="sport" value="{{ lg.sport }}">
        <input type="hidden" name="league" value="{{ lg.league }}">
        <input type="hidden" name="abbreviation" value="{{ abbr }}">
        <span>{{ lg.names.get(abbr, abbr) }}</span>
        <button type="submit" aria-label="Remove {{ lg.names.get(abbr, abbr) }}">&times;</button>
      </form>
      {% endfor %}
    </div>
    {% else %}
    <p class="muted small">None yet.</p>
    {% endif %}
    <form method="post" action="/favorites/add" class="addrow">
      <input type="hidden" name="sport" value="{{ lg.sport }}">
      <input type="hidden" name="league" value="{{ lg.league }}">
      <input list="teams-{{ lg.league }}" name="team_name" placeholder="Add a team..." autocomplete="off" required>
      <datalist id="teams-{{ lg.league }}">{% for abbr, name in lg.choices %}<option value="{{ name }}">{% endfor %}</datalist>
      <button class="btn" type="submit">Add</button>
    </form>
  </div>
</details>
{% endfor %}
""")


# ------------------------------------------------------------------ watch one game
GAME_PAGE = _page("Watch one game", """
<header class="top">
  <h1>Watch one game</h1>
  <p class="sub">Follows a single game in detail and returns to its league when it ends.</p>
</header>

{% if selected %}
<div class="card now" style="margin-bottom:6px">
  <span class="dot"></span>
  <div style="flex:1;min-width:0"><div class="label">Following</div><div class="value" style="font-size:16px">{{ selected.matchup or selected.event_id }}</div></div>
  <form method="post" action="/game/stop"><button class="btn inline secondary" type="submit">Stop</button></form>
</div>
{% endif %}

{% if not games %}
<div class="card empty">No games found right now, or ESPN couldn't be reached. Try again in a moment.</div>
{% endif %}

{% for league, items in grouped %}
<h2 class="sec">{{ league }}</h2>
<div class="list">
  {% for g in items %}
  <form method="post" action="/game/select">
    <input type="hidden" name="sport" value="{{ g.sport }}">
    <input type="hidden" name="league" value="{{ g.league }}">
    <input type="hidden" name="group_id" value="{{ g.group_id or '' }}">
    <input type="hidden" name="event_id" value="{{ g.event_id }}">
    <input type="hidden" name="label" value="{{ g.league_label }}">
    <input type="hidden" name="matchup" value="{{ g.away }} @ {{ g.home }}">
    <input type="hidden" name="mode_key" value="{{ g.mode_key }}">
    <button type="submit" class="{{ 'active' if selected and selected.event_id == g.event_id else '' }}">
      <span class="row-main"><b>{{ g.away }} <span style="display:inline;color:var(--muted);font-weight:400">@</span> {{ g.home }}</b></span>
      {% if g.state == 'in' %}<span class="live">{{ g.status }}</span>{% else %}<span class="muted small">{{ g.status }}</span>{% endif %}
    </button>
  </form>
  {% endfor %}
</div>
{% endfor %}
""")


# ------------------------------------------------------------------ wi-fi
WIFI_PAGE = _page("Wi-Fi", """
<header class="top">
  <h1>Wi-Fi</h1>
</header>

{% if not nm %}
<div class="msg err">This board isn't using NetworkManager, so Wi-Fi can't be managed here.</div>
{% else %}
{% if result and result.message %}<div class="msg {{ 'info' if result.busy else ('ok' if result.ok else 'err') }}">{{ result.message }}</div>{% endif %}
{% if flash %}<div class="msg info">{{ flash }}</div>{% endif %}

<section class="card now">
  <span class="dot"></span>
  <div><div class="label">Connected to</div>
    <div class="value">{% if now %}{{ now.ssid or 'Wired connection' }}{% else %}Not connected{% endif %}</div>
    {% if now %}<div class="muted small">{% if now.signal %}Signal {{ now.signal }}% &middot; {% endif %}{{ now.ip or '' }}</div>{% endif %}
  </div>
</section>

<h2 class="sec">Saved networks</h2>
<div class="list">
  {% for n in saved %}
  <div class="row">
    <span class="row-main"><b>{{ n.name }}</b>{% if n.active %}<span>In use</span>{% endif %}</span>
    <form method="post" action="/wifi/prefer"><input type="hidden" name="name" value="{{ n.name }}"><button class="btn inline secondary">Prefer</button></form>
    {% if not n.active %}
    <form method="post" action="/wifi/forget" onsubmit="return confirm('Forget {{ n.name }}?')"><input type="hidden" name="name" value="{{ n.name }}"><button class="btn inline danger">Forget</button></form>
    {% endif %}
  </div>
  {% else %}
  <div class="empty">None saved yet.</div>
  {% endfor %}
</div>
<p class="muted small" style="margin:8px 4px 0">Prefer = try this network first. If it isn't in range the board uses the next one.</p>

<h2 class="sec">Add a network</h2>
<form class="card" method="post" action="/wifi/add">
  <label class="f" for="ssid">Network</label>
  <select id="ssid" name="ssid" onchange="document.getElementById('other').style.display=this.value==='__other__'?'block':'none'">
    {% for n in nets %}<option value="{{ n.ssid }}">{{ n.ssid }}{% if not n.secure %} (open){% endif %} &ndash; {{ n.signal }}%</option>{% endfor %}
    <option value="__other__">Other or hidden network...</option>
  </select>
  <input type="text" name="other" id="other" placeholder="Network name" style="display:none;margin-top:8px" autocapitalize="none" autocorrect="off">
  <label class="f" for="pw">Password</label>
  <input type="password" name="password" id="pw" autocomplete="off" autocapitalize="none" autocorrect="off">
  <label class="check"><input type="checkbox" onclick="document.getElementById('pw').type=this.checked?'text':'password'"> Show password</label>
  <label class="check"><input type="checkbox" name="hidden" value="1"> Hidden network</label>
  <button class="btn" type="submit">Connect</button>
  <p class="muted small" style="margin-top:12px">Not listed? <a href="/wifi?rescan=1">Scan again</a>. Joining a different network disconnects this page. Reconnect your phone to the same Wi-Fi as the board and open its new address. If it can't join, the board goes back to the previous network.</p>
</form>
{% endif %}
""")


# ------------------------------------------------------------------ software updates
UPDATE_PAGE = _page("Software", """
<header class="top">
  <h1>Software</h1>
  <p class="sub">Version {{ version }}</p>
</header>

<div id="live" class="msg info" style="display:none"></div>
{% if status.state in ('done','rolled_back','failed') and status.time and (now - status.time) < 86400 and status.message %}
<div class="msg {{ 'ok' if status.state == 'done' else 'err' }}" id="last">{{ status.message }}</div>
{% endif %}
{% if not linked %}
<div class="msg err">This board isn't linked to the update source yet. Follow the one-time setup steps in the README, then come back.</div>
{% endif %}

<section class="card">
  {% if st.error %}
    <h3>Couldn't check for updates</h3>
    <p class="muted small">{{ st.error }}</p>
  {% elif st.available %}
    <h3>Version {{ st.latest|replace('v','',1) }} is available</h3>
    {% if st.notes %}<pre class="notes">{{ st.notes }}</pre>{% endif %}
    <form method="post" action="/update/apply" id="applyform"><button class="btn" type="submit">Update now</button></form>
    <p class="muted small" style="margin-top:10px">The display restarts for about a minute. If the new version doesn't start, the board goes back to this one by itself. Your settings aren't touched.</p>
  {% else %}
    <h3>You're up to date</h3>
    <p class="muted small">{% if st.checked_at %}Last checked {{ ago(st.checked_at) }}.{% else %}Not checked yet.{% endif %}</p>
  {% endif %}
  <form method="post" action="/update/check"><button class="btn secondary" type="submit">Check for updates</button></form>
</section>

<h2 class="sec">Options</h2>
<form class="card" method="post" action="/update/settings">
  <label class="check" style="margin-top:0"><input type="checkbox" name="auto" value="1" {{ 'checked' if st.auto else '' }}> Install updates automatically (overnight, 3&ndash;4 AM)</label>
  <label class="f" for="channel" style="margin-top:16px">Release type</label>
  <select id="channel" name="channel">
    <option value="stable" {{ 'selected' if st.channel == 'stable' else '' }}>Stable &ndash; tested releases</option>
    <option value="beta" {{ 'selected' if st.channel == 'beta' else '' }}>Beta &ndash; newest features first</option>
  </select>
  <button class="btn secondary" type="submit">Save</button>
</form>

<style>.notes{white-space:pre-wrap;font:inherit;font-size:14px;color:var(--muted);background:var(--surface-2);border-radius:10px;padding:12px;margin:0 0 4px;max-height:240px;overflow:auto}</style>
""", extra_script="""<script>
  var live = document.getElementById('live');
  var startVersion = {{ version|tojson }};
  function poll() {
    fetch('/update/status', {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (s) {
      if (s.state === 'working' || s.state === 'rolling_back') {
        live.style.display = 'block'; live.textContent = s.message || 'Working...';
        setTimeout(poll, 2000);
      } else if (live.dataset.busy) { location.href = '/update'; }
    }).catch(function () {
      live.style.display = 'block'; live.textContent = 'Restarting the scoreboard... this page will refresh by itself.';
      setTimeout(poll, 3000);
    });
  }
  {% if status.state in ('working','rolling_back') and status.time and (now - status.time) < 1200 %}
  live.dataset.busy = '1'; poll();
  {% endif %}
  var f = document.getElementById('applyform');
  if (f) f.addEventListener('submit', function () { live.dataset.busy = '1'; });
</script>""")


# ------------------------------------------------------------------ first-run / display setup
SETUP_PAGE = _page("Display setup", """
<header class="top">
  {% if first %}<div class="eyebrow">Welcome</div><h1>Set up your scoreboard</h1>
  <p class="sub">Three quick choices. You can change them later from Display setup.</p>
  {% else %}<h1>Display setup</h1>{% endif %}
</header>
{% if msg %}<div class="msg err">{{ msg }}</div>{% endif %}
<form class="card" method="post" action="/setup">
  <label class="f" for="panels">How many LED panels are connected in a row?</label>
  <select id="panels" name="panels">{% for n in range(1, 13) %}<option value="{{ n }}" {{ 'selected' if n == cur.panels else '' }}>{{ n }} panel{{ 's' if n > 1 else '' }}</option>{% endfor %}</select>
  <label class="f">Brightness</label>
  <div class="seg">
    {% for key, label in (('dim','Dim'),('normal','Normal'),('bright','Bright')) %}
    <label><input type="radio" name="brightness" value="{{ key }}" {{ 'checked' if cur.brightness == key else '' }}><span>{{ label }}</span></label>
    {% endfor %}
  </div>
  <label class="f" for="timezone">Time zone (for game times)</label>
  <select id="timezone" name="timezone">{% for tz, label in zones %}<option value="{{ tz }}" {{ 'selected' if tz == cur.timezone else '' }}>{{ label }}</option>{% endfor %}</select>
  <button class="btn" type="submit">{{ 'Finish setup' if first else 'Save' }}</button>
  <p class="muted small" style="margin-top:12px">The scoreboard restarts for about a minute when you save.</p>
</form>
""", back=False)

SETUP_DONE_PAGE = _page("Restarting", """
<header class="top"><h1>Saved</h1><p class="sub" id="s">Restarting the scoreboard...</p></header>
<div class="card"><p class="muted">This page will open the control panel by itself once the board is back (about a minute).</p></div>
""", back=False, extra_script="""<script>
  function wait() {
    fetch('/health', {cache: 'no-store'}).then(function (r) { return r.json(); })
      .then(function () { setTimeout(function () { location.href = '/'; }, 1500); })
      .catch(function () { setTimeout(wait, 2000); });
  }
  setTimeout(wait, 5000);
</script>""")
