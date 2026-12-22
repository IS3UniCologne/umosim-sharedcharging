"""Unit tests for the random-mode nearest-vehicle choice model."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from simulation.agent.user.choice_model.choice_model_interface import (
    ChoiceModelDependencies,
)
from simulation.agent.user.choice_model.random_nearest_vehicle_choice_model import (
    RandomModeNearestVehicleChoiceModel,
)
from simulation.helper.enums import OperatorMode

pytestmark = pytest.mark.unit


class PointStub:
    """Position on a straight line."""

    def __init__(self, offset_m: float) -> None:
        self.offset_m = offset_m

    def __lshift__(self, other: PointStub) -> float:
        return abs(self.offset_m - other.offset_m)


class AlternativeStub:
    """Ride-hailing alternative whose vehicle becomes free at its destination."""

    def __init__(self, position_m: float, destination_m: float) -> None:
        self.vehicle = SimpleNamespace(
            position=PointStub(position_m), destination=PointStub(destination_m)
        )
        self.operator = SimpleNamespace(mode=OperatorMode.RIDE_HAILING)


def test_ranks_a_driving_vehicle_by_its_drop_off() -> None:
    # A vehicle's position changes only when a movement ends, so a driving one is still where that movement began
    parked = AlternativeStub(position_m=1000, destination_m=1000)
    driving = AlternativeStub(position_m=300, destination_m=1800)
    sim = Mock()
    sim.uid_manager.generate_uid.return_value = (1, "uid")
    sim.random_manager.get_rng.return_value = np.random.default_rng(0)
    model = RandomModeNearestVehicleChoiceModel(
        ChoiceModelDependencies(sim=sim, choice_model_config=Mock())
    )
    user = SimpleNamespace(position=PointStub(0))
    browser = SimpleNamespace(transportation_alternatives=[parked, driving])

    probabilities = model.calculate_choice_probabilities(user, browser)

    assert probabilities == {parked: 1.0, driving: 0.0}
