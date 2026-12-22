"""Unit tests for the ride-hailing base charging operations."""

from __future__ import annotations

import warnings
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from simulation.helper.configuration.configuration import (
    RideHailingBaseChargingOperationsConfig,
)
from simulation.operator.operations_management.operations import OperationsDependencies
from simulation.operator.operations_management.ridehailing_base_charging_operations import (
    RideHailingBaseChargingOperations,
)

pytestmark = pytest.mark.unit


class RegionStub:
    """Position known only by its region."""

    def __init__(self, region: str) -> None:
        self.region = region

    def get_region_id(self) -> str:
        return self.region


def test_charging_plan_picks_station_nearest_to_the_drop_off() -> None:
    # A vehicle's position changes only when a movement ends, so a driving one is still where that movement began
    stations = [
        SimpleNamespace(location=location, capacity=1, plugs=SimpleNamespace(users=[]))
        for location in ("cs_start", "cs_drop_off")
    ]
    infrastructure = SimpleNamespace(
        charging_stations=stations, get_locations=lambda: ["cs_start", "cs_drop_off"]
    )
    distance_matrix = pd.DataFrame(
        {"start": [500.0, 6000.0], "drop_off": [6000.0, 500.0]},
        index=["cs_start", "cs_drop_off"],
    )
    sim = Mock()
    sim.uid_manager.generate_uid.return_value = (1, "uid")
    sim.config.world.SPATIAL_RESOLUTION = 8
    config = RideHailingBaseChargingOperationsConfig(
        OPERATIONS_TYPE=RideHailingBaseChargingOperations,
        RECHARGE_THRESHOLD=[0.3] * 24,
        ALLOWED_QUEUE_SIZE=0,
        TIME_BETWEEN_OPERATIONS=15,
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        operations = RideHailingBaseChargingOperations(
            OperationsDependencies(
                sim=sim,
                operator=SimpleNamespace(charging_infrastructure=infrastructure),
                world=Mock(),
                operations_config=config,
                distance_matrix=distance_matrix,
            )
        )
    driving = SimpleNamespace(
        position=RegionStub("start"),
        destination=RegionStub("drop_off"),
        energy_system=SimpleNamespace(has_enough_energy=lambda **_: True),
    )

    plan = operations.calculate_charging_plan([driving])

    [[(origin, *_, station, vehicle)]] = plan
    assert (origin, station.location, vehicle) == ("drop_off", "cs_drop_off", driving)
