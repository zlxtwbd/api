# coding=utf-8
"""瓜子360（com.github.catvod.spider.GuaZi）fongmi Python 源。

协议对齐瓜子工程版（3.0.6.5 / GZ0313）：
    每次请求随机 AES-128-CBC key/iv 加密业务 JSON，
    keys = RSA-PKCS1(公钥, {"iv","key"})，外层 token_id 固定留空参与签名；
    设备身份 deviceKey + UTDID 走 /Device/signIn，首次 403 时 signUp；
    响应 data.keys 用内置私钥解出本次 AES key/iv，再解 data.response_key(hex)。

播放链路：
    showOne 需要 resolution + type=play；详情每集存 "清晰度|参数;;清晰度|参数"
    候选串，playerContent 按清晰度从高到低逐个换取直链，校验占位片、拒播、
    后才返回；令牌失效（业务码 301/401/403）时自动续签重试一次。
"""

import base64
import calendar
import hashlib
import hmac
import json
import re
import secrets
import struct
import time
import urllib.parse

import requests

from base.spider import Spider as BaseSpider
from Crypto.Cipher import AES, PKCS1_v1_5
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad, unpad

APP_CODE = "GZ0313"
APP_VERSION_CODE = "2611020"
APP_VERSION_NAME = "3.0.6.5"
APP_PACKAGE_NAME = "com.r1ca08825b.icd90aed87.i27867c88a20261215"
PHONE_MODEL = "oppo-pfgm00"

API_UA = "okhttp/3.12.0"
PLAY_UA = "Lavf/57.83.100"
PLAY_REFERER = "http://WJiZxLXA2.com/"

HOSTS = (
    "https://api.p76mu6jj.com",
    "https://api.rzk2tkr9.com",
    "https://sdapi.cvnfdfgq.com",
    "https://sdapi.jgmewb4n.com",
    "https://sdapi.xp835x6v.com",
    "https://api.nstpsw.com",
    "https://api.bp7kprw.com",
    "https://apinew.uozvr.com",
    "https://api.anctjd.com",
    "https://api.w32z7vtd.com",
    "https://api.umygrx3.com",
    "https://api.rmedphk.com",
    "https://api.6a7nnf7.com",
)
MAX_HOST_ATTEMPTS = 6

PATH_SIGN_IN = "/App/Authentication/Device/signIn"
PATH_SIGN_UP = "/App/Authentication/Device/signUp"
PATH_REFRESH = "/App/Authentication/Authenticator/refresh"
PATH_INDEX = "/App/IndexList/indexList"
PATH_SEARCH = "/App/Index/findMoreVod"
PATH_PLAY_INFO = "/App/IndexPlay/playInfo"
PATH_VURL = "/App/Resource/Vurl/show"
PATH_SHOW_ONE = "/App/Resource/VurlDetail/showOne"

SIGN_SALT = "*&zvdvdvddbfikkkumtmdwqppp?|4Y!s!2br"
PUBLIC_KEY = (
    "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDUM5+/y8sPsWkd1/RQS64X259E"
    "UwxFXFE5HlA65MqrxnPs0JqoSRojSDy5QhwvROlaD6TwRQHKMY2OAZ6SnQeUJsCh"
    "TEFIR9qUkwrs3/MVUMxjsv6JS6Oe/juclyJGTgVmDhB55EafXsD0SQYVj/QXXsxR"
    "6ewR5E2kL52yAAD4yQIDAQAB"
)
PRIVATE_KEY = (
    "MIICdgIBADANBgkqhkiG9w0BAQEFAASCAmAwggJcAgEAAoGAe6hKrWLi1zQmjTT1"
    "ozbE4QdFeJGNxubxld6GrFGximxfMsMB6BpJhpcTouAqywAFppiKetUBBbXwYsYU"
    "1wNr648XVmPmCMCy4rY8vdliFnbMUj086DU6Z+/oXBdWU3/b1G0DN3E9wULRSwcK"
    "ZT3wj/cCI1vsCm3gj2R5SqkA9Y0CAwEAAQKBgAJH+4CxV0/zBVcLiBCHvSANm0l7"
    "HetybTh/j2p0Y1sTXro4ALwAaCTUeqdBjWiLSo9lNwDHFyq8zX90+gNxa7c5EqcW"
    "V9FmlVXr8VhfBzcZo1nXeNdXFT7tQ2yah/odtdcx+vRMSGJd1t/5k5bDd9wAvYdI"
    "DblMAg+wiKKZ5KcdAkEA1cCakEN4NexkF5tHPRrR6XOY/XHfkqXxEhMqmNbB9U34"
    "saTJnLWIHC8IXys6Qmzz30TtzCjuOqKRRy+FMM4TdwJBAJQZFPjsGC+RqcG5UvVM"
    "iMPhnwe/bXEehShK86yJK/g/UiKrO87h3aEu5gcJqBygTq3BBBoH2md3pr/W+hUM"
    "WBsCQQChfhTIrdDinKi6lRxrdBnn0Ohjg2cwuqK5zzU9p/N+S9x7Ck8wUI53DKm8"
    "jUJE8WAG7WLj/oCOWEh+ic6NIwTdAkEAj0X8nhx6AXsgCYRql1klbqtVmL8+95KZ"
    "K7PnLWG/IfjQUy3pPGoSaZ7fdquG8bq8oyf5+dzjE/oTXcByS+6XRQJAP/5ciy1b"
    "L3NhUhsaOVy55MHXnPjdcTX0FaLi+ybXZIfIQ2P4rb19mVq1feMbCXhz+L1rG8oa"
    "t5lYKfpe8k83ZA=="
)

