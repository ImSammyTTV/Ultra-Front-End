"""Steam games downloaded by Ultra Front End itself (Mac), with its own Steam sign-in: no Steam app needed.

The steps are the ones the Steam app takes. Sign in to one of Steam's connection servers (a secure web socket) with the
sign-in token, ask about the game (its parts, called depots, that are for a Mac, their current versions and their keys),
then fetch each part's file list (manifest) and its pieces (chunks) from Steam's download servers. Every piece is checked
against the file list's checksum before it is written, and every path is kept inside the game's folder. The game goes into
Steam's own library folder with an app manifest like the Steam app's, so its progress shows like any Steam download and
the Steam app, if it's ever installed, finds the game already there.

Mac and Windows: the pieces are decrypted with the system's own AES (CommonCrypto on a Mac, CNG on Windows), no extra
package for that."""

import base64
import ctypes
import gzip
import hashlib
import http.client
import io
import json
import lzma
import os
import re
import shutil
import socket
import ssl
import stat
import struct
import threading
import time
import urllib.parse
import urllib.request
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor

MAC = sys.platform == "darwin"
OS = "macos" if MAC else "windows"
T = lambda s, **k: s.format(**k)  # (server.py puts its translator here)
UA = "Valve/Steam HTTP Client 1.0"
PROTO = 0x80000000
EM_MULTI, EM_SERVICE_RESP, EM_SERVICE_CALL, EM_LOGON_RESP, EM_LOGGED_OFF = 1, 147, 151, 751, 757
EM_LOGON, EM_DEPOT_KEY, EM_DEPOT_KEY_RESP, EM_HELLO = 5514, 5438, 5439, 9805
EM_PICS_INFO, EM_PICS_INFO_RESP, EM_PICS_TOKEN, EM_PICS_TOKEN_RESP = 8903, 8904, 8905, 8906
ANON = 0x01A0000000000000  # the anonymous account (tests only)
PROTOCOL = 65580
OS_MAC = (-102) & 0xFFFFFFFF  # "macOS, version not given"
FLAG_EXEC, FLAG_DIR = 32, 64
WORKERS, IN_FLIGHT = 8, 24
DOWNLOADS = {}  # appid -> {state: downloading | error | done, done, total, text}
LOCK = threading.Lock()


class SignedOut(Exception):
    pass


class Refused(ValueError):
    pass


class Stopped(Exception):
    pass  # (the person stopped the download: see stop)


class NoVersion(Refused):  # (the game isn't made for the system asked for)
    pass


# ---------------------------------------------------------------- protobuf, just what these messages need
def varint(n):
    n &= (1 << 64) - 1
    out = bytearray()
    while True:
        b, n = n & 0x7F, n >> 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def read_varint(data, i):
    n = shift = 0
    while True:
        b = data[i]
        i += 1
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            return n, i
        shift += 7
        if shift > 63:
            raise ValueError("varint")


def pb(fields):
    """[(field, value)]: int/bool a varint, str/bytes length-delimited, ("f64", n) fixed 64-bit. None is left out."""
    out = bytearray()
    for f, v in fields:
        if v is None:
            continue
        if isinstance(v, tuple):
            out += varint(f << 3 | 1) + struct.pack("<Q", v[1] & ((1 << 64) - 1))
        elif isinstance(v, (bool, int)):
            out += varint(f << 3) + varint(int(v))
        else:
            v = v.encode() if isinstance(v, str) else v
            out += varint(f << 3 | 2) + varint(len(v)) + v
    return bytes(out)


def pb_read(data):
    """{field: [values]}: varints and fixed numbers as ints, the rest as bytes."""
    out, i, n = {}, 0, len(data)
    while i < n:
        key, i = read_varint(data, i)
        wt = key & 7
        if wt == 0:
            v, i = read_varint(data, i)
        elif wt == 1:
            v, i = struct.unpack_from("<Q", data, i)[0], i + 8
        elif wt == 5:
            v, i = struct.unpack_from("<I", data, i)[0], i + 4
        elif wt == 2:
            ln, i = read_varint(data, i)
            v, i = bytes(data[i:i + ln]), i + ln
        else:
            raise ValueError("protobuf")
        if i > n:
            raise ValueError("protobuf")
        out.setdefault(key >> 3, []).append(v)
    return out


def one(m, f, default=None):
    return m[f][0] if m.get(f) else default


# ---------------------------------------------------------------- Steam's text format (the game's details)
def vdf_text(s):
    root, stack, key = {}, [], None
    cur = root
    for m in re.finditer(r'"((?:\\.|[^"\\])*)"|(\{)|(\})|//[^\n]*|([^\s{}"]+)', s):
        q, op, cl, bare = m.groups()
        if op:
            d = {}
            if key is not None:
                cur[key] = d
            stack.append(cur)
            cur, key = d, None
        elif cl:
            if stack:
                cur = stack.pop()
            key = None
        elif q is not None or bare is not None:
            v = re.sub(r"\\(.)", lambda e: {"n": "\n", "t": "\t"}.get(e.group(1), e.group(1)), q) if q is not None else bare
            if key is None:
                key = v
            else:
                cur[key], key = v, None
    return root


