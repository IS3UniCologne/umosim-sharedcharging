"""Unit tests for the charging session of a ride-hailing vehicle."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from simulation.helper.configuration.configuration import VehicleConfig
from simulation.helper.enums import AutonomyType, PropulsionType, VehicleType
from simulation.operator.data_transfer_object.charging_session import ChargingSession
from simulation.vehicle.energy_system.battery_system import BatterySystem

pytestmark = pytest.mark.unit


class PointStub:
    """Position on a straight line."""

    def __init__(self, offset_m: float) -> None:
        self.offset_m = offset_m

    def __lshift__(self, other: PointStub) -> float:
        return abs(self.offset_m - other.offset_m)


def sim_at(now_min: float) -> Mock:
    sim = Mock()
    sim.uid_manager.generate_uid.return_value = (1, "uid")
    sim.env.now = now_min
    return sim


def vehicle_with_30_kwh(
    position: PointStub, destination: PointStub, estimated_completion_time_min: float
) -> SimpleNamespace:
    """Vehicle that drives 500 m per minute with 30 of 50 kWh, using 0.2 kWh per km."""
    config = VehicleConfig(
        VELOCITY_KMH=30,
        MAX_AVAILABLE_SEATS=4,
        VEHICLE_TYPE=VehicleType.CAR,
        AUTONOMY_TYPE=AutonomyType.AUTONOMOUS,
        PROPULSION_TYPE=PropulsionType.BATTERY_ELECTRIC,
        ENERGY_CONSUMPTION_PER_KM=0.2,
        ENERGY_CAPACITY=50.0,
        INITIAL_CHARGE_RATIO=0.6,
        PRICE_PER_TRIP=0,
    )
    return SimpleNamespace(
        position=position,
        destination=destination,
        estimated_completion_time=estimated_completion_time_min,
        energy_system=BatterySystem(sim_at(0), config),
        velocity=500.0,
        calculate_travel_time=lambda distance: distance / 500,
    )


# 1 kWh per minute, 1000 m past the drop-off
STATION = SimpleNamespace(
    centre=PointStub(7000), power=60.0, location="cs", timeslot_end=lambda _: None
)


def test_driving_vehicle_counts_from_the_end_of_its_trip() -> None:
    # A vehicle's position changes only when a movement ends, so a driving one is still where that movement began
    vehicle = vehicle_with_30_kwh(
        PointStub(0), PointStub(6000), estimated_completion_time_min=20
    )
    vehicle.energy_system.predicted_energy = 25.0

    session = ChargingSession.create(sim_at(5), vehicle, STATION)

    assert session.estimated_arrival_time == pytest.approx(22)
    # 50 kWh capacity, 25 kWh left at the drop-off, 0.2 kWh to drive to the station
    assert session.charging_duration == pytest.approx(25.2)


def test_parked_vehicle_starts_now() -> None:
    # A parked vehicle has no estimated completion time and no predicted energy
    position = PointStub(6000)
    vehicle = vehicle_with_30_kwh(position, position, estimated_completion_time_min=0)

    session = ChargingSession.create(sim_at(30), vehicle, STATION)

    assert session.estimated_arrival_time == pytest.approx(32)
    assert session.charging_duration == pytest.approx(20.2)
