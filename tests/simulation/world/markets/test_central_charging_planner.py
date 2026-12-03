"""tests for the central charging planner (social planner benchmark)."""

from __future__ import annotations

from itertools import count
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, ClassVar
from unittest.mock import Mock

import h3
import pytest
import simpy

from simulation.helper.configuration.configuration import (
    CentralChargingPlannerConfig,
    ChargingInfrastructureConfig,
    SharedChargingAuctionConfig,
)
from simulation.infrastructure.charging_stations.charging_infrastructure import (
    ChargingInfrastructure,
)
from simulation.world.markets.shared_charging_auction import SharedChargingAuction

if TYPE_CHECKING:
    from collections.abc import Generator

    from simulation.world.markets.central_charging_planner import CentralChargingPlanner

pytestmark = pytest.mark.unit

LOCATIONS = ["871f18b25ffffff", "871f18865ffffff"]
CAPACITY = 20
INTERVAL = 15


class FakeAlgorithm:
    """Sends every vehicle to the first station and remembers what it was asked."""

    calls: ClassVar[list[tuple[list[Any], list[Any]]]] = []

    def __init__(self, sim: object, operator: object) -> None:
        self.operator = operator

    def generate_charging_allocation(
        self, vehicles: list[Any], stations: list[Any]
    ) -> list[dict[str, Any]]:
        FakeAlgorithm.calls.append((list(vehicles), list(stations)))
        return [dict(vehicle=v, charging_station=stations[0]) for v in vehicles]


class FakeFleet:
    """Participant reporting a fixed set of vehicles once, then nothing."""

    def __init__(self, env: simpy.Environment, vehicles: list[Any]) -> None:
        self._env = env
        self._vehicles = vehicles
        self.received: list[dict[str, Any]] = []
        self.sessions: list[Any] = []

    def report_charging_demand(self) -> list[Any]:
        vehicles, self._vehicles = self._vehicles, []
        return vehicles

    def execute_charging_plan(self, allocations: list[dict[str, Any]]) -> list[Any]:
        self.received.extend(allocations)
        sessions = [
            SimpleNamespace(
                destination=a["charging_station"].location,
                pre_queuing_checkpoint=self._env.event(),
                pre_charging_checkpoint=self._env.event(),
                finished=self._env.event(),
            )
            for a in allocations
        ]
        self.sessions.extend(sessions)
        return sessions


def make_sim() -> Mock:
    sim = Mock()
    sim.env = simpy.Environment()
    ids = count()
    sim.uid_manager.generate_uid.side_effect = lambda cls: (
        (i := next(ids)),
        f"{cls.__name__}_{i}",
    )
    sim.log_manager.get_uid_logger.return_value = Mock()
    sim.config.world.SPATIAL_RESOLUTION = 7
    sim.geo_env.get_centroid.side_effect = h3.cell_to_latlng
    return sim


def make_infrastructure(sim: Mock, **overrides: object) -> ChargingInfrastructure:
    defaults: dict[str, Any] = dict(
        NUMBER_OF_CHARGING_STATIONS=len(LOCATIONS),
        LOCATIONS=LOCATIONS,
        CHARGING_STATION_POWER=[50.0],
        CHARGING_STATION_CAPACITY=[CAPACITY],
        CHARGING_STATION_QUEUE_SIZE=[99],
        CHARGING_STATION_PRICE_PROFILE=[0.43] * 24,
        PLANNER_CONFIG=CentralChargingPlannerConfig(
            PLANNING_INTERVAL=INTERVAL,
            CHARGING_ALGORITHM_TYPE=FakeAlgorithm,
            LOW_SOC_PENALTY=7,
        ),
    )
    defaults.update(overrides)
    return ChargingInfrastructure(sim, ChargingInfrastructureConfig(**defaults))


def vehicles(*ids: int) -> list[Any]:
    return [SimpleNamespace(id=i) for i in ids]


@pytest.fixture(autouse=True)
def _reset_algorithm_calls() -> None:
    FakeAlgorithm.calls = []


@pytest.fixture
def sim() -> Mock:
    return make_sim()


@pytest.fixture
def planner(sim: Mock) -> CentralChargingPlanner:
    planner = make_infrastructure(sim).planner
    assert planner is not None
    return planner


def planner_capacity(planner: CentralChargingPlanner, location: str) -> int:
    infra = planner._virtual_charging_infrastructure
    assert infra is not None
    return infra.get_charging_station_by_location(location).capacity


