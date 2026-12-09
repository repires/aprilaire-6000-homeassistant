"""The Aprilaire sensor component (including Leaving Air Temp LAT and Zone System Settings)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from pyaprilaire.const import Attribute

from .coordinator import (
    AprilaireConfigEntry,
    AprilaireCoordinator,
)
from .entity import (
    BaseAprilaireEntity,
    EntityCandidate,
    async_add_entities_when_ready,
    zone_identified,
)

DEHUMIDIFICATION_STATUS_MAP: dict[StateType, str] = {
    0: "idle",
    1: "idle",
    2: "on",
    3: "on",
    4: "off",
}

HUMIDIFICATION_STATUS_MAP: dict[StateType, str] = {
    0: "idle",
    1: "idle",
    2: "on",
    3: "off",
}

VENTILATION_STATUS_MAP: dict[StateType, str] = {
    0: "idle",
    1: "idle",
    2: "on",
    3: "idle",
    4: "idle",
    5: "idle",
    6: "off",
}

AIR_CLEANING_STATUS_MAP: dict[StateType, str] = {
    0: "idle",
    1: "idle",
    2: "on",
    3: "off",
}

FAN_STATUS_MAP: dict[StateType, str] = {0: "off", 1: "on"}


def get_candidates(
    entity_class: type[BaseAprilaireSensor],
    coordinator: AprilaireCoordinator,
    unique_id: str,
    descriptions: tuple[AprilaireSensorDescription, ...],
) -> list[EntityCandidate]:
    """Return one candidate per sensor, added once the sensor reports it exists."""

    candidates: list[EntityCandidate] = []
    for description in descriptions:
        entity = entity_class(coordinator, description, unique_id)
        candidates.append(
            (lambda _data, entity=entity: entity.exists, lambda entity=entity: [entity])
        )
    return candidates


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: AprilaireConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Aprilaire sensor devices."""

    coordinator = config_entry.runtime_data

    assert config_entry.unique_id is not None
    unique_id = config_entry.unique_id

    async_add_entities_when_ready(
        config_entry,
        coordinator,
        async_add_entities,
        [
            *get_candidates(AprilaireHumiditySensor, coordinator, unique_id, HUMIDITY_SENSORS),
            *get_candidates(
                AprilaireTemperatureSensor, coordinator, unique_id, TEMPERATURE_SENSORS
            ),
            *get_candidates(AprilaireStatusSensor, coordinator, unique_id, STATUS_SENSORS),
            (
                lambda data: Attribute.ZONE_COUNT in data,
                lambda: [AprilaireZoneCountSensor(coordinator, unique_id)],
            ),
        ],
    )

    # A zone's own connection reports its indoor temperature and humidity;
    # everything else is shared equipment and stays on the thermostat device.
    for zone in getattr(coordinator, "secondary_zones", ()):
        assert zone.unique_id is not None
        async_add_entities_when_ready(
            config_entry,
            zone,
            async_add_entities,
            [
                *get_zone_candidates(
                    AprilaireHumiditySensor, zone, zone.unique_id, ZONE_HUMIDITY_SENSORS
                ),
                *get_zone_candidates(
                    AprilaireTemperatureSensor, zone, zone.unique_id, ZONE_TEMPERATURE_SENSORS
                ),
            ],
        )


def get_zone_candidates(
    entity_class: type[BaseAprilaireSensor],
    coordinator: AprilaireCoordinator,
    unique_id: str,
    descriptions: tuple[AprilaireSensorDescription, ...],
) -> list[EntityCandidate]:
    """Like `get_candidates`, but build each entity only once the zone has identified.

    A zone's device info (and so the entity's device and ID) comes from its
    connection's identification and name, which arrive after setup.
    """

    def ready(data: dict[str, Any], description: AprilaireSensorDescription) -> bool:
        return zone_identified(data) and entity_class(coordinator, description, unique_id).exists

    return [
        (
            lambda data, description=description: ready(data, description),
            lambda description=description: [entity_class(coordinator, description, unique_id)],
        )
        for description in descriptions
    ]


@dataclass(frozen=True, kw_only=True)
class AprilaireSensorDescription(SensorEntityDescription):
    """Class describing Aprilaire sensor entities."""

    status_key: str | None
    value_key: str