def vdf_dump(d, ind=0):
    t, out = "\t" * ind, []
    for k, v in d.items():
        if isinstance(v, dict):
            out += [f'{t}"{k}"', t + "{", *vdf_dump(v, ind + 1), t + "}"]
        else:
            out.append(f'{t}"{k}"\t\t"{str(v).replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"')
    return out


# ---------------------------------------------------------------- the pieces: decrypt (CommonCrypto), unpack, check
_CC = []


def aes(key, data, iv=None, ecb=False, pad=True):
    if not MAC:
        return aes_win(key, data, iv, ecb, pad)
    if not _CC:
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        lib.CCCrypt.restype = ctypes.c_int32
        lib.CCCrypt.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p,
                                ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        _CC.append(lib)
    out, moved = ctypes.create_string_buffer(len(data) + 32), ctypes.c_size_t(0)
    # decrypt (1), AES (0), options: ECB 2, PKCS7 padding 1
    if _CC[0].CCCrypt(1, 0, (2 if ecb else 0) | (1 if pad else 0), key, len(key), iv, data, len(data), out, len(out), ctypes.byref(moved)):
        raise ValueError("decrypt")
    return out.raw[:moved.value]


_CNG = {}


def aes_win(key, data, iv, ecb, pad):
    """Windows' own AES (bcrypt.dll, CNG): an algorithm handle per mode, made once; a key per call."""
    from ctypes import wintypes
    bc = ctypes.WinDLL("bcrypt")
    mode = "ChainingModeECB" if ecb else "ChainingModeCBC"
    if mode not in _CNG:
        h = ctypes.c_void_p()
        if bc.BCryptOpenAlgorithmProvider(ctypes.byref(h), ctypes.c_wchar_p("AES"), None, 0):
            raise ValueError("decrypt")
        m = ctypes.create_unicode_buffer(mode)
        if bc.BCryptSetProperty(h, ctypes.c_wchar_p("ChainingMode"), m, ctypes.sizeof(m), 0):
            raise ValueError("decrypt")
        _CNG[mode] = h
    k = ctypes.c_void_p()
    if bc.BCryptGenerateSymmetricKey(_CNG[mode], ctypes.byref(k), None, 0, ctypes.c_char_p(key), len(key), 0):
        raise ValueError("decrypt")
    try:
        ivb = ctypes.create_string_buffer(iv, 16) if iv else None
        out, n = ctypes.create_string_buffer(len(data) + 16), wintypes.ULONG(0)
        if bc.BCryptDecrypt(k, ctypes.c_char_p(data), len(data), None, ivb, 16 if ivb else 0, out, len(out), ctypes.byref(n), 1 if pad else 0):
            raise ValueError("decrypt")
        return out.raw[:n.value]
    finally:
        bc.BCryptDestroyKey(k)


def depot_decrypt(key, data):
    """Steam's way: the first block is the IV (itself encrypted, ECB), the rest AES-256-CBC with padding."""
    if len(data) < 32 or len(data) % 16:
        raise ValueError("decrypt")
    return aes(key, data[16:], iv=aes(key, data[:16], ecb=True, pad=False))


def zstd_unpack(data, size):
    try:
        from compression import zstd  # (Python 3.14 and later)
        d = zstd.ZstdDecompressor()
    except ImportError:
        import zstandard
        d = zstandard.ZstdDecompressor().decompressobj()
    out = d.decompress(data)
    if len(out) != size:
        raise ValueError("zstd")
    return out


def unpack_chunk(p, size):
    if p[:3] == b"VZa":  # LZMA: "VZa", 4 bytes, 5 bytes of settings, the data, then crc, size and "zv"
        if len(p) < 22 or p[-2:] != b"zv":
            raise ValueError("vzip")
        return lzma.decompress(p[7:12] + struct.pack("<Q", struct.unpack_from("<I", p, len(p) - 6)[0]) + p[12:-10], format=lzma.FORMAT_ALONE)
    if p[:4] == b"VSZa":  # zstd: "VSZa", 4 bytes, the frame, then a footer
        return zstd_unpack(p[8:], size)
    if p[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(p)) as z:
            return z.read(z.namelist()[0])
    raise ValueError("chunk format")


def chunk_data(key, raw, c):
    data = unpack_chunk(depot_decrypt(key, raw), c["size"])
    if len(data) != c["size"] or hashlib.sha1(data).digest() != c["sha"]:
        raise ValueError("checksum")
    return data


# ---------------------------------------------------------------- web: Steam's lists, its download servers
_SSL = []


def ssl_ctx():
    if not _SSL:
        _SSL.append(ssl.create_default_context())
    return _SSL[0]


def http_json(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20, context=ssl_ctx()) as r:
        return json.loads(r.read())


