"""One public, size-limited GET at a time. Source data never supplies headers."""

import ipaddress
import socket
import time
import zlib
from urllib.parse import urljoin, urlsplit

import httpx

from pids.schema import public_link


class SourceError(RuntimeError):
    """Messages may be saved in the database. Never include URLs, headers or bodies."""


def check_url(url: str, *, https_only: bool = True) -> httpx.URL:
    """Validate syntax even while offline. Actual DNS answers are checked at request time."""
    try:
        parts = urlsplit(public_link(url))
        parsed = httpx.URL(url)
        if (
            len(url) > 4096
            or (https_only and parsed.scheme != "https")
            or not parsed.host
            or parsed.userinfo
            or parsed.port is not None
            or parts.port == 0
            or "%" in parsed.host
        ):
            raise ValueError
        host = parsed.host.rstrip(".").lower()
        if host == "localhost" or host.endswith((".localhost", ".internal", ".local")):
            raise ValueError
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            if "." not in host:
                raise ValueError from None
        else:
            if not ip.is_global or ip.is_multicast:
                raise ValueError
        return parsed
    except (ValueError, httpx.InvalidURL, UnicodeError):
        raise ValueError("來源限使用公開 HTTPS 網址，請勿附帳密或指定額外連接埠") from None


def _public_ip(host: str) -> str:
    answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(r[4][0]) for r in answers]
    if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
        raise SourceError("來源指向非公開位址，已停止連線")
    return str(min(addresses, key=lambda ip: ip.version))


def _read(response: httpx.Response, limit: int, deadline: float) -> bytes:
    """Limit wire bytes *and* decoded bytes before allocating decompressed content."""
    encoding = response.headers.get("content-encoding", "identity").strip().casefold()
    if encoding not in {"identity", "gzip", "deflate"}:
        raise SourceError("來源回應使用不支援的壓縮格式")
    inflater = None if encoding == "identity" else zlib.decompressobj(wbits=32 + zlib.MAX_WBITS)
    body = bytearray()
    received = 0
    for chunk in response.iter_raw(chunk_size=16_384):
        if time.monotonic() > deadline:
            raise SourceError("來源傳輸逾時")
        received += len(chunk)
        if received > limit:
            raise SourceError("來源回應超出容量上限")
        if inflater is not None:
            try:
                chunk = inflater.decompress(chunk, max_length=limit - len(body) + 1)
            except zlib.error:
                raise SourceError("來源回應壓縮資料損毀") from None
        if len(body) + len(chunk) > limit:
            raise SourceError("來源回應超出容量上限")
        body.extend(chunk)
    if inflater is not None and (not inflater.eof or inflater.unused_data):
        raise SourceError("來源回應壓縮資料不完整")
    return bytes(body)


def _request(url: str, *, token: str, limit: int, timeout: float) -> bytes:
    deadline = time.monotonic() + timeout * 2
    initial_host = check_url(url).host
    for _ in range(4):
        target = check_url(url)
        # Pin the validated address; TLS still authenticates the original host.
        # Isolate pools so two virtual hosts sharing an IP cannot share a session.
        pinned = target.copy_with(host=_public_ip(target.host))
        headers = {
            "Host": target.raw_host.decode(),
            "User-Agent": "Pulsar/1.0 (personal RSS reader)",
            "Accept-Encoding": "gzip, deflate",
        }
        if (
            token
            and target.host == initial_host
            and initial_host in {"api.github.com", "api.x.com"}
        ):
            headers["Authorization"] = "Bearer " + token
        with (
            httpx.Client(trust_env=False, timeout=timeout) as client,
            client.stream(
                "GET", pinned, headers=headers, extensions={"sni_hostname": headers["Host"]}
            ) as response,
        ):
            if response.has_redirect_location:
                if initial_host == "api.x.com":
                    raise SourceError("X API 端點重新導向，已停止付費查詢")
                url = urljoin(url, response.headers["location"])
                continue
            response.raise_for_status()
            return _read(response, limit, deadline)
    raise SourceError("重新導向次數過多")


def fetch(
    url: str, *, token: str = "", limit: int = 8_000_000, timeout: float = 15, retry: bool = True
) -> bytes:
    for attempt in range(2 if retry else 1):
        if attempt:
            time.sleep(3.1)
        try:
            return _request(url, token=token, limit=limit, timeout=timeout)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in {502, 503, 504} and not attempt and retry:
                continue
            if token and urlsplit(url).hostname == "api.x.com":
                hint = {
                    401: "請檢查 X_BEARER_TOKEN",
                    402: "請檢查 X 開發者帳戶的點數與支出上限",
                    403: "請檢查 X API 授權及帳號是否公開",
                    404: "請檢查 X 帳號是否存在",
                    429: "已達 X API 查詢上限，請稍後再試",
                }.get(status, "請檢查 API 服務及查詢權限")
                raise SourceError(f"X API 回應 HTTP {status}，{hint}") from None
            hint = "，請確認存取權或請求配額" if status in {403, 429} else ""
            raise SourceError(f"來源回應 HTTP {status}{hint}") from None
        except (httpx.HTTPError, OSError):
            if not attempt and retry:
                continue
            raise SourceError("來源連線失敗，請檢查 DNS、憑證與網路狀態") from None
        except (ValueError, httpx.InvalidURL):
            raise SourceError("無效來源或不安全的重新導向") from None
    raise AssertionError("unreachable")
