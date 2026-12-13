"""Access keys for development builds.

A dev build (server.DEV_BUILD set by .github/workflows/dev-build.yml) opens only once it has a key: supporters and testers
get one from the Discord bot's /devkey (discord-bot/bot.py), which signs it on the Pi with a private key that never leaves
it. This file only checks keys, against the public half (server.DEV_PUBLIC_KEY), so a copy of the app can't make one.

A key is  UFE1.<payload>.<signature>  (base64url): the payload is JSON {"u": Discord user id, "m": this PC's code,
"e": expiry, unix time}, signed with Ed25519. The PC's code (machine_code) is shown on the key screen and given to
/devkey, so a key works on that one PC only: passed to someone else, it says it's for another PC. The check is the plain reference maths (RFC 8032), so the exe needs nothing new.
"""
import base64
import hashlib
import html
import json
import os
import time
import uuid

# ---------------------------------------------------------------- Ed25519 (verify only, RFC 8032 section 6)
_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _recover_x(y, sign):
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


def _add(a, b):
    A = (a[1] - a[0]) * (b[1] - b[0]) % _P
    B = (a[1] + a[0]) * (b[1] + b[0]) % _P
    C = 2 * a[3] * b[3] * _D % _P
    D = 2 * a[2] * b[2] % _P
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _P, G * H % _P, F * G % _P, E * H % _P)


def _mul(s, point):
    q = (0, 1, 1, 0)
    while s:
        if s & 1:
            q = _add(q, point)
        point = _add(point, point)
        s >>= 1
    return q


def _same(a, b):
    return (a[0] * b[2] - b[0] * a[2]) % _P == 0 and (a[1] * b[2] - b[1] * a[2]) % _P == 0


def _point(raw):
    if len(raw) != 32:
        return None
    y = int.from_bytes(raw, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


_GY = 4 * pow(5, _P - 2, _P) % _P
_GX = _recover_x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)


def verify(public, message, signature):
    """Whether signature (64 bytes) is public's (32 bytes) Ed25519 signature of message."""
    if len(public) != 32 or len(signature) != 64:
        return False
    a, r = _point(public), _point(signature[:32])
    s = int.from_bytes(signature[32:], "little")
    if a is None or r is None or s >= _L:
        return False
    h = int.from_bytes(hashlib.sha512(signature[:32] + public + message).digest(), "little") % _L
    return _same(_mul(s, _G), _add(r, _mul(h, a)))


# ---------------------------------------------------------------- keys
_CODE = []


def machine_code():
    """This PC's code, like 7KQ2-M9XD-4TZA: from Windows' own id for the installation (MachineGuid), hashed so the id
    itself never leaves the PC. The same every time on the same Windows; another PC's is different."""
    if not _CODE:
        ident = ""
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                ident = str(winreg.QueryValueEx(k, "MachineGuid")[0])
        except (ImportError, OSError):
            ident = "node-%x" % uuid.getnode()
        raw = base64.b32encode(hashlib.sha256(b"ufe-devkey:" + ident.strip().lower().encode()).digest()).decode()
        raw = raw.replace("O", "8").replace("I", "9")[:12]  # (no letters that look like 0 and 1)
        _CODE.append("-".join(raw[i:i + 4] for i in range(0, 12, 4)))
    return _CODE[0]


def same_code(a, b):
    tidy = lambda c: "".join(ch for ch in str(c or "").upper() if ch.isalnum())
    return bool(tidy(a)) and tidy(a) == tidy(b)


def _b64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def check(key, public_hex, now=None, code=None):
    """(expiry, "") for a good key for this PC (or for code), or (0, why not) in words."""
    key = "".join((key or "").split())
    parts = key.split(".")
    if len(parts) != 3 or parts[0] != "UFE1":
        return 0, "That isn't an access key. Copy the whole key the bot gave you."
    try:
        payload, signature = _b64(parts[1]), _b64(parts[2])
        info = json.loads(payload)
        expiry = int(info["e"])
    except (ValueError, KeyError, TypeError):
        return 0, "That key is damaged. Copy it again from Discord."
    if not verify(bytes.fromhex(public_hex), payload, signature):
        return 0, "That key isn't valid for this build."
    if not same_code(info.get("m"), code or machine_code()):
        return 0, "That key is for another PC. Keys work on one PC only: type /devkey with this PC's code."
    if expiry < (now or time.time()):
        return 0, "That key has run out. Type /devkey with this PC's code for a new one."
    return expiry, ""


