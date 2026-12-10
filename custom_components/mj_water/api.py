"""Async API client for 岷江水务 (Minjiang Water) 微网厅.

Reverse-engineered flow of the WeChat H5 client (m.cdmjwater.com):

1. ``POST /api/sec/serverKey`` with ``{"key": <client RSA public key b64>}``
   (plaintext / ``noEncrypt``). Response is plaintext and returns::

       obj = {"key": <headerSecret uuid>, "data": <server RSA public key b64>}

   * ``headerSecret`` is sent back as the ``secret`` request header.
   * ``data`` is the (constant) server RSA public key used to encrypt
     *request bodies*.
2. ``POST /api/login/doLoginByPwd`` with an **encrypted** body
   ``{"key", "data"}`` wrapping ``{"mobile", "password"}`` to obtain a JWT
   ``token`` (sent as the ``token`` request header).
3. Data endpoints such as ``/api/micro/bill/accountInfo`` also take an
   **encrypted** request body and return an encrypted envelope ``{"key", "data"}``.

Both request and response use the same crypto scheme:
  * a random 16-char alphanumeric AES key;
  * payload = AES-128-ECB / PKCS7(JSON), base64 -> ``data``;
  * AES key = RSA-1024 (PKCS#1 v1.5), base64 -> ``key``.
The ``key`` field of a request is encrypted with the *server* public key; the
``key`` field of a response is encrypted with the *client* public key we
registered in step 1 (so we decrypt it with our own private key).
"""

from __future__ import annotations

import base64
import json
import logging
import random
import string
from datetime import date, timedelta
from typing import Any

import aiohttp
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.padding import PKCS7

from .const import DOMAIN, DOMAIN_ID, PART

_LOGGER = logging.getLogger(__name__)

_ALNUM = string.ascii_uppercase + string.ascii_lowercase + string.digits

# Endpoints sent as plaintext (no request-body encryption).
_NO_ENCRYPT_PATHS = ("/sec/serverKey", "/app/busyToken", "/loginMicro/createCaptcha")


class MjWaterError(Exception):
    """Base error for the Minjiang Water client."""


class MjWaterAuthError(MjWaterError):
    """Raised when login / authentication fails."""


def _load_public_key(text: str) -> rsa.RSAPublicKey:
    """Load a server public key given as base64 DER (SPKI) or PEM."""
    raw = (text or "").strip()
    if not raw:
        raise MjWaterError("服务端公钥为空")
    if "-----BEGIN" in raw:
        return serialization.load_pem_public_key(raw.encode())
    der = base64.b64decode(raw)
    try:
        return serialization.load_der_public_key(der)
    except Exception:  # noqa: BLE001
        return serialization.load_pem_public_key(
            (
                "-----BEGIN PUBLIC KEY-----\n"
                + raw
                + "\n-----END PUBLIC KEY-----"
            ).encode()
        )


