"""Explicit HTTP and HTTPS index probes. No redirects or installed package inventory."""

import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from packaging.utils import canonicalize_name

from pyshelf.services import core


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def probe(url, package, timeout):
    core.require_online()
    target = (
        core.validate_index(url).rstrip("/") + "/" + canonicalize_name(package, validate=True) + "/"
    )
    start = time.monotonic()
    try:
        with build_opener(NoRedirect).open(
            Request(target, headers={"Accept": "application/vnd.pypi.simple.v1+json, text/html"}),
            timeout=timeout,
        ) as reply:
            sample = reply.read(4096).lower()
            state = "可用" if b"href=" in sample or b'"files"' in sample else "已连接，未确认包索引"
    except HTTPError as exc:
        exc.close()
        state = {
            401: "需要登录",
            403: "拒绝访问",
            404: "未找到指定包",
            407: "代理需要认证",
            429: "访问受限",
        }.get(
            exc.code, "跳转未跟随" if 300 <= exc.code < 400 else "服务器错误"
        ) + f" · HTTP {exc.code}"
    except (URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, ssl.SSLError):
            state = "TLS 证书或握手错误"
        elif isinstance(reason, socket.gaierror):
            state = "DNS 解析失败"
        elif isinstance(reason, TimeoutError):
            state = "连接超时"
        else:
            state = "连接失败，请检查代理或网络"
    return url, round((time.monotonic() - start) * 1000), state


def diagnose(urls, package, timeout, log, stop):
    def fetch(url):
        if stop():
            raise InterruptedError
        return probe(url, package, timeout)

    with ThreadPoolExecutor(max_workers=4) as pool:
        result = list(pool.map(fetch, urls))
    for url, ms, status in result:
        log(f"{url}  ·  {ms} ms  ·  {status}")
    return result