PAGE_SIZE = 30
SEARCH_PAGE_SIZE = 30
CALL_INTERVAL = 0.3
AUTH_CODES = ("301", "401", "403")

CARD_STYLE = {"type": "rect", "ratio": 0.75}
CLASSES = (
    ("hot", "热门"),
    ("1", "电影"),
    ("2", "电视剧"),
    ("4", "动漫"),
    ("3", "综艺"),
    ("64", "短剧"),
    ("74", "漫剧"),
    ("33", "儿童"),
)
AREAS = (
    ("全部", "0"),
    ("大陆", "大陆"),
    ("中国香港", "香港"),
    ("中国台湾", "台湾"),
    ("美国", "美国"),
    ("韩国", "韩国"),
    ("日本", "日本"),
    ("英国", "英国"),
    ("法国", "法国"),
    ("泰国", "泰国"),
    ("印度", "印度"),
    ("其他", "其他"),
)
YEARS = tuple([("全部", "0")] + [(str(y), str(y)) for y in range(2026, 2004, -1)] + [("更早", "2004")])
SORTS = (
    ("最新", "d_id"),
    ("最热", "d_hits"),
    ("推荐", "d_score"),
)
TYPE_NAMES = {tid: name for tid, name in CLASSES}


class _ApiError(RuntimeError):
    def __init__(self, code, path, msg=""):
        self.code = str(code)
        self.path = path
        self.msg = msg
        super().__init__("瓜子 %s 返回 code=%s %s" % (path, self.code, msg))


class _TransportError(RuntimeError):
    pass


def _aes_hex(text, key, iv):
    cipher = AES.new(key.encode("utf-8"), AES.MODE_CBC, iv.encode("utf-8"))
    return cipher.encrypt(pad(text.encode("utf-8"), 16)).hex().upper()


def _aes_open(hex_text, key, iv):
    cipher = AES.new(key.encode("utf-8"), AES.MODE_CBC, iv.encode("utf-8"))
    return unpad(cipher.decrypt(bytes.fromhex(hex_text)), 16).decode("utf-8")


def _load_key(text):
    return RSA.import_key(base64.b64decode("".join(text.split())))


_PUBLIC = _load_key(PUBLIC_KEY)
_PRIVATE = _load_key(PRIVATE_KEY)


def _rsa_seal(text):
    return base64.b64encode(PKCS1_v1_5.new(_PUBLIC).encrypt(text.encode("utf-8"))).decode("ascii")


def _rsa_open(text):
    plain = PKCS1_v1_5.new(_PRIVATE).decrypt(base64.b64decode(text), None)
    if plain is None:
        raise ValueError("RSA 解密失败")
    return plain.decode("utf-8")


def _java_hash(text):
    value = 0
    raw = str(text).encode("utf-16-be", errors="surrogatepass")
    for pos in range(0, len(raw), 2):
        value = (31 * value + int.from_bytes(raw[pos:pos + 2], "big")) & 0xffffffff
    return value