class MjWaterApiClient:
    """Async client handling the RSA/AES transport of 岷江水务."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        mobile: str = "",
        password: str = "",
        cons_no: str = "",
        auth_mode: str = "password",
        token: str | None = None,
        busy_token: str | None = None,
        cookie: str | None = None,
        **_legacy: Any,
    ) -> None:
        self._session = session
        self._base = base_url.rstrip("/")
        self._api = f"{self._base}/api"
        self._mobile = mobile
        self._password = password
        self.cons_no = cons_no
        self._auth_mode = auth_mode
        self._cookie = cookie or None

        self._private_key: rsa.RSAPrivateKey | None = None
        self._public_b64: str | None = None
        self._server_pub: rsa.RSAPublicKey | None = None
        self._secret: str | None = None  # headerSecret (per session)
        self._token: str | None = token or None
        self._busy_token: str | None = busy_token or None
        self._registered = False

    # ------------------------------------------------------------------ crypto
    def _ensure_keypair(self) -> None:
        if self._private_key is not None:
            return
        self._private_key = rsa.generate_private_key(
            public_exponent=65537, key_size=1024
        )
        der = self._private_key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        self._public_b64 = base64.b64encode(der).decode()

    def _rsa_decrypt(self, value_b64: str) -> str:
        assert self._private_key is not None
        raw = base64.b64decode(value_b64)
        return self._private_key.decrypt(raw, padding.PKCS1v15()).decode(
            "utf-8", errors="replace"
        )

    def _aes_decrypt(self, value_b64: str, key_str: str) -> str:
        raw = base64.b64decode(value_b64)
        decryptor = Cipher(algorithms.AES(key_str.encode()), modes.ECB()).decryptor()
        padded = decryptor.update(raw) + decryptor.finalize()
        unpadder = PKCS7(algorithms.AES.block_size).unpadder()
        data = unpadder.update(padded) + unpadder.finalize()
        return data.decode("utf-8", errors="replace")

    def _wrap_request(self, payload: dict) -> dict:
        """Encrypt a request body into ``{"key", "data"}`` with the server key."""
        assert self._server_pub is not None
        aes_key = "".join(random.choice(_ALNUM) for _ in range(16))
        padder = PKCS7(algorithms.AES.block_size).padder()
        padded = padder.update(json.dumps(payload, ensure_ascii=False).encode()) + padder.finalize()
        encryptor = Cipher(algorithms.AES(aes_key.encode()), modes.ECB()).encryptor()
        ct = encryptor.update(padded) + encryptor.finalize()
        enc_key = self._server_pub.encrypt(aes_key.encode(), padding.PKCS1v15())
        return {
            "key": base64.b64encode(enc_key).decode(),
            "data": base64.b64encode(ct).decode(),
        }

    def _unwrap(self, payload: Any) -> Any:
        """Decrypt the ``{key, data}`` envelope if present, else return as-is."""
        if isinstance(payload, dict) and "key" in payload and "data" in payload:
            try:
                aes_key = self._rsa_decrypt(payload["key"])
                plain = self._aes_decrypt(payload["data"], aes_key)
                return json.loads(plain)
            except MjWaterError:
                raise
            except Exception as err:  # noqa: BLE001
                raise MjWaterError(f"解密失败: {err}") from err
        return payload

    # ------------------------------------------------------------------ http
    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json; charset=utf-8",
            "Origin": self._base,
            "Referer": f"{self._base}/",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
            ),
            "part": PART,
            "domainId": DOMAIN_ID,
            "fromDomainId": DOMAIN_ID,
            "openId": "null",
        }
        if self._secret:
            headers["secret"] = self._secret
        if self._token:
            headers["token"] = self._token
        else:
            headers["token"] = "null"
        if self._busy_token:
            headers["busyToken"] = self._busy_token
        if self._cookie:
            headers["Cookie"] = self._cookie
        return headers

    async def _raw_post(self, path: str, body: dict) -> Any:
        url = f"{self._api}{path}"
        async with self._session.post(
            url, headers=self._headers(), data=json.dumps(body)
        ) as resp:
            text = await resp.text()
            if resp.status != 200:
                raise MjWaterError(f"{path} HTTP {resp.status}: {text[:200]}")
            try:
                data = json.loads(text)
            except json.JSONDecodeError as err:
                raise MjWaterError(f"{path} 非 JSON 响应: {text[:200]}") from err
            return self._unwrap(data)

    async def _post(self, path: str, payload: dict) -> Any:
        """Send a request, encrypting the body for non-public endpoints."""
        if path.startswith(_NO_ENCRYPT_PATHS):
            return await self._raw_post(path, payload)
        await self._ensure_registered()
        return await self._raw_post(path, self._wrap_request(payload))

    # ------------------------------------------------------------------ auth
    async def _ensure_registered(self) -> None:
        """Register our client public key once; capture secret + server public key."""
        if self._registered and self._server_pub is not None:
            return
        self._ensure_keypair()
        resp = await self._raw_post("/sec/serverKey", {"key": self._public_b64})
        obj = resp.get("obj") if isinstance(resp, dict) else None
        if not isinstance(obj, dict) or "key" not in obj or "data" not in obj:
            raise MjWaterAuthError(f"serverKey 异常: {resp}")
        self._secret = obj["key"]
        self._server_pub = _load_public_key(obj["data"])
        self._registered = True
        _LOGGER.debug("%s: headerSecret acquired, server public key loaded", DOMAIN)

    async def _refresh_busy_token(self) -> None:
        try:
            resp = await self._raw_post("/app/busyToken", {})
            obj = resp.get("obj") if isinstance(resp, dict) else None
            if isinstance(obj, str) and obj:
                self._busy_token = obj
        except MjWaterError:
            pass

    async def login(self) -> None:
        """Obtain a token.

        * ``password`` mode: register keypair then ``doLoginByPwd``.
        * ``token`` mode: the token was imported from the browser; we only
          register our own keypair so requests can be encrypted and responses
          decrypted (the imported token is used as-is).
        """
        if self._auth_mode == "token":
            if not self._token:
                raise MjWaterAuthError("token 模式需要提供有效的 token")
            await self._ensure_registered()
            return
        await self._ensure_registered()
        resp = await self._post(
            "/login/doLoginByPwd",
            {"mobile": self._mobile, "password": self._password},
        )
        if not isinstance(resp, dict) or not resp.get("success", False):
            msg = resp.get("msg") if isinstance(resp, dict) else resp
            raise MjWaterAuthError(f"登录失败: {msg}")
        token = _find_token(resp.get("obj"))
        if not token:
            raise MjWaterAuthError(f"登录成功但未找到 token: {resp.get('obj')}")
        self._token = token
        await self._refresh_busy_token()
        _LOGGER.debug("%s: login ok", DOMAIN)

    async def ensure_login(self) -> None:
        if self._token is None:
            await self.login()

    async def _re_register(self) -> None:
        """Force a fresh serverKey handshake (used after token expiry)."""
        self._registered = False
        self._server_pub = None
        await self._ensure_registered()

    # ------------------------------------------------------------------ data
    async def get_account_info(self) -> Any:
        """Account basics: userName / gasAddress / presBalance."""
        await self.ensure_login()
        return await self._fetch("/micro/bill/accountInfo", {"consNo": self.cons_no})

    async def get_arrearage(self) -> Any:
        """Richest payload: balance / 欠费 / oweFeeRecordList (per-period usage & fee)."""
        await self.ensure_login()
        return await self._fetch("/micro/bill/arrearage", {"consNo": self.cons_no})

    async def get_payment_list(self, months: int = 12) -> Any:
        """Historical payment records for the last *months* months."""
        await self.ensure_login()
        end = date.today()
        start = _months_ago(end, months)
        return await self._fetch(
            "/waterApi/fee/paymentInfoList",
            {
                "consNo": self.cons_no,
                "pageNo": 1,
                "pageSize": max(months * 3, 36),
                "startMonth": start.strftime("%Y-%m"),
                "endMonth": end.strftime("%Y-%m"),
            },
        )

    async def get_meter_readings(self, months: int = 12) -> Any:
        """Per-period meter readings & usage for the last *months* months.

        ``pageNo``/``pageSize`` are required (endpoint returns code 999 without
        them). Each record: ``ym`` / ``lastNum`` / ``thisNum`` / ``gasAmount``
        (period usage m3) / ``lastMrDate`` / ``thisYmd`` / ``meterId``.
        """
        await self.ensure_login()
        end = date.today()
        start = _months_ago(end, months)
        return await self._fetch(
            "/micro/readMeter/mrInfo",
            {
                "consNo": self.cons_no,
                "pageNo": 1,
                "pageSize": max(months * 2, 24),
                "startYm": start.strftime("%Y-%m"),
                "endYm": end.strftime("%Y-%m"),
            },
        )

    async def _fetch(self, path: str, payload: dict) -> Any:
        resp = await self._post(path, payload)
        if (
            isinstance(resp, dict)
            and resp.get("success") is False
            and self._auth_mode == "password"
        ):
            # Likely token/session expiry -> re-login once and retry.
            self._token = None
            self._registered = False
            await self.login()
            resp = await self._post(path, payload)
        return _obj_of(resp)


# ---------------------------------------------------------------------- helpers
def _obj_of(resp: Any) -> Any:
    if isinstance(resp, dict) and "obj" in resp:
        return resp["obj"]
    return resp


def _find_token(obj: Any) -> str | None:
    """Recursively search the login payload for a JWT-like token value."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(value, str) and value.count(".") == 2 and len(value) > 30:
                return value
            if isinstance(value, str) and "token" in key.lower() and value:
                return value
        for value in obj.values():
            found = _find_token(value)
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_token(item)
            if found:
                return found
    return None


def _months_ago(ref: date, months: int) -> date:
    """Return the date *months* months before *ref*."""
    month = ref.month - months
    year = ref.year
    while month <= 0:
        month += 12
        year -= 1
    day = min(ref.day, 28)  # safe: every month has at least 28 days
    return date(year, month, day)
