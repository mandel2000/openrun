"""Reading files that people upload: a small archive can unpack into gigabytes."""

from __future__ import annotations

import io
import socket
import zipfile
import zlib
from ipaddress import ip_address
from urllib.parse import urlsplit

import httpx

from .i18n import _

MB = 1024 * 1024
MAX_MEMBERS = 100_000


class UnsafeFile(ValueError):
    pass


def gunzip(data: bytes, limit: int) -> bytes:
    d = zlib.decompressobj(31)
    out = d.decompress(data, limit + 1)
    if len(out) > limit:
        raise UnsafeFile(_("file too large"))
    if not d.eof:
        raise UnsafeFile(_("The file is damaged"))
    return out


def open_zip(source) -> zipfile.ZipFile:
    """A zip from bytes, a path or an open file, refusing damaged ones and absurd numbers of files."""
    try:
        z = zipfile.ZipFile(io.BytesIO(source) if isinstance(source, bytes) else source)
    except (zipfile.BadZipFile, OSError) as e:
        raise UnsafeFile(_("The file is damaged")) from e
    if len(z.infolist()) > MAX_MEMBERS:
        raise UnsafeFile(_("file too large"))
    return z


def read_member(z: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    if info.file_size > limit:  # reading stops at the declared size, so lying about it doesn't help
        raise UnsafeFile(_("file too large"))
    try:
        return z.read(info)
    except (zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError, EOFError) as e:
        raise UnsafeFile(_("The file is damaged")) from e


def download(url: str, limit: int) -> bytes:
    """GET an https address given by a user. Only public addresses, and the connection goes to the very
    address that was checked: asking the DNS again could return an internal one the second time."""
    u = urlsplit(url)
    try:
        port = u.port
    except ValueError:
        port = -1
    if u.scheme != "https" or not u.hostname or port not in (None, 443) or u.username or u.password:
        raise UnsafeFile(_("The URL must start with https://"))
    try:
        addrs = [ai[4][0] for ai in socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError) as e:
        raise UnsafeFile(_("Cannot find {host}", host=u.hostname)) from e
    if not addrs or any(not _public(a) for a in addrs):
        raise UnsafeFile(_("Address not allowed"))
    try:
        with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as c, c.stream(
                "GET", httpx.URL(url).copy_with(host=addrs[0]), headers={"Host": u.hostname},
                extensions={"sni_hostname": u.hostname}) as r:
            if r.is_redirect:
                raise UnsafeFile(_("Could not download: {e}", e=f"redirect to {r.headers.get('location', '')[:200]}"))
            r.raise_for_status()
            out = bytearray()
            for chunk in r.iter_bytes(65536):
                out += chunk
                if len(out) > limit:
                    raise UnsafeFile(_("File too large (max. 8 MB)"))
            return bytes(out)
    except httpx.HTTPError as e:
        raise UnsafeFile(_("Could not download: {e}", e=type(e).__name__)) from e


def _public(addr: str) -> bool:
    a = ip_address(addr.split("%")[0])
    a = getattr(a, "ipv4_mapped", None) or a
    return a.is_global and not a.is_multicast