class Keys:
    """The key saved in the data folder (devkey.txt), checked once per change."""

    def __init__(self, folder, public_hex):
        self.path, self.public, self.seen = os.path.join(folder, "devkey.txt"), public_hex, (None, (0, ""))

    def saved(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return ""

    def state(self):
        """(expiry, why not) for the saved key, as check() says."""
        key = self.saved()
        if not key:
            return 0, ""
        if self.seen[0] != key:
            self.seen = (key, check(key, self.public))
        expiry, why = self.seen[1]
        if expiry and expiry < time.time():  # ran out while the app was open
            return 0, "Your key has run out. Type /devkey with this PC's code for a new one."
        return expiry, why

    def ok(self):
        return bool(self.state()[0])

    def save(self, key):
        """Keeps the key if it's good: (True, "") or (False, why not)."""
        key = "".join((key or "").split())
        expiry, why = check(key, self.public)
        if not expiry:
            return False, why
        with open(self.path + ".part", "w", encoding="utf-8") as f:
            f.write(key)
        os.replace(self.path + ".part", self.path)
        self.seen = (key, (expiry, ""))
        return True, ""


def page(build, why=""):
    """The screen a dev build shows instead of the app until it has a key."""
    code = machine_code()
    note = f'<p class="why">{html.escape(why)}</p>' if why else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Ultra Front End dev build</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
html,body{{margin:0;height:100%;background:#0e0e14;color:#f2f2f6;font-family:"Segoe UI",system-ui,sans-serif}}
body{{display:flex;align-items:center;justify-content:center;background:radial-gradient(ellipse at 70% 0%,rgba(245,165,36,.22),transparent 60%),#0e0e14}}
.card{{width:min(560px,90vw);padding:40px 44px;border-radius:24px;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.12);backdrop-filter:blur(20px)}}
.tag{{color:#f5a524;font-weight:600;letter-spacing:.12em;font-size:13px;text-transform:uppercase}}
h1{{margin:10px 0 8px;font-size:32px}}
p{{color:#c9c9d4;line-height:1.5;margin:0 0 18px}}
textarea{{width:100%;box-sizing:border-box;height:92px;padding:14px;border-radius:14px;border:1px solid rgba(255,255,255,.18);background:rgba(0,0,0,.35);color:#fff;font:14px Consolas,monospace;resize:none}}
textarea:focus{{outline:2px solid #f5a524;border-color:transparent}}
button{{margin-top:16px;padding:12px 26px;border:0;border-radius:999px;background:#f5a524;color:#1a1206;font:600 16px "Segoe UI",sans-serif;cursor:pointer}}
button:disabled{{opacity:.6}}
.why{{color:#ff9b8a;margin:14px 0 0}}
.row{{display:flex;gap:12px;align-items:center}}
.alt{{background:rgba(255,255,255,.08);color:#e8e8ee;box-shadow:inset 0 0 0 1px rgba(255,255,255,.18)}}
button:disabled{{opacity:.5}}
.code{{display:flex;align-items:center;gap:12px;margin:0 0 18px;padding:14px 18px;border-radius:14px;background:rgba(245,165,36,.12);border:1px solid rgba(245,165,36,.35)}}
.code b{{font:600 22px Consolas,monospace;letter-spacing:.06em;color:#fff}}
.code span{{color:#c9c9d4;font-size:13px}}
.code button{{margin:0 0 0 auto;padding:8px 16px;font-size:14px}}
a{{color:#f5a524}}
</style></head><body><div class="card">
<div class="tag">Dev build {html.escape(str(build))}</div>
<h1>Enter your access key</h1>
<p>Dev builds are for supporters and testers. In <b>#dev-previews</b> on the
<a href="https://discord.gg/9aNNBU8Sbq" target="_blank" rel="noopener">Discord server</a>, type
<b>/devkey code:{code}</b> and paste the key it gives you here. Each key works on this PC only.
Want access? Become a <a href="https://ko-fi.com/imsammy/tiers" target="_blank" rel="noopener">supporter on Ko-fi</a>.</p>
<div class="code"><div><span>This PC's code</span><br><b id="pc">{code}</b></div><button id="copy">Copy</button></div>
<textarea id="key" placeholder="UFE1...." spellcheck="false" autofocus></textarea>
<div class="row"><button id="go">Unlock</button><button id="back" class="alt">Back to the normal version</button></div>
<div id="why">{note}</div>
</div><script>
const go = document.getElementById("go"), box = document.getElementById("key"), why = document.getElementById("why");
async function unlock() {{
  go.disabled = true;
  try {{
    const r = await fetch("/api/devkey", {{method: "POST", headers: {{"Content-Type": "application/json", "X-Frontend": "1"}},
                                          body: JSON.stringify({{key: box.value}})}});
    const j = await r.json();
    if (j.ok) return location.reload();
    why.innerHTML = "";
    const p = document.createElement("p"); p.className = "why"; p.textContent = j.error || "That didn't work."; why.append(p);
  }} catch (e) {{ why.textContent = "Couldn't reach the app. Try again."; }}
  go.disabled = false;
}}
go.onclick = unlock;
const post = body => fetch("/api/devkey", {{method: "POST", headers: {{"Content-Type": "application/json", "X-Frontend": "1"}}, body: JSON.stringify(body)}}).then(r => r.json());
document.getElementById("back").onclick = async e => {{
  e.target.disabled = true;
  why.innerHTML = "";
  const p = document.createElement("p"); p.className = "why"; why.append(p);
  try {{
    const j = await post({{action: "leave"}});
    p.textContent = j.ok ? "Going back to the normal version. The app closes and opens again on it in a minute or so." : (j.error || "That didn't work.");
    if (j.ok) p.style.color = "#c9c9d4"; else e.target.disabled = false;
  }} catch (err) {{ p.textContent = "Couldn't reach the app. Try again."; e.target.disabled = false; }}
}};
document.getElementById("copy").onclick = e => {{ post({{action: "copy"}}).then(() => e.target.textContent = "Copied"); }};
box.addEventListener("keydown", e => {{ if (e.key === "Enter") {{ e.preventDefault(); unlock(); }} }});
</script></body></html>""".encode("utf-8")