def _utdid_checksum(payload):
    key = b"d6fc3a4a06adbde89223bvefedc24fecde188aaa9161"
    mac = base64.b64encode(hmac.new(key, payload, hashlib.sha1).digest()).decode("ascii")
    return struct.pack(">I", _java_hash(mac))


def _sdk_utdid():
    stamp = int(time.time()) & 0xffffffff
    nanos = time.monotonic_ns() & 0xffffffff
    seed = base64.b64encode(struct.pack(">II", stamp, nanos) + secrets.token_bytes(8)).decode("ascii")
    payload = struct.pack(">I", stamp) + secrets.token_bytes(4) + b"\x03\x00" + struct.pack(">I", _java_hash(seed))
    return base64.b64encode(payload + _utdid_checksum(payload)).decode("ascii")


def _norm(text):
    return re.sub(r"\s+", "", str(text if text is not None else "")).lower()


def _search_match(item, keyword):
    if not keyword:
        return True
    name = _norm(item.get("vod_name"))
    parts = [_norm(x) for x in re.split(r"[,，、/]+", keyword) if _norm(x)]
    return bool(parts) and all(part in name for part in parts)


def _parse_res_rank(res):
    s = str(res or "").lower()
    if "4k" in s or "2160" in s:
        return 2160
    if "2k" in s or "1440" in s:
        return 1440
    m = re.search(r"\d+", s)
    return int(m.group(0)) if m else 0


def _sanitize_title(text):
    return str(text or "").replace("$", "＄").replace("#", "＃").strip()


def _pic(url):
    u = str(url or "").strip()
    if not u or u.lower().startswith(("data:", "javascript:")):
        return ""
    if u.startswith("//"):
        return "https:" + u
    return u


