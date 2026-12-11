"""Route data from two thermostat connections to the zone each one serves.

A 6003 with two zones accepts two connections on its automation port. Each
new connection takes the lowest free slot (slot 1 answers as Zone 1, slot 2 as
Zone 2) and keeps it until it closes; a third connection is refused. When both
connections drop together (a thermostat restart, a network outage) they can
come back in the other order, so a connection's zone is taken from what it
reports, not from which client opened it.

On a 6003, Zone 1 identifies as model 28 and Zone 2 as model 25 (with its own
name and firmware). The identification read is the first request pyaprilaire
sends on every connection, so data that arrives before it is held until the
connection's zone is known.

While a slot is still held by a closed connection, the 6003 can hand a new
connection a session that is neither zone: on 2026-12-11 one answered as model
26, with no name, mode off and the Whole Home sensors. A connection that
reports any other model is closed and reopened later instead of being bound to
a zone. Every identification read is checked again, so a connection whose
model changes is dropped before its data or writes reach the wrong zone.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

from pyaprilaire.const import Attribute

if TYPE_CHECKING:
    from pyaprilaire.client import AprilaireClient

    from .coordinator import AprilaireCoordinator

_LOGGER = logging.getLogger(__name__)

ZONE_MODELS = {28: 1, 25: 2}
# A connection that never identifies must not grow its backlog forever.
MAX_PENDING_UPDATES = 100
# How long a rejected connection waits before reopening: the 6003 took up to
# about 100 s to free a closed connection's slot.
REJECTED_RECONNECT_WAIT = 120


def zone_for_model(model_number: int) -> int | None:
    """Return the zone a connection serves, from the model it reports."""
    return ZONE_MODELS.get(model_number)


class AprilaireZoneRouter:
    """Send each connection's data to the coordinator of the zone it serves."""

    def __init__(self, coordinators: list[AprilaireCoordinator]) -> None:
        """Take over data routing for the coordinators, one per zone."""
        self.coordinators = {coordinator.zone: coordinator for coordinator in coordinators}
        self._identified: dict[int, int] = {}
        self._reconnects: dict[int, asyncio.Future[None]] = {}
        self._pending: dict[int, list[dict[str, Any]]] = {}
        for coordinator in coordinators:
            coordinator.router = self

    def owner(self, client: AprilaireClient) -> AprilaireCoordinator | None:
        """Return the coordinator currently using this client."""
        return next(
            (c for c in self.coordinators.values() if c.client is client),
            None,
        )

    def on_data(self, client: AprilaireClient, data: dict[str, Any]) -> None:
        """Handle one update from one client."""
        key = id(client)

        if data.get(Attribute.CONNECTED) is False or data.get(Attribute.STOPPED):
            # The next connection may land on the other slot.
            self._identified.pop(key, None)
            self._pending.pop(key, None)
            self._deliver(client, data)
            return

        model_number = data.get(Attribute.MODEL_NUMBER)
        if key in self._identified:
            if model_number is not None and model_number != self._identified[key]:
                self._reject(
                    client,
                    f"changed from model {self._identified[key]} to {model_number}",
                )
                return
        else:
            if model_number is None:
                pending = self._pending.setdefault(key, [])
                if len(pending) < MAX_PENDING_UPDATES:
                    pending.append(data)
                return
            zone = zone_for_model(model_number)
            if zone is None:
                self._reject(client, f"answered as model {model_number}, which is not a zone")
                return
            if not self._bind(client, zone):
                self._pending.pop(key, None)
                return
            self._identified[id(client)] = model_number
            for update in self._pending.pop(key, []):
                self._deliver(client, update)

        self._deliver(client, data)

    def _reject(self, client: AprilaireClient, reason: str) -> None:
        """Drop a connection's data and reopen it after REJECTED_RECONNECT_WAIT."""
        key = id(client)
        self._identified.pop(key, None)
        self._pending.pop(key, None)
        running = self._reconnects.get(key)
        if running is not None and not running.done():
            return
        owner = self.owner(client)
        _LOGGER.warning(
            "AprilAire connection for zone %s %s; reconnecting in %d s",
            owner.zone if owner else "?",
            reason,
            REJECTED_RECONNECT_WAIT,
        )
        if owner is not None:
            # The zone's entities must not show the rejected session's data.
            owner.async_set_updated_data({Attribute.CONNECTED: False})
        # pyaprilaire has no public call to reopen a connection after a wait.
        self._reconnects[key] = asyncio.ensure_future(client._reconnect(REJECTED_RECONNECT_WAIT))

    def cancel_reconnects(self) -> None:
        """Cancel reconnects this router started."""
        for future in self._reconnects.values():
            if not future.done():
                future.cancel()
        self._reconnects.clear()

    def _bind(self, client: AprilaireClient, zone: int) -> bool:
        """Make the coordinator of `zone` use `client`, swapping clients if needed."""
        target = self.coordinators.get(zone)
        if target is None:
            _LOGGER.warning("AprilAire connection answered as zone %s, which is not set up", zone)
            return False
        if target.client is client:
            return True
        current = self.owner(client)
        if current is None:
            return False
        _LOGGER.info(
            "AprilAire connections came back in the other order; zone %s now uses the "
            "connection zone %s had",
            zone,
            current.zone,
        )
        target.client, current.client = client, target.client
        # The other client must identify again before its data is trusted.
        self._identified.pop(id(current.client), None)
        return True

    def _deliver(self, client: AprilaireClient, data: dict[str, Any]) -> None:
        owner = self.owner(client)
        if owner is not None:
            owner.async_set_updated_data(data)