@dataclass(frozen=True, kw_only=True)
class AprilaireStatusSensorDescription(AprilaireSensorDescription):
    """Class describing Aprilaire status sensor entities."""

    status_map: dict[StateType, str]


HUMIDITY_SENSORS: tuple[AprilaireSensorDescription, ...] = (
    AprilaireSensorDescription(
        key="indoor_humidity_controlling_sensor",
        translation_key="indoor_humidity_controlling_sensor",
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        status_key=Attribute.INDOOR_HUMIDITY_CONTROLLING_SENSOR_STATUS,
        value_key=Attribute.INDOOR_HUMIDITY_CONTROLLING_SENSOR_VALUE,
    ),
    AprilaireSensorDescription(
        key="outdoor_humidity_controlling_sensor",
        translation_key="outdoor_humidity_controlling_sensor",
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        status_key=Attribute.OUTDOOR_HUMIDITY_CONTROLLING_SENSOR_STATUS,
        value_key=Attribute.OUTDOOR_HUMIDITY_CONTROLLING_SENSOR_VALUE,
    ),
)

TEMPERATURE_SENSORS: tuple[AprilaireSensorDescription, ...] = (
    AprilaireSensorDescription(
        key="indoor_temperature_controlling_sensor",
        translation_key="indoor_temperature_controlling_sensor",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        status_key=Attribute.INDOOR_TEMPERATURE_CONTROLLING_SENSOR_STATUS,
        value_key=Attribute.INDOOR_TEMPERATURE_CONTROLLING_SENSOR_VALUE,
    ),
    AprilaireSensorDescription(
        key="outdoor_temperature_controlling_sensor",
        translation_key="outdoor_temperature_controlling_sensor",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        status_key=Attribute.OUTDOOR_TEMPERATURE_CONTROLLING_SENSOR_STATUS,
        value_key=Attribute.OUTDOOR_TEMPERATURE_CONTROLLING_SENSOR_VALUE,
    ),
    AprilaireSensorDescription(
        key="leaving_air_temperature_sensor",
        translation_key="leaving_air_temperature_sensor",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        status_key=Attribute.LAT_SENSOR_STATUS,
        value_key=Attribute.LAT_SENSOR_VALUE,
    ),
    AprilaireSensorDescription(
        key="return_air_temperature_sensor",
        translation_key="return_air_temperature_sensor",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        status_key=Attribute.RAT_SENSOR_STATUS,
        value_key=Attribute.RAT_SENSOR_VALUE,
    ),
)

STATUS_SENSORS: tuple[AprilaireSensorDescription, ...] = (
    AprilaireStatusSensorDescription(
        key="dehumidification_status",
        translation_key="dehumidification_status",
        device_class=SensorDeviceClass.ENUM,
        status_key=Attribute.DEHUMIDIFICATION_AVAILABLE,
        value_key=Attribute.DEHUMIDIFICATION_STATUS,
        status_map=DEHUMIDIFICATION_STATUS_MAP,
        options=list(set(DEHUMIDIFICATION_STATUS_MAP.values())),
    ),
    AprilaireStatusSensorDescription(
        key="humidification_status",
        translation_key="humidification_status",
        device_class=SensorDeviceClass.ENUM,
        status_key=Attribute.HUMIDIFICATION_AVAILABLE,
        value_key=Attribute.HUMIDIFICATION_STATUS,
        status_map=HUMIDIFICATION_STATUS_MAP,
        options=list(set(HUMIDIFICATION_STATUS_MAP.values())),
    ),
    AprilaireStatusSensorDescription(
        key="ventilation_status",
        translation_key="ventilation_status",
        device_class=SensorDeviceClass.ENUM,
        status_key=Attribute.VENTILATION_AVAILABLE,
        value_key=Attribute.VENTILATION_STATUS,
        status_map=VENTILATION_STATUS_MAP,
        options=list(set(VENTILATION_STATUS_MAP.values())),
    ),
    AprilaireStatusSensorDescription(
        key="air_cleaning_status",
        translation_key="air_cleaning_status",
        device_class=SensorDeviceClass.ENUM,
        status_key=Attribute.AIR_CLEANING_AVAILABLE,
        value_key=Attribute.AIR_CLEANING_STATUS,
        status_map=AIR_CLEANING_STATUS_MAP,
        options=list(set(AIR_CLEANING_STATUS_MAP.values())),
    ),
    AprilaireStatusSensorDescription(
        key="fan_status",
        translation_key="fan_status",
        device_class=SensorDeviceClass.ENUM,
        status_key=None,
        value_key=Attribute.FAN_STATUS,
        status_map=FAN_STATUS_MAP,
        options=list(set(FAN_STATUS_MAP.values())),
    ),
)