def _encode_play_token(cands):
    data = json.dumps([[r, p] for _, r, p in cands], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _decode_play_token(token):
    text = str(token or "").strip()
    if "|" in text or ";;" in text:
        pairs = []
        for cand in text.split(";;"):
            cand = cand.strip()
            if not cand:
                continue
            if "|" in cand:
                res, param = cand.split("|", 1)
                pairs.append([res.strip(), param.strip()])
            else:
                pairs.append(["", cand])
        return [(str(r), str(p)) for r, p in pairs]
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        arr = json.loads(raw.decode("utf-8"))
        if not isinstance(arr, list):
            raise ValueError("token")
        pairs = []
        for item in arr:
            if isinstance(item, list) and len(item) == 2:
                pairs.append((str(item[0]), str(item[1])))
        return pairs
    except (ValueError, TypeError):
        raise RuntimeError("瓜子播放标识无效") from None


def _cdn_expiry(url):
    m = re.search(r"/[0-9a-fA-F]{32}/(\d{14})/", str(url or ""))
    if not m:
        return "", None
    raw = m.group(1)
    try:
        y, mo, d = int(raw[0:4]), int(raw[4:6]), int(raw[6:8])
        hh, mm, ss = int(raw[8:10]), int(raw[10:12]), int(raw[12:14])
        exp_utc = calendar.timegm((y, mo, d, hh, mm, ss, 0, 0, 0)) - 8 * 3600
        return raw, exp_utc
    except ValueError:
        return raw, None


def _is_expired_cdn_url(url, now=None):
    _, exp_utc = _cdn_expiry(url)
    if exp_utc is None:
        return False
    return exp_utc <= ((time.time() if now is None else now) + 60)


class Spider(BaseSpider):
    def init(self, extend=""):
        if not isinstance(extend, str):
            raise ValueError("Site.ext 必须是 JSON 对象")
        try:
            options = json.loads(extend) if extend else {}
        except json.JSONDecodeError:
            raise ValueError("Site.ext 必须是 JSON 对象") from None
        if not isinstance(options, dict):
            raise ValueError("Site.ext 必须是 JSON 对象")
        self.options = options
        self._token = ""
        self._uid = ""
        self._host_index = 0
        self._last_call = 0.0
        self._session = requests.Session()
        self._device_key = secrets.token_hex(20).upper()
        self._utdid = _sdk_utdid()

    # ---------- 传输 ----------
    def _headers(self, host):
        return {
            "User-Agent": API_UA,
            "code": APP_CODE,
            "lang": "zh_cn",
            "Cache-Control": "no-cache",
            "Content-Type": "application/x-www-form-urlencoded",
            "Version": APP_VERSION_CODE,
            "PackageName": APP_PACKAGE_NAME,
            "Ver": APP_VERSION_NAME,
            "api-ver": APP_VERSION_NAME,
            "Referer": host,
        }

    def _throttle(self):
        wait = CALL_INTERVAL - (time.time() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.time()

    def _send(self, host, path, data, with_token, timeout=15000):
        self._throttle()
        payload = dict(data or {})
        cur_token = self._token if with_token else ""
        if path == PATH_PLAY_INFO:
            payload.update(token=cur_token, token_id=self._uid, mobile_time=str(int(time.time())))

        aes_key = secrets.token_hex(8)
        aes_iv = secrets.token_hex(8)
        request_key = _aes_hex(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), aes_key, aes_iv)
        keys = _rsa_seal(json.dumps({"iv": aes_iv, "key": aes_key}, separators=(",", ":")))
        stamp = str(int(time.time()))
        cur_token_id = ""
        raw = ("token_id=%s,token=%s,phone_type=1,request_key=%s,app_id=1,time=%s,keys=%s%s"
               % (cur_token_id, cur_token, request_key, stamp, keys, SIGN_SALT))
        form = {
            "token": cur_token,
            "token_id": cur_token_id,
            "phone_type": "1",
            "time": stamp,
            "phone_model": PHONE_MODEL,
            "keys": keys,
            "request_key": request_key,
            "signature": hashlib.md5(raw.encode("utf-8")).hexdigest().upper(),
            "app_id": "1",
            "ad_version": "1",
        }
        try:
            resp = self._session.post(
                host + path, data=form, headers=self._headers(host),
                timeout=max(1.0, float(timeout) / 1000.0),
            )
        except requests.RequestException as exc:
            raise _TransportError("瓜子网络错误：%s" % exc) from None
        if resp.status_code != 200:
            raise _TransportError("瓜子网关 HTTP %s %s" % (resp.status_code, path))
        try:
            outer = json.loads(resp.text or "")
        except ValueError as exc:
            raise _TransportError("瓜子响应不是 JSON：%s" % exc) from None
        code = str(outer.get("code", "200"))
        if code != "200":
            raise _ApiError(code, path, str(outer.get("msg") or ""))
        data_obj = outer.get("data")
        if not isinstance(data_obj, dict):
            raise _TransportError("瓜子 %s 响应 data 不是对象" % path)
        enc_resp = str(data_obj.get("response_key") or "").strip()
        if not enc_resp:
            return data_obj

        resp_key, resp_iv = aes_key, aes_iv
        enc_keys = str(data_obj.get("keys") or "").strip()
        if enc_keys:
            try:
                kv = json.loads(_rsa_open(enc_keys))
            except (ValueError, TypeError, KeyError) as exc:
                raise _TransportError("瓜子响应密钥解密失败：%s" % exc) from None
            resp_key = str(kv.get("key") or resp_key)
            resp_iv = str(kv.get("iv") or resp_iv)
        try:
            plain = _aes_open(enc_resp, resp_key, resp_iv)
            return json.loads(plain) if plain.strip() else {}
        except (ValueError, KeyError, TypeError) as exc:
            raise _TransportError("瓜子响应解析失败：%s" % exc) from None

    def _auth(self, path, data):
        start = self._host_index
        last = None
        with_token = path == PATH_REFRESH
        for i in range(min(len(HOSTS), MAX_HOST_ATTEMPTS)):
            idx = (start + i) % len(HOSTS)
            try:
                res = self._send(HOSTS[idx], path, data, with_token)
            except _TransportError as exc:
                last = exc
                continue
            token = str((res or {}).get("token") or "").strip()
            if not token:
                last = RuntimeError("瓜子 %s 未返回 token" % path)
                continue
            uid = str((res or {}).get("app_user_id") or "").strip()
            if not uid:
                raise RuntimeError("瓜子 %s 未返回账号标识" % path)
            self._uid = uid
            self._token = token
            self._host_index = idx
            return
        raise last or RuntimeError("瓜子认证失败：%s" % path)

    def _ensure_token(self, force_reauth=False):
        if self._token and not force_reauth:
            return
        if self._token and force_reauth:
            try:
                self._auth(PATH_REFRESH, {})
                return
            except _ApiError as exc:
                if exc.code not in AUTH_CODES:
                    raise RuntimeError(str(exc)) from None
                self._token = ""
        try:
            self._auth(PATH_SIGN_IN, {"new_key": self._device_key, "old_key": self._utdid})
        except _ApiError as exc:
            if exc.code != "403":
                raise RuntimeError(str(exc)) from None
            try:
                self._auth(PATH_SIGN_UP, {
                    "new_key": self._device_key,
                    "old_key": self._utdid,
                    "phone_type": "1",
                    "code": "",
                })
            except _ApiError as exc2:
                raise RuntimeError(str(exc2)) from None

    def _api(self, path, data):
        reauthed = False
        while True:
            if not self._token:
                self._ensure_token()
            last = None
            retry_auth = False
            start = self._host_index
            for i in range(min(len(HOSTS), MAX_HOST_ATTEMPTS)):
                idx = (start + i) % len(HOSTS)
                try:
                    body = self._send(HOSTS[idx], path, data, True)
                    self._host_index = idx
                    return body
                except _TransportError as exc:
                    last = exc
                    continue
                except _ApiError as exc:
                    if exc.code in AUTH_CODES and not reauthed:
                        reauthed = True
                        self._token = ""
                        self._ensure_token(force_reauth=True)
                        retry_auth = True
                        break
                    raise
            if retry_auth:
                continue
            raise RuntimeError("瓜子 %s 请求失败：%s" % (path, last))

    def _list(self, path, data):
        body = self._api(path, data)
        if not isinstance(body.get("list"), list):
            raise RuntimeError("瓜子 %s 响应缺 list" % path)
        return body

    # ---------- 播放校验 ----------
    @staticmethod
    def _play_params(raw, quality):
        params = {k.strip(): v for k, v in urllib.parse.parse_qsl(
            str(raw or "").lstrip("?").replace("+", "%2B"), keep_blank_values=True) if k.strip()}
        params.pop("_client_ts", None)
        if not params:
            return {}
        legacy_id = params.pop("vod_d_id", "")
        vod_id = (params.get("vod_id") or "").strip() or legacy_id.strip()
        if vod_id:
            params["vod_id"] = vod_id
        if quality and not params.get("resolution"):
            params["resolution"] = quality
        params["type"] = "play"
        return params

    @staticmethod
    def _media_field(data):
        for field in ("url", "play_url", "m3u8_url"):
            value = data.get(field)
            if isinstance(value, str) and value.strip():
                return field
        return ""

    @classmethod
    def _playback_issue(cls, data, now=None):
        if not isinstance(data, dict):
            return "missing"
        playable = str(data.get("pay_playable", "")).strip().lower()
        if playable in ("0", "false"):
            return "denied"
        field = cls._media_field(data)
        url = data[field].strip() if field else ""
        try:
            parts = urllib.parse.urlsplit(url)
            host = (parts.hostname or "").lower().rstrip(".")
            path = urllib.parse.unquote(parts.path).rstrip("/")
            if (host in ("app.wanglaoshi.xn--fiqs8s", "app.wanglaoshi.中国")
                    and path == "/hls/index.m3u8"):
                return "placeholder"
            valid = (parts.scheme in ("http", "https") and bool(host)
                     and parts.port != 0 and not any(ch.isspace() for ch in url))
        except ValueError:
            valid = False
        if (playable not in ("1", "true")
                and str(data.get("state", "")).strip().upper() == "VIP"
                and str(data.get("vip", "")).strip() == "2"
                and str(data.get("isNeedVip", "")).strip() == "2"
                and str(data.get("pay_type", "")).strip() == "1"
                and str(data.get("pay_unlocked", "")).strip() == "0"):
            return "denied"
        if not valid:
            return "missing"
        if (host == "wmvbo.com" or host.endswith(".wmvbo.com")) and _is_expired_cdn_url(url, now):
            return "expired"
        return ""

    # ---------- 解析 ----------
    def _card(self, item):
        continue_count = 0
        raw = item.get("vod_continu")
        if raw not in (None, "", True, False):
            try:
                continue_count = int(raw)
            except (ValueError, TypeError):
                continue_count = 0
        remarks = "电影" if continue_count == 0 else "更新至%s集" % continue_count
        return {
            "vod_id": "%s/%s" % (str(item.get("vod_id") or ""), continue_count),
            "vod_name": str(item.get("vod_name") or "").strip(),
            "vod_pic": _pic(item.get("vod_pic")),
            "vod_remarks": remarks,
            "style": dict(CARD_STYLE),
        }

    def _cards(self, items):
        seen = set()
        cards = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            card = self._card(item)
            if card["vod_id"] in seen:
                continue
            seen.add(card["vod_id"])
            cards.append(card)
        return cards

    def _index(self, tid, pg, sort, area, year):
        real_tid = "0" if str(tid) == "hot" else str(tid)
        if str(tid) == "hot":
            sort = "d_hits"
        return self._list(PATH_INDEX, {
            "tid": real_tid, "page": str(pg), "sort": sort,
            "area": area, "year": year, "pageSize": str(PAGE_SIZE),
        })

    def _detail(self, vod_id):
        vod_id = str(vod_id or "").split("/")[0]
        infos = self._api(PATH_PLAY_INFO, {
            "token_id": self._uid, "vod_id": vod_id,
            "mobile_time": str(int(time.time())), "token": self._token,
        })
        info = infos.get("vodInfo")
        if not isinstance(info, dict) or not info:
            raise RuntimeError("瓜子详情为空：%s" % vod_id)
        vurl = self._api(PATH_VURL, {"vurl_cloud_id": "2", "vod_d_id": vod_id})
        if not isinstance(vurl.get("list"), list):
            raise RuntimeError("瓜子 %s 响应缺 list" % PATH_VURL)
        sources = sorted(vurl["list"], key=lambda x: int((x or {}).get("sort") or 0) if isinstance(x, dict) else 0)

        vod_name = str(info.get("vod_name") or "")
        episodes = []
        for idx, ep in enumerate(sources):
            if not isinstance(ep, dict):
                continue
            cands = []
            skipped_quality = False
            play_map = ep.get("play")
            if isinstance(play_map, dict):
                for res_k, res_v in play_map.items():
                    if not isinstance(res_v, dict):
                        continue
                    if str(res_v.get("show_type", "")).strip() == "2":
                        skipped_quality = True
                        continue
                    p = res_v.get("param")
                    p = p.strip() if isinstance(p, str) else ""
                    if p:
                        cands.append((_parse_res_rank(res_k), str(res_k), p))
            if not cands and not skipped_quality:
                dp = ep.get("default_param")
                dp = dp.strip() if isinstance(dp, str) else ""
                dr = str(ep.get("default_resolution") or "720").strip()
                if dp:
                    cands.append((_parse_res_rank(dr), dr, dp))
            if not cands:
                continue
            cands.sort(key=lambda x: x[0], reverse=True)
            token_str = _encode_play_token(cands)
            ep_title = _sanitize_title(ep.get("title", ""))
            if not ep_title:
                ep_title = _sanitize_title(vod_name) if (len(sources) == 1 and vod_name) else "第%s集" % (idx + 1)
            episodes.append("%s$%s" % (ep_title, token_str))

        synopsis = str(info.get("vod_use_content") or "").replace("\u3000", "\n").strip()
        item = {
            "vod_id": str(info.get("vod_id") or vod_id),
            "vod_name": vod_name.strip(),
            "vod_pic": _pic(info.get("vod_pic")),
            "type_name": TYPE_NAMES.get(str(info.get("t_id") or ""), ""),
            "vod_year": str(info.get("vod_year") or "")[:4],
            "vod_area": str(info.get("vod_area") or ""),
            "vod_actor": str(info.get("vod_actor") or "").replace(",", "、"),
            "vod_director": str(info.get("vod_director") or ""),
            "vod_remarks": str(info.get("new_continue") or ""),
            "vod_content": ("\n".join(["本片暂无在线播放源"] + ([synopsis] if synopsis else []))
                            if not episodes else synopsis),
            "vod_play_from": "瓜子秒播" if episodes else "",
            "vod_play_url": "#".join(episodes),
            "style": dict(CARD_STYLE),
        }
        return item

    # ---------- 入口 ----------
    def homeContent(self, filter):
        result = {"class": [{"type_id": tid, "type_name": name} for tid, name in CLASSES]}
        if filter:
            filters = [{
                "key": "sort", "name": "排序", "init": SORTS[0][1],
                "value": [{"n": n, "v": v} for n, v in SORTS],
            }, {
                "key": "area", "name": "地区", "init": "0",
                "value": [{"n": n, "v": v} for n, v in AREAS],
            }, {
                "key": "year", "name": "年份", "init": "0",
                "value": [{"n": n, "v": v} for n, v in YEARS],
            }]
            result["filters"] = {tid: filters for tid, _ in CLASSES}
        return result

    def homeVideoContent(self):
        body = self._index("hot", 1, "d_hits", "0", "0")
        return {"list": self._cards(body.get("list"))}

    def categoryContent(self, tid, pg, filter, extend):
        extend = extend or {}
        body = self._index(
            tid, pg,
            str(extend.get("sort") or "d_id"),
            str(extend.get("area") or "0"),
            str(extend.get("year") or "0"),
        )
        total = int(body.get("total") or 0)
        return {
            "list": self._cards(body.get("list")),
            "page": int(pg),
            "pagecount": ((total + PAGE_SIZE - 1) // PAGE_SIZE) if total else int(pg),
            "limit": PAGE_SIZE,
            "total": total,
        }

    def searchContent(self, key, quick, pg="1"):
        page = int(pg or "1")
        keyword = str(key or "").strip()
        body = self._list(PATH_SEARCH, {"keywords": keyword, "order_val": "1", "page": "1"})
        items = [x for x in body.get("list") or [] if isinstance(x, dict) and _search_match(x, keyword)]
        cards = self._cards(items)
        total = len(cards)
        start = (page - 1) * SEARCH_PAGE_SIZE
        return {
            "list": cards[start:start + SEARCH_PAGE_SIZE],
            "page": page,
            "pagecount": ((total + SEARCH_PAGE_SIZE - 1) // SEARCH_PAGE_SIZE) if total else page,
            "limit": SEARCH_PAGE_SIZE,
            "total": total,
        }

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        items = []
        for video_id in ids:
            try:
                items.append(self._detail(str(video_id)))
            except (RuntimeError, ValueError) as exc:
                raise RuntimeError("瓜子详情解析失败：%s" % exc) from None
        return {"list": items}

    def _make_playback_result(self, data):
        url = data[self._media_field(data)].strip()
        result = {
            "parse": 0,
            "jx": 0,
            "url": url,
            "header": {"User-Agent": PLAY_UA, "Referer": PLAY_REFERER, "Origin": PLAY_REFERER.rstrip("/")},
        }
        if "/hls/" in urllib.parse.urlsplit(url).path:
            result["format"] = "application/x-mpegURL"
        return result

    def _resolve_playback(self, id):
        pairs = _decode_play_token(id)
        if not pairs:
            raise RuntimeError("瓜子未提供播放标识（候选为空）")
        reasons = []
        refreshed = False
        for res_key, param_str in pairs:
            params = self._play_params(param_str, res_key)
            if not params:
                reasons.append("missing")
                continue
            for attempt in range(2):
                try:
                    data = self._api(PATH_SHOW_ONE, params)
                except Exception as exc:
                    reasons.append("%s: %s" % (type(exc).__name__, exc))
                    break
                issue = self._playback_issue(data)
                if not issue:
                    return self._make_playback_result(data)
                if issue == "expired" and attempt == 0 and not refreshed:
                    refreshed = True
                    try:
                        self._ensure_token(force_reauth=True)
                        continue
                    except Exception:
                        pass
                reasons.append("取址校验:" + issue)
                break
        reason = reasons[-1] if reasons else "missing"
        issue_map = {
            "denied": "瓜子未授权当前账号播放该集",
            "placeholder": "瓜子当前身份只拿到占位视频",
            "expired": "瓜子返回的播放地址已过期，请重试",
            "missing": "瓜子未返回有效播放地址",
        }
        if reason.startswith("取址校验:"):
            code = reason.split(":", 1)[1]
            msg = issue_map.get(code, "瓜子取址校验失败：" + code)
        else:
            msg = reason
        raise RuntimeError(msg)

    def playerContent(self, flag, id, vipFlags):
        try:
            return self._resolve_playback(id)
        except Exception as exc:
            msg = "瓜子取址失败(V11)：" + (
                str(exc) if isinstance(exc, RuntimeError) and str(exc)
                else "%s: %s" % (type(exc).__name__, exc)
            )
            try:
                self.log(msg)
            except Exception:
                pass
            return {"parse": 0, "jx": 0, "url": "", "msg": msg}

    def destroy(self):
        self._token = ""
        self._uid = ""
        self._device_key = ""
        self._utdid = ""
