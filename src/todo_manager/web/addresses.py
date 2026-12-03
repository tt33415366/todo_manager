import json
import shutil
import socket
import subprocess
from dataclasses import dataclass
from urllib.parse import urlsplit

import psutil

LOOPBACK_HOSTS = {"localhost", "::1"}


@dataclass(frozen=True)
class Candidate:
    label: str
    url: str


def is_loopback(host: str) -> bool:
    host = host.strip("[]").lower()
    return host in LOOPBACK_HOSTS or host.startswith("127.")


def host_of(url: str) -> str:
    return urlsplit(url).hostname or ""


def local_ipv4() -> list[str]:
    found: list[str] = []
    for addresses in psutil.net_if_addrs().values():
        for address in addresses:
            if address.family == socket.AF_INET and not address.address.startswith("127.") and address.address not in found:
                found.append(address.address)
    return found


def tailscale() -> tuple[str | None, str | None]:
    """(IPv4, MagicDNS name) of this machine, or (None, None) when Tailscale is absent or fails."""
    executable = shutil.which("tailscale")
    if executable is None:
        return None, None
    try:
        output = subprocess.run(
            [executable, "status", "--json"], capture_output=True, text=True, timeout=3, check=True
        ).stdout
        me = json.loads(output)["Self"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None, None
    ipv4 = next((ip for ip in me.get("TailscaleIPs") or [] if "." in ip), None)
    dns = (me.get("DNSName") or "").rstrip(".") or None
    return ipv4, dns


def build_candidates(
    *,
    public_url: str | None,
    browser_url: str,
    port: int,
    ips: list[str],
    hostname: str,
    tailscale_ip: str | None,
    tailscale_dns: str | None,
) -> list[Candidate]:
    entries: list[Candidate] = []
    if public_url:
        entries.append(Candidate("Public URL (config)", public_url.rstrip("/")))
    entries.append(Candidate("This browser's address", browser_url.rstrip("/")))
    entries.extend(Candidate("Local address", f"http://{ip}:{port}") for ip in ips)
    if hostname:
        entries.append(Candidate("Hostname", f"http://{hostname}:{port}"))
    if tailscale_ip:
        entries.append(Candidate("Tailscale IP", f"http://{tailscale_ip}:{port}"))
    if tailscale_dns:
        entries.append(Candidate("Tailscale MagicDNS", f"http://{tailscale_dns}:{port}"))
    seen: set[str] = set()
    unique = []
    for entry in entries:
        if entry.url not in seen:
            seen.add(entry.url)
            unique.append(entry)
    return unique


def default_url(candidates: list[Candidate], public_url: str | None, browser_url: str) -> str:
    if public_url:
        return public_url.rstrip("/")
    browser_url = browser_url.rstrip("/")
    if not is_loopback(host_of(browser_url)):
        return browser_url
    for candidate in candidates:
        if not is_loopback(host_of(candidate.url)):
            return candidate.url
    return browser_url


def discover(public_url: str | None, browser_url: str, port: int) -> list[Candidate]:
    try:
        ips = local_ipv4()
    except Exception:  # psutil can fail on locked-down systems; the picker still works with the rest
        ips = []
    try:
        hostname = socket.gethostname()
    except OSError:
        hostname = ""
    tailscale_ip, tailscale_dns = tailscale()
    return build_candidates(
        public_url=public_url, browser_url=browser_url, port=port, ips=ips, hostname=hostname,
        tailscale_ip=tailscale_ip, tailscale_dns=tailscale_dns,
    )