class TestSetup:
    def test_infrastructure_without_planner_config_has_no_planner(
        self, sim: Mock
    ) -> None:
        assert make_infrastructure(sim, PLANNER_CONFIG=None).planner is None

    def test_planner_and_auction_together_are_rejected(self, sim: Mock) -> None:
        auction = SharedChargingAuctionConfig(
            AUCTION_TYPE=SharedChargingAuction,
            AUCTION_START=0,
            AUCTION_END=1440,
            AUCTION_INTERVAL=15,
            TIMESLOT_DURATION=60,
            AUCTION_LOOKAHEAD=15,
        )
        with pytest.raises(ValueError, match="not both"):
            make_infrastructure(sim, AUCTION_CONFIG=auction)

    def test_algorithm_reads_penalty_from_planner_config(
        self, planner: CentralChargingPlanner
    ) -> None:
        algo = planner._algo
        assert algo.operator.operations.config.LOW_SOC_PENALTY == 7

    def test_participant_ids_follow_registration_order(
        self, sim: Mock, planner: CentralChargingPlanner
    ) -> None:
        assert planner.register_participant(FakeFleet(sim.env, [])) == 0
        assert planner.register_participant(FakeFleet(sim.env, [])) == 1


class TestPlanningRound:
    def test_demand_of_all_fleets_is_solved_as_one_problem(
        self, sim: Mock, planner: CentralChargingPlanner
    ) -> None:
        planner.register_participant(FakeFleet(sim.env, vehicles(1, 2)))
        planner.register_participant(FakeFleet(sim.env, vehicles(3)))

        sim.env.run(until=INTERVAL + 1)

        assert len(FakeAlgorithm.calls) == 1
        pooled, stations = FakeAlgorithm.calls[0]
        assert [v.id for v in pooled] == [1, 2, 3]
        assert [s.location for s in stations] == LOCATIONS

    def test_each_fleet_only_executes_its_own_vehicles(
        self, sim: Mock, planner: CentralChargingPlanner
    ) -> None:
        fleet_a = FakeFleet(sim.env, vehicles(1, 2))
        fleet_b = FakeFleet(sim.env, vehicles(3))
        planner.register_participant(fleet_a)
        planner.register_participant(fleet_b)

        sim.env.run(until=INTERVAL + 1)

        assert [a["vehicle"].id for a in fleet_a.received] == [1, 2]
        assert [a["vehicle"].id for a in fleet_b.received] == [3]
        assert planner.last_plan == {
            "time": INTERVAL,
            "demand": {0: 2, 1: 1},
            "allocated": {0: 2, 1: 1},
        }

    def test_no_demand_means_no_solve(
        self, sim: Mock, planner: CentralChargingPlanner
    ) -> None:
        fleet = FakeFleet(sim.env, [])
        planner.register_participant(fleet)

        sim.env.run(until=INTERVAL + 1)

        assert FakeAlgorithm.calls == []
        assert fleet.received == []
        assert planner.last_plan["allocated"] == {0: 0}

    def test_planning_repeats_every_interval(
        self, sim: Mock, planner: CentralChargingPlanner
    ) -> None:
        rounds: list[float] = []

        def listen() -> Generator[simpy.Event, dict[str, Any], None]:
            while True:
                plan = yield planner.plan_announced
                rounds.append(plan["time"])

        sim.env.process(listen())
        sim.env.run(until=3 * INTERVAL + 1)

        assert rounds == [INTERVAL, 2 * INTERVAL, 3 * INTERVAL]


class TestCapacityTracking:
    def test_vehicles_on_their_way_block_capacity_for_later_rounds(
        self, sim: Mock, planner: CentralChargingPlanner
    ) -> None:
        planner.register_participant(FakeFleet(sim.env, vehicles(1, 2)))
        planner.register_participant(FakeFleet(sim.env, vehicles(3)))

        sim.env.run(until=INTERVAL + 1)

        assert planner_capacity(planner, LOCATIONS[0]) == CAPACITY - 3
        assert planner_capacity(planner, LOCATIONS[1]) == CAPACITY

    @pytest.mark.parametrize(
        "checkpoint", ["pre_queuing_checkpoint", "pre_charging_checkpoint", "finished"]
    )
    def test_block_is_lifted_once_the_vehicle_arrived_or_gave_up(
        self, sim: Mock, planner: CentralChargingPlanner, checkpoint: str
    ) -> None:
        fleet = FakeFleet(sim.env, vehicles(1, 2))
        planner.register_participant(fleet)
        sim.env.run(until=INTERVAL + 1)

        getattr(fleet.sessions[0], checkpoint).succeed()
        sim.env.run(until=INTERVAL + 2)

        assert planner_capacity(planner, LOCATIONS[0]) == CAPACITY - 1
