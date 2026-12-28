"""Finding hubs on the local network with multicast DNS (Bonjour).

The hub announces itself so that https://growwell.local opens without anyone typing an
address, and listens for other hubs so that two of them can exchange content.
"""
from __future__ import annotations

import logging
import socket

from zeroconf import IPVersion, ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

log = logging.getLogger("growwell")
TYPE = "_growwell._tcp.local."


class Discovery:
    def __init__(self, hub_id: str, hub_name: str, hostname: str, http_port: int, on_change):
        self.hub_id, self.hub_name, self.hostname, self.port = hub_id, hub_name, hostname, http_port
        self.on_change = on_change
        self.hubs: dict[str, dict] = {}
        self.zc: AsyncZeroconf | None = None
        self.info: AsyncServiceInfo | None = None
        self._tasks: set = set()

    def _make_info(self, ips: list[str]) -> AsyncServiceInfo:
        return AsyncServiceInfo(
            TYPE, f"growwell-{self.hub_id[:12]}.{TYPE}", port=self.port, server=f"{self.hostname}.local.",
            addresses=[socket.inet_aton(ip) for ip in ips],
            properties={"id": self.hub_id, "name": self.hub_name.encode()[:200].decode(errors="ignore")})

    async def start(self, ips: list[str]) -> None:
        try:
            self.zc = AsyncZeroconf(ip_version=IPVersion.V4Only)
            self.info = self._make_info(ips)
            await self.zc.async_register_service(self.info)
            self.browser = AsyncServiceBrowser(self.zc.zeroconf, TYPE, handlers=[self._seen])
        except Exception as e:  # No network yet, or port 5353 is blocked. The hub still works by address.
            log.warning("Hub discovery is off: %s", e)
            await self.stop()

    async def update(self, ips: list[str], name: str | None = None) -> None:
        self.hub_name = name or self.hub_name
        if not self.zc:
            await self.start(ips)
            return
        self.info = self._make_info(ips)
        try:
            await self.zc.async_update_service(self.info)
        except Exception as e:
            log.warning("Could not update hub discovery: %s", e)

    def _seen(self, zeroconf, service_type, name, state_change) -> None:
        import asyncio
        if state_change is ServiceStateChange.Removed:
            if self.hubs.pop(name, None):
                self.on_change()
            return
        task = asyncio.ensure_future(self._resolve(name))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _resolve(self, name: str) -> None:
        info = AsyncServiceInfo(TYPE, name)
        if not self.zc or not await info.async_request(self.zc.zeroconf, 3000):
            return
        props = {k.decode(): (v or b"").decode(errors="replace") for k, v in info.properties.items()}
        addresses = info.parsed_addresses(IPVersion.V4Only)
        if props.get("id") == self.hub_id or not addresses:
            return
        self.hubs[name] = {"id": props.get("id", name), "name": props.get("name", "Hub"),
                           "url": f"http://{addresses[0]}:{info.port}"}
        if info.server == f"{self.hostname}.local.":
            log.warning("Another hub also uses the name %s.local. Set GROWWELL_HOSTNAME to rename one of them.", self.hostname)
        self.on_change()

    async def stop(self) -> None:
        if self.zc:
            await self.zc.async_close()
            self.zc = None
