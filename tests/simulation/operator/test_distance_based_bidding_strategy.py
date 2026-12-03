"""Unit tests for the distance-based bidding strategy of shared charging auctions."""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

from simulation.operator.operations_management.algorithms.distance_based_bidding_strategy import (
    get_bid,
)
from simulation.operator.ride_hailing_fleet import RideHailingFleet

pytestmark = pytest.mark.unit


class RegionStub:
    """Position known only by its region."""

    def __init__(self, region: str) -> None:
        self.region = region

    def get_region_id(self) -> str:
        return self.region


class FleetStub(RideHailingFleet):
    """Ride-hailing fleet whose listed vehicles all need charging."""

    def __init__(self, vehicles: list[SimpleNamespace]) -> None:
        self._stubs = vehicles

    def mark_vehicles_to_be_charged(
        self, state_of_charge_threshold: list[float]
    ) -> list[SimpleNamespace]:
        return self._stubs


def test_bids_at_the_station_nearest_to_the_drop_off() -> None:
    # A vehicle's position changes only when a movement ends, so a driving one is still where that movement began
    driving = SimpleNamespace(
        uid="driving", position=RegionStub("start"), destination=RegionStub("drop_off")
    )
    distance_matrix = pd.DataFrame(
        {"start": [500.0, 6000.0], "drop_off": [6000.0, 500.0]},
        index=["cs_start", "cs_drop_off"],
    )

    bids = get_bid(
        operator_reference=SimpleNamespace(fleet=FleetStub([driving])),
        auctioned_timeslot=0,
        auctioned_capacity={"cs_start": 1, "cs_drop_off": 1},
        bid_default=1.0,
        bid_decay=0.0001,
        random_overbidding=False,
        overbid_prob=0.5,
        participant_id=7,
        # Hourly thresholds, as RECHARGE_THRESHOLD gives them
        state_of_charge_threshold=[0.3] * 24,
        distance_matrix=distance_matrix,
    )

    assert bids is not None
    assert list(bids) == ["cs_drop_off"]