ZONE_HUMIDITY_SENSORS = tuple(
    d for d in HUMIDITY_SENSORS if d.key == "indoor_humidity_controlling_sensor"
)
ZONE_TEMPERATURE_SENSORS = tuple(
    d for d in TEMPERATURE_SENSORS if d.key == "indoor_temperature_controlling_sensor"
)


class BaseAprilaireSensor(BaseAprilaireEntity, SensorEntity):
    """Base sensor entity for Aprilaire."""

    entity_description: AprilaireSensorDescription
    status_sensor_available_value: int | None = None
    status_sensor_exists_values: list[int]

    def __init__(
        self,
        coordinator: AprilaireCoordinator,
        description: AprilaireSensorDescription,
        unique_id: str,
    ) -> None:
        """Initialize a sensor for an Aprilaire device."""

        self.entity_description = description

        super().__init__(coordinator, unique_id)

    @property
    def exists(self) -> bool:
        """Return True if the sensor exists."""

        if self.entity_description.status_key is None:
            return True

        return (
            self.coordinator.data.get(self.entity_description.status_key)
            in self.status_sensor_exists_values
        )

    @property
    @override
    def available(self) -> bool:
        """Return True if the sensor is available."""

        if self.entity_description.status_key is None or self.status_sensor_available_value is None:
            return super().available

        if not super().available:
            return False

        return (
            self.coordinator.data.get(self.entity_description.status_key)
            == self.status_sensor_available_value
        )

    @property
    @override
    def native_value(self) -> StateType:
        """Return the value reported by the sensor."""

        return cast(StateType, self.coordinator.data.get(self.entity_description.value_key))


class AprilaireHumiditySensor(BaseAprilaireSensor):
    """Humidity sensor entity for Aprilaire."""

    status_sensor_available_value = 0
    status_sensor_exists_values = [0, 1, 2, 4]


class AprilaireTemperatureSensor(BaseAprilaireSensor):
    """Temperature sensor entity for Aprilaire."""

    status_sensor_available_value = 0
    status_sensor_exists_values = [0, 1, 2, 4]

    @property
    @override
    def suggested_display_precision(self) -> int | None:
        """Return the suggested number of decimal digits for display."""
        if self.unit_of_measurement == UnitOfTemperature.CELSIUS:
            return 1

        return 0


class AprilaireStatusSensor(BaseAprilaireSensor):
    """Status sensor entity for Aprilaire."""

    status_sensor_exists_values = [1, 2]
    entity_description: AprilaireStatusSensorDescription

    @property
    @override
    def native_value(self) -> StateType:
        """Return the value reported by the sensor mapped to the status option."""

        raw_value = super().native_value

        return self.entity_description.status_map.get(raw_value)


class AprilaireZoneCountSensor(BaseAprilaireEntity, SensorEntity):
    """Diagnostic sensor reporting 6000-Series Zone System Settings (spec 1.10)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:home-group"

    def __init__(self, coordinator: AprilaireCoordinator, unique_id: str) -> None:
        """Initialize the zone count diagnostic sensor."""
        self.entity_description = SensorEntityDescription(
            key="zone_count",
            translation_key="zone_count",
        )
        super().__init__(coordinator, unique_id)

    @property
    @override
    def native_value(self) -> int | None:
        """Return the number of configured zones on the 6000-Series Hub."""
        val = self.coordinator.data.get(Attribute.ZONE_COUNT)
        return int(val) if val is not None else None

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the location from (8, 4).

        The DAT limits from (1, 10) are left out: pyaprilaire 0.10.1 reads
        them from bytes 8 and 10, but the 6003 keeps them as setting indexes
        in bytes 7 and 8, so the values were wrong.
        """
        return {
            "location": self.coordinator.data.get(Attribute.LOCATION),
        }
