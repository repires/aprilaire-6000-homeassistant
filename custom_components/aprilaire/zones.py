"""Route data from two thermostat connections to the zone each one serves.

A 6003 with two zones accepts two connections on its automation port. Each
new connection takes the lowest free slot (slot 1 answers as Zone 1, slot 2 as
Zone 2) and keeps it until it closes; a third connection is refused. When both
connections drop together (a thermostat restart, a network outage) they can
come back in the other order, so a connection's zone is taken from what it
reports, not from which client opened it.

On a 6003, Zone 1 identifies as model 28 and Zone 2 as another model (25 on
the tested unit, with its own name and firmware). The identification read is
the first request pyaprilaire sends on every connection, so data that arrives
before it is held until the connection's zone is known.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from pyaprilaire.const import Attribute

if TYPE_CHECKING:
    from pyaprilaire.client import AprilaireClient

    from .coordinator import AprilaireCoordinator

_LOGGER = logging.getLogger(__name__)

ZONE_1_MODEL = 28
# A connection that never identifies must not grow its backlog forever.
MAX_PENDING_UPDATES = 100


def zone_for_model(model_number: int) -> int:
    """Return the zone a connection serves, from the model it reports."""
    return 1 if model_number == ZONE_1_MODEL else 2


class AprilaireZoneRouter:
    """Send each connection's data to the coordinator of the zone it serves."""

    def __init__(self, coordinators: list[AprilaireCoordinator]) -> None:
        """Take over data routing for the coordinators, one per zone."""
        self.coordinators = {coordinator.zone: coordinator for coordinator in coordinators}
        self._identified: set[int] = set()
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
            self._identified.discard(key)
            self._pending.pop(key, None)
            self._deliver(client, data)
            return

        if key not in self._identified:
            model_number = data.get(Attribute.MODEL_NUMBER)
            if model_number is None:
                pending = self._pending.setdefault(key, [])
                if len(pending) < MAX_PENDING_UPDATES:
                    pending.append(data)
                return
            if not self._bind(client, zone_for_model(model_number)):
                self._pending.pop(key, None)
                return
            self._identified.add(key)
            for update in self._pending.pop(key, []):
                self._deliver(client, update)

        self._deliver(client, data)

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
        self._identified.discard(id(current.client))
        return True

    def _deliver(self, client: AprilaireClient, data: dict[str, Any]) -> None:
        owner = self.owner(client)
        if owner is not None:
            owner.async_set_updated_data(data)