_LOCAL = threading.local()


def cdn_get(host, path, limit=256 << 20):
    """One file from a download server, over a connection kept per thread."""
    conns = _LOCAL.__dict__.setdefault("c", {})
    for attempt in (0, 1):
        c = conns.get(host) or http.client.HTTPSConnection(host, timeout=30, context=ssl_ctx())
        conns[host] = c
        try:
            c.request("GET", path, headers={"User-Agent": UA})
            r = c.getresponse()
            data = r.read(limit + 1)
            if r.status != 200 or len(data) > limit:
                c.close()
                conns.pop(host, None)
                raise ValueError(f"download server: {r.status}")
            return data
        except (OSError, http.client.HTTPException):
            c.close()
            conns.pop(host, None)
            if attempt:
                raise


def cdn_servers():
    j = http_json("https://api.steampowered.com/IContentServerDirectoryService/GetServersForSteamPipe/v1/?cell_id=0")
    s = [x for x in j.get("response", {}).get("servers", []) if x.get("type") in ("SteamCache", "CDN") and x.get("https_support") in ("mandatory", "optional")
         and not x.get("allowed_app_ids")]
    s.sort(key=lambda x: x.get("weighted_load", 0))
    hosts = list(dict.fromkeys(x.get("vhost") or x.get("host") for x in s if x.get("vhost") or x.get("host")))
    if not hosts:
        raise ConnectionError(T("Steam's download servers didn't answer. Try again in a minute"))
    return hosts[:6]


# ---------------------------------------------------------------- a web socket (just enough for Steam's connection servers)
class WebSocket:
    def __init__(self, host):
        name, port = host.rsplit(":", 1) if ":" in host else (host, "443")
        raw = socket.create_connection((name, int(port)), timeout=20)
        self.s = ssl_ctx().wrap_socket(raw, server_hostname=name)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /cmsocket/ HTTP/1.1\r\nHost: {name}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: {UA}\r\n\r\n").encode())
        self.buf = bytearray()
        while b"\r\n\r\n" not in self.buf:
            more = self.s.recv(4096)
            if not more or len(self.buf) > 65536:
                raise ConnectionError("no answer")
            self.buf += more
        end = self.buf.index(b"\r\n\r\n")
        head, self.buf = bytes(self.buf[:end]), self.buf[end + 4:]
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        if not head.startswith(b"HTTP/1.1 101") or accept not in head:
            raise ConnectionError("not a web socket")

    def take(self, n):
        while len(self.buf) < n:
            more = self.s.recv(max(65536, n - len(self.buf)))
            if not more:
                raise ConnectionError("closed")
            self.buf += more
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def send(self, data, op=2):
        n, mask = len(data), os.urandom(4)
        head = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else bytes([0xFE]) + struct.pack(">H", n) if n < 65536 else bytes([0xFF]) + struct.pack(">Q", n))
        body = (int.from_bytes(data, "big") ^ int.from_bytes((mask * (n // 4 + 1))[:n], "big")).to_bytes(n, "big") if n else b""
        self.s.sendall(head + mask + body)

    def recv(self):
        parts = []
        while True:
            a, b = self.take(2)
            op, n = a & 15, b & 127
            if n == 126:
                n = struct.unpack(">H", self.take(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self.take(8))[0]
            if n > 64 << 20:
                raise ConnectionError("too big")
            mask = self.take(4) if b & 128 else b""
            data = self.take(n)
            if mask:
                data = (int.from_bytes(data, "big") ^ int.from_bytes((mask * (n // 4 + 1))[:n], "big")).to_bytes(n, "big")
            if op == 8:
                raise ConnectionError("closed")
            if op == 9:
                self.send(data, 10)
            elif op != 10:
                parts.append(data)
                if a & 128:
                    return b"".join(parts)

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


# ---------------------------------------------------------------- Steam's connection server
class CM:
    def __init__(self):
        hosts = [s["endpoint"] for s in http_json("https://api.steampowered.com/ISteamDirectory/GetCMListForConnect/v1/?cellid=0&cmtype=websockets")
                 ["response"]["serverlist"] if s.get("type") == "websockets" and s.get("endpoint")]
        for h in hosts[:5]:
            try:
                self.ws = WebSocket(h)
                break
            except OSError:
                continue
        else:
            raise ConnectionError(T("Couldn't reach Steam. Check the internet connection"))
        self.steamid, self.session, self.jobs = 0, 0, 0
        self.send(EM_HELLO, pb([(1, PROTOCOL)]))

    def close(self):
        self.ws.close()

    def send(self, emsg, body, job=0, target=None):
        h = pb([(1, ("f64", self.steamid)), (2, self.session), (10, ("f64", job) if job else None), (12, target)])
        self.ws.send(struct.pack("<II", emsg | PROTO, len(h)) + h + body)

    def messages(self, data):
        emsg, hl = struct.unpack_from("<II", data)
        if not emsg & PROTO:
            return
        emsg &= ~PROTO
        hdr, body = pb_read(data[8:8 + hl]), data[8 + hl:]
        if emsg == EM_MULTI:
            m = pb_read(body)
            payload = one(m, 2, b"")
            if one(m, 1, 0):
                payload = gzip.decompress(payload)
            i = 0
            while i + 4 <= len(payload):
                n = struct.unpack_from("<I", payload, i)[0]
                yield from self.messages(payload[i + 4:i + 4 + n])
                i += 4 + n
        else:
            yield emsg, hdr, body

    def wait(self, want, timeout=40):
        end = time.time() + timeout
        while time.time() < end:
            for emsg, hdr, body in self.messages(self.ws.recv()):
                if emsg == EM_LOGGED_OFF:
                    raise SignedOut()
                if want(emsg, hdr):
                    return hdr, body
        raise TimeoutError("Steam didn't answer")

    def call(self, emsg, body, target=None):
        self.jobs += 1
        job = self.jobs
        self.send(emsg, body, job, target)
        return self.wait(lambda e, h: one(h, 11, 0) == job)

    def logon(self, name="", token="", steamid=0):
        self.steamid = int(steamid) if token else ANON
        f = [(1, PROTOCOL), (3, 0), (6, "english"), (7, OS_MAC)]
        if token:
            f += [(8, True), (50, name), (108, token)]
        self.send(EM_LOGON, pb(f))
        hdr, body = self.wait(lambda e, h: e == EM_LOGON_RESP)
        res = one(pb_read(body), 1, 2)
        if res != 1:
            if token and res in (5, 15, 18, 27, 65, 88, 89):  # wrong token, refused, no account, expired, bad sign-in code...
                raise SignedOut(res)
            raise ConnectionError(T("Steam wouldn't sign in right now (code {n}). Try again later", n=res))
        self.session, self.steamid = one(hdr, 2, 0), one(hdr, 1, self.steamid)

    def app_info(self, appid):
        _, b = self.call(EM_PICS_TOKEN, pb([(2, appid)]))
        tok = 0
        for a in pb_read(b).get(3, []):
            m = pb_read(a)
            if one(m, 1) == appid:
                tok = one(m, 2, 0)
        _, b = self.call(EM_PICS_INFO, pb([(2, pb([(1, appid), (2, tok)])), (3, False), (7, True)]))
        r = pb_read(b)
        for a in r.get(1, []):
            m = pb_read(a)
            if one(m, 1) != appid:
                continue
            buf = one(m, 5, b"")
            if not buf and one(r, 8) and one(m, 4):
                buf = cdn_get(one(r, 8).decode(), f"/appinfo/{appid}/sha/{one(m, 4).hex()}.txt.gz", 64 << 20)
                if buf[:2] == b"\x1f\x8b":
                    buf = gzip.decompress(buf)
            info = vdf_text(buf.rstrip(b"\0").decode("utf-8", "replace")).get("appinfo")
            if isinstance(info, dict):
                return info
        raise Refused(T("Steam has no details for this game"))

    def depot_key(self, depot, appid):
        _, b = self.call(EM_DEPOT_KEY, pb([(1, depot), (2, appid)]))
        r = pb_read(b)
        code = one(r, 1, 2)
        if code not in (1, 15):  # (15: the account's licence doesn't include this part)
            raise ConnectionError(T("Steam's download servers didn't answer. Try again in a minute"))
        return one(r, 3) if code == 1 else None

    def manifest_code(self, appid, depot, gid):
        h, b = self.call(EM_SERVICE_CALL, pb([(1, appid), (2, depot), (3, gid), (4, "public")]), "ContentServerDirectory.GetManifestRequestCode#1")
        if one(h, 13, 1) != 1:
            raise ConnectionError(T("Steam wouldn't hand out this game's file list (code {n})", n=one(h, 13)))
        return one(pb_read(b), 1, 0)


# ---------------------------------------------------------------- the game's parts and file lists
def os_depots(info, lang="english", system=None):
    """The parts an install on this system needs (its own and the ones for every system), with their current versions.
    system: "windows" on a Mac, for a game played through its Windows version."""
    common, out, mac, OS = info.get("common") or {}, [], False, system or globals()["OS"]
    for did, d in (info.get("depots") or {}).items():
        if not did.isdigit() or not isinstance(d, dict):
            continue
        cfg = d.get("config") if isinstance(d.get("config"), dict) else {}
        oslist = [o.strip() for o in str(cfg.get("oslist") or "").split(",") if o.strip()]
        if (oslist and OS not in oslist) or str(cfg.get("language") or "") not in ("", lang) or cfg.get("lowviolence") == "1":
            continue
        if cfg.get("osarch") == "32" or d.get("depotfromapp") or d.get("sharedinstall"):
            continue
        m = (d.get("manifests") or {}).get("public") if isinstance(d.get("manifests"), dict) else None
        gid = m.get("gid") if isinstance(m, dict) else m
        if not isinstance(gid, str) or not gid.isdigit():
            continue
        mac = mac or OS in oslist
        out.append({"depot": int(did), "gid": int(gid), "dlc": str(d.get("dlcappid") or "")})
    systems = str(common.get("oslist") or "")  # (an old game that names no system at all is a Windows one)
    if not out or not (mac or OS in systems or (OS == "windows" and not systems)):
        raise NoVersion(T("This game has no Mac version on Steam") if OS == "macos" else T("This game has no Windows version on Steam"))
    return out


def safe_rel(name):
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or any(p == ".." or "\0" in p for p in parts):
        raise ValueError("a path outside the game's folder")
    return "/".join(parts)


def parse_manifest(raw, key):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        data = z.read(z.namelist()[0])
    i, payload, meta = 0, None, b""
    while i + 8 <= len(data):
        magic, ln = struct.unpack_from("<II", data, i)
        i += 8
        if magic == 0x32C415AB:  # the end
            break
        if magic == 0x71F617D0:
            payload = data[i:i + ln]
        elif magic == 0x1F4812BE:
            meta = data[i:i + ln]
        i += ln
    if payload is None:
        raise ValueError("file list")
    encrypted = bool(one(pb_read(meta), 4, 0))
    files = []
    for fm in pb_read(payload).get(1, []):
        f = pb_read(fm)
        name = one(f, 1, b"")
        if encrypted:
            name = depot_decrypt(key, base64.b64decode(name)).rstrip(b"\0")
        chunks = []
        for cm in f.get(6, []):
            c = pb_read(cm)
            chunks.append({"sha": one(c, 1, b""), "offset": one(c, 3, 0), "size": one(c, 4, 0)})
        files.append({"name": safe_rel(name.decode("utf-8")), "size": one(f, 2, 0), "flags": one(f, 3, 0), "sha": one(f, 5, b""),
                      "link": (one(f, 7, b"") or b"").decode("utf-8", "replace"), "chunks": sorted(chunks, key=lambda c: c["offset"])})
    return files


def launch_entry(info, system=None):
    """The game's own program for this system, from its launch options: {exe, args, cwd} (relative to the game's folder),
    or None. On Windows a 64-bit one first."""
    OS = system or globals()["OS"]
    opts = sorted(((info.get("config") or {}).get("launch") or {}).items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 99)
    arch = lambda o: str((o[1].get("config") or {}).get("osarch") or "") if isinstance(o[1], dict) and isinstance(o[1].get("config"), dict) else ""
    for _, o in sorted(opts, key=lambda kv: arch(kv) == "32"):
        if not isinstance(o, dict) or not o.get("executable"):
            continue
        oslist = str((o.get("config") or {}).get("oslist") or "") if isinstance(o.get("config"), dict) else ""
        if oslist and OS not in oslist:
            continue
        beta = str((o.get("config") or {}).get("betakey") or "") if isinstance(o.get("config"), dict) else ""
        if beta and "public" not in beta.replace(",", " ").split():
            continue  # (an option of a test version, not of the game as released)
        if o.get("type") not in (None, "", "default", "none"):
            continue
        try:
            wd = str(o.get("workingdir") or "")
            return {"exe": safe_rel(o["executable"]), "args": str(o.get("arguments") or ""), "cwd": safe_rel(wd) if wd.strip("./\\") else ""}
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------- one game's download
def friend_states(acc, ids, wait=6.0):
    """Whether each friend is online and what they're playing: {steamid: {state, appid, game}}. Asked of Steam's connection
    server (signed in briefly, without going online: no status is set, so the account doesn't show as online)."""
    cm = CM()
    try:
        cm.logon(acc.get("name") or "", acc["token"], acc["steamid"])
        cm.send(815, pb([(1, 1 | 2 | 16 | 256), *[(2, ("f64", int(i))) for i in ids]]))  # status, name, presence, game
        out, end, want = {}, time.time() + wait, set(map(str, ids))
        cm.ws.s.settimeout(1.5)
        while time.time() < end and not want <= set(out):
            try:
                data = cm.ws.recv()
            except (socket.timeout, TimeoutError):
                if out:
                    break
                continue
            for emsg, _, body in cm.messages(data):
                if emsg != 766:  # (ClientPersonaState)
                    continue
                for fb in pb_read(body).get(2, []):
                    f = pb_read(fb)
                    sid = str(one(f, 1, 0))
                    if sid in want:
                        prev = out.get(sid, {})
                        out[sid] = {"state": one(f, 2, prev.get("state", 0)), "appid": one(f, 3, prev.get("appid", 0)),
                                    "game": (one(f, 55, b"") or b"").decode("utf-8", "replace") or prev.get("game", "")}
        return out
    finally:
        cm.close()


def library(steam_root):
    os.makedirs(os.path.join(steam_root, "steamapps", "common"), exist_ok=True)
    return os.path.join(steam_root, "steamapps")


MACHO = (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce", b"#!")


def make_runnable(root):
    """Programs can run: a Mac game's file list doesn't always mark them, so any Mac program (or script) in the game's
    folder is marked runnable, like the Steam app does."""
    for d, _, names in os.walk(root):
        for n in names:
            p = os.path.join(d, n)
            try:
                if os.path.islink(p) or os.stat(p).st_mode & 0o100:
                    continue
                with open(p, "rb") as f:
                    head = f.read(4)
                if head in MACHO or head[:2] == b"#!" or os.path.basename(d) == "MacOS":
                    os.chmod(p, os.stat(p).st_mode | 0o755)
            except OSError:
                continue


def write_acf(apps, appid, st, tries=20):
    """Windows refuses the swap while another program (Steam, a scan, an antivirus) is reading the file: tried again for a second."""
    path = os.path.join(apps, f"appmanifest_{appid}.acf")
    with open(path + ".part", "w", encoding="utf-8") as f:
        f.write("\n".join(vdf_dump({"AppState": st})) + "\n")
    for attempt in range(tries):
        try:
            return os.replace(path + ".part", path)
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(0.05)


def launch_info(appid, acc, system=None):
    """How a game starts on a system, asked of Steam: {exe, args, cwd} or None (for a game that is here but wasn't
    downloaded by the app)."""
    cm = CM()
    try:
        cm.logon(acc.get("name") or "", acc["token"], acc["steamid"])
        return launch_entry(cm.app_info(appid), system)
    finally:
        cm.close()


def on_disk(root, files):
    """How much of these files is in the game's folder already, in bytes: what each takes up on the disk (a file that
    is still being filled has its full length from the start, and takes up only what has been written)."""
    have = 0
    for f in files:
        if f["flags"] & FLAG_DIR or f.get("link"):
            continue
        try:
            st = os.lstat(os.path.join(root, *f["name"].split("/")))
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode):
            have += min(f["size"], st.st_blocks * 512 if hasattr(st, "st_blocks") else st.st_size)
    return have


def prepare(appid, acc, steam_root, system=None, room=True):
    """Signs in and reads what to download (quick, a few seconds): everything that can be refused is refused here.
    system: "windows" on a Mac, for the game's Windows version. room=False: the space isn't asked for (only the list of files is wanted)."""
    cm = CM()
    try:
        cm.logon(acc.get("name") or "", acc["token"], acc["steamid"]) if acc else cm.logon()
        info = cm.app_info(appid)
        common, config = info.get("common") or {}, info.get("config") or {}
        installdir = safe_rel(str(config.get("installdir") or common.get("name") or appid)).split("/")[0]
        depots = []
        for d in os_depots(info, system=system):
            key = cm.depot_key(d["depot"], appid)
            if not key:
                continue  # (an add-on not owned, or a part the account's licence leaves out, as Steam's own app does)
            d["key"], d["code"] = key, cm.manifest_code(appid, d["depot"], d["gid"])
            depots.append(d)
        if not any(not d["dlc"] for d in depots):
            raise Refused(T("Your Steam account doesn't own this game"))
    finally:
        cm.close()
    servers = cdn_servers()
    files = {}
    for d in depots:
        raw = None
        for host in servers:
            try:
                raw = cdn_get(host, f"/depot/{d['depot']}/manifest/{d['gid']}/5/{d['code']}")
                break
            except (OSError, ValueError, http.client.HTTPException):
                continue
        if raw is None:
            raise ConnectionError(T("Steam's download servers didn't answer. Try again in a minute"))
        for f in parse_manifest(raw, d["key"]):
            files[f["name"]] = {**f, "depot": d["depot"], "key": d["key"]}
    apps = library(steam_root)
    size = sum(f["size"] for f in files.values() if not f["flags"] & FLAG_DIR)
    free = shutil.disk_usage(apps).free
    # a download carrying on after the app was closed: what is already in the game's folder doesn't need room again
    # (half of a 90 GB game was there, 56 GB was free, and the rest was refused for want of 90)
    need = size - on_disk(os.path.join(apps, "common", installdir), files.values())
    if room and need > free:
        raise Refused(T("Not enough space: the game needs {need} GB, there's {free} GB free", need=round(need / 1e9, 1), free=round(free / 1e9, 1)))
    branch = ((info.get("depots") or {}).get("branches") or {}).get("public") or {}
    return {"appid": appid, "name": str(common.get("name") or appid), "installdir": installdir, "apps": apps, "servers": servers,
            "files": [files[k] for k in sorted(files)], "depots": depots, "buildid": str(branch.get("buildid") or "0"),
            "size": size, "launch": launch_entry(info, system), "owner": str(acc.get("steamid") or "0") if acc else "0"}


def pieces_missing(path, f, errors=()):
    """The pieces of a file that still have to be fetched: none for a file that is whole, None for one that isn't
    there at its full length (all of it, from an empty file). A download that was stopped part of the way through a
    file carries on with the pieces it hadn't got to: a 90 GB file that was half there used to be started again."""
    try:
        if os.path.islink(path) or os.path.getsize(path) != f["size"]:
            return None
        missing = []
        with open(path, "rb") as fh:
            for c in f["chunks"]:
                if errors:  # (stopped meanwhile: a file of 90 GB takes minutes to look through)
                    break
                fh.seek(c["offset"])
                if hashlib.sha1(fh.read(c["size"])).digest() != c["sha"]:
                    missing.append(c)
        return missing
    except OSError:
        return None


def stop(appid):
    """Stops a download under way: the pieces being fetched end first (DOWNLOADS[appid]["ended"] is set then). What is on the
    disk stays, and Install carries on from it."""
    with LOCK:
        d = DOWNLOADS.get(appid)
        if d and d["state"] == "downloading" and not d["stop"]:
            d["stop"] = True
            d["errors"].append(Stopped())


def remove(plan):
    """Deletes what a stopped download put on the disk: the files on its own list, the folders that leaves empty and its
    manifest. Anything else in the game's folder (a save, a mod) stays."""
    root = os.path.join(plan["apps"], "common", safe_rel(plan["installdir"]).split("/")[0])
    real_root = os.path.realpath(root)
    names = {os.path.join(root, *f["name"].split("/")): f["flags"] & FLAG_DIR for f in plan["files"]}
    names[os.path.join(root, "steam_appid.txt")] = 0
    dirs, left = {}, 0  # dirs: folder -> whether it really is inside the game's folder (not a link to somewhere else)
    for path, is_dir in names.items():
        d = path if is_dir else os.path.dirname(path)
        while d not in dirs and len(d) >= len(root):
            real = os.path.realpath(d)
            dirs[d] = real == real_root or real.startswith(real_root + os.sep)
            d = os.path.dirname(d)
        if is_dir or not dirs.get(os.path.dirname(path)) or not os.path.lexists(path):
            continue
        try:
            try:
                os.remove(path)
            except PermissionError:  # (marked read-only)
                os.chmod(path, 0o666)
                os.remove(path)
        except OSError:
            left += 1
    if left:  # (its manifest stays, so it can be tried again)
        raise Refused(T("Some files couldn't be deleted. Try again in a minute"))
    for d in sorted((d for d, inside in dirs.items() if inside), key=len, reverse=True):
        if os.path.islink(d) or getattr(os.path, "isjunction", lambda p: False)(d):
            continue  # (a link the person made, such as the game's folder kept on another drive: Windows would take the link away with things still behind it)
        try:
            os.rmdir(d)
        except OSError:
            pass  # (something else is in it)
    path = os.path.join(plan["apps"], f"appmanifest_{plan['appid']}.acf")
    for attempt in range(20):
        try:
            for p in (path + ".part", path):
                if os.path.exists(p):
                    os.remove(p)
            return
        except PermissionError:  # (being read at that moment, see write_acf)
            if attempt == 19:
                raise
            time.sleep(0.05)


def run(plan, on_done=None):
    """Downloads the game (in a thread of its own). DOWNLOADS[appid] says how far it has got."""
    appid, apps = plan["appid"], plan["apps"]
    root = os.path.join(apps, "common", plan["installdir"])
    real_root = os.path.realpath(root)
    st = {"appid": str(appid), "universe": "1", "name": plan["name"], "StateFlags": str(2 | 1024 | 1048576), "installdir": plan["installdir"],
          "LastUpdated": str(int(time.time())), "SizeOnDisk": "0", "buildid": plan["buildid"], "LastOwner": plan["owner"],
          "BytesToDownload": "0", "BytesDownloaded": "0", "AutoUpdateBehavior": "0", "UltraFrontEnd": "1"}
    lock, errors, fds, path_of = threading.Lock(), [], {}, {}
    prog = {"state": "downloading", "done": 0, "total": 0, "text": "", "stop": False, "errors": errors, "ended": threading.Event(), "plan": plan}
    with LOCK:
        DOWNLOADS[appid] = prog
    try:
        os.makedirs(root, exist_ok=True)
        todo, links, have, size = [], [], 0, 0
        for f in plan["files"]:
            path = os.path.join(root, *f["name"].split("/"))
            if f["flags"] & FLAG_DIR:
                os.makedirs(path, exist_ok=True)
            elif f["link"]:
                links.append((f, path))
            else:
                miss = pieces_missing(path, f, errors)
                if errors:
                    raise errors[0]
                if miss is None or miss:
                    todo.append((f, path, miss))
                have += 0 if miss is None else f["size"] - sum(c["size"] for c in miss)
                size += f["size"]
        prog.update(done=have, total=size)  # of the whole game, so a download that carries on says how far it really is
        st.update(BytesToDownload=str(size), BytesDownloaded=str(have))
        write_acf(apps, appid, st)
        sem = threading.BoundedSemaphore(IN_FLIGHT)
        last = [0.0]

        def piece(f, fd, c, n):
            try:
                if errors:
                    return
                err = None
                for attempt in range(8):
                    if errors:
                        return
                    host = plan["servers"][(n + attempt) % len(plan["servers"])]
                    try:
                        data = chunk_data(f["key"], cdn_get(host, f"/depot/{f['depot']}/chunk/{c['sha'].hex()}"), c)
                        break
                    except Exception as e:  # (a busy server, a bad piece: another try, on another server)
                        err = e
                        time.sleep(min(attempt, 4))
                else:
                    raise err
                if hasattr(os, "pwrite"):
                    os.pwrite(fd, data, c["offset"])
                else:  # (Windows: no pwrite, and the file's position is shared by the threads)
                    with open(path_of[fd], "r+b") as fh:
                        fh.seek(c["offset"])
                        fh.write(data)
                with lock:
                    prog["done"] += len(data)
                    if time.time() - last[0] > 2:
                        last[0] = time.time()
                        st["BytesDownloaded"] = str(prog["done"])
                        try:
                            write_acf(apps, appid, st, tries=1)
                        except OSError:  # (only how far it has got: said again in two seconds, never the end of the download)
                            pass
            except Exception as e:
                errors.append(e)
            finally:
                with lock:
                    fds[fd][0] -= 1
                    if not fds[fd][0]:
                        os.close(fd)
                        del fds[fd]
                sem.release()

        with ThreadPoolExecutor(WORKERS) as pool:
            n = 0
            for f, path, miss in todo:
                if errors:
                    break
                os.makedirs(os.path.dirname(path), exist_ok=True)
                rp = os.path.realpath(os.path.dirname(path))
                if rp != real_root and not rp.startswith(real_root + os.sep):
                    raise ValueError("a path outside the game's folder")
                if os.path.islink(path):
                    os.remove(path)
                fresh = miss is None  # (a file that is there at its full length keeps the pieces it has)
                fd = os.open(path, os.O_RDWR | os.O_CREAT | (os.O_TRUNC if fresh else 0) | getattr(os, "O_BINARY", 0), 0o644)
                path_of[fd] = path
                want = f["chunks"] if fresh else miss
                if fresh:
                    os.ftruncate(fd, f["size"])
                if not want:
                    os.close(fd)
                    continue
                with lock:
                    fds[fd] = [len(want)]
                for c in want:
                    sem.acquire()
                    if errors:
                        sem.release()
                        with lock:
                            fds[fd][0] -= 1
                            if not fds[fd][0]:
                                os.close(fd)
                                del fds[fd]
                        continue
                    n += 1
                    pool.submit(piece, f, fd, c, n)
        if errors:
            raise errors[0]
        for f in plan["files"]:  # (all of them: one finished before the app was closed hadn't been marked yet)
            path = os.path.join(root, *f["name"].split("/"))
            if f["flags"] & FLAG_EXEC and not f["flags"] & FLAG_DIR and not f["link"] and os.path.isfile(path):
                os.chmod(path, 0o755)
        if MAC:
            make_runnable(root)
        with open(os.path.join(root, "steam_appid.txt"), "w") as f:  # read by the game's Steam part from the folder it starts in:
            f.write(f"{appid}\n")  # the game runs itself instead of asking the Steam app to start it
        for f, path in links if MAC else []:  # links inside the game's folder only (a Mac app's frameworks use them)
            target = f["link"]
            if os.path.isabs(target) or os.path.normpath(os.path.join(os.path.dirname(f["name"]), target)).startswith(".."):
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if os.path.lexists(path):
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
            os.symlink(target, path)
        st.update(StateFlags="4", BytesDownloaded=str(prog["done"]), BytesToDownload=str(prog["done"]), SizeOnDisk=str(plan["size"]),
                  InstalledDepots={str(d["depot"]): {"manifest": str(d["gid"]), "size": str(sum(x["size"] for x in plan["files"] if x["depot"] == d["depot"]))}
                                   for d in plan["depots"]})
        write_acf(apps, appid, st)
        prog["state"] = "done"
        if on_done:
            on_done(plan)
    except SignedOut:
        prog.update(state="error", text=T("Steam signed you out. Sign in again in Settings \u203a Accounts"))
    except Exception as e:
        if prog["stop"]:  # paused, as Steam writes it, and not one that carries on when the app starts (see resume_steam_downloads)
            st.update(StateFlags=str(2 | 512 | 1024), UltraFrontEnd="0", BytesDownloaded=str(prog["done"]))
            try:
                write_acf(apps, appid, st)
            finally:
                prog.update(state="error", text=T("Stopped. Press Install to carry on"))
            return
        prog.update(state="error", text=(str(e) if isinstance(e, (Refused, ConnectionError)) and str(e) else T("The download stopped. Press Install to carry on")))
        raise
    finally:
        for fd in list(fds):
            try:
                os.close(fd)
            except OSError:
                pass
        prog["ended"].set()
