"""Central planner that assigns the vehicles of all fleets to shared charging stations."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

from simpy import AnyOf

from simulation.helper.simulation_base import SimulationBase
from simulation.infrastructure.charging_stations.virtual_charging_infrastructure import (
    VirtualChargingInfrastructure,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from simpy import Event

    from simulation.context.simulation_context import SimulationContext
    from simulation.helper.configuration.configuration import (
        CentralChargingPlannerConfig,
    )
    from simulation.helper.types import RegionId
    from simulation.infrastructure.charging_stations.charging_infrastructure import (
        ChargingInfrastructure,
    )
    from simulation.operator.data_transfer_object import ChargingSession
    from simulation.world.markets.interfaces.charging_plan_participant_interface import (
        ChargingAllocation,
        ChargingPlanParticipantInterface,
    )


class CentralChargingPlanner(SimulationBase):
    """Social planner benchmark for shared charging infrastructure.

    Fleets stay separate operators, but hand their charging decision to this entity.
    In every planning round each participating fleet reports the vehicles it wants to charge.
    The planner pools them, treats them as one large fleet and solves a single
    vehicle-to-station assignment over the shared infrastructure.
    Each fleet then receives and executes the part of the plan that concerns its own vehicles.

    The plan is myopic: a round only looks at the current state and does not anticipate later rounds.

    Parameters
    ----------
    sim : SimulationContext
        Simulation context.
    charging_infrastructure : ChargingInfrastructure
        The physical infrastructure shared by the participating fleets.
    planner_config : CentralChargingPlannerConfig
        Planning interval, assignment algorithm and its parameters.
    """

    __slots__ = (
        "_algo",
        "_charging_infrastructure",
        "_config",
        "_env",
        "_last_plan",
        "_participants",
        "_sim",
        "_virtual_charging_infrastructure",
        "plan_announced",
    )

    def __init__(
        self,
        sim: SimulationContext,
        charging_infrastructure: ChargingInfrastructure,
        planner_config: CentralChargingPlannerConfig,
    ) -> None:
        super().__init__(sim)
        self._sim = sim
        self._env = sim.env
        self._config = planner_config
        self._charging_infrastructure = charging_infrastructure
        self._participants: list[ChargingPlanParticipantInterface] = []
        self._virtual_charging_infrastructure: VirtualChargingInfrastructure | None = (
            None
        )
        self._last_plan: dict[str, Any] = {}

        # The assignment algorithms were written for a single operator and read their
        # parameters from `operator.operations.config`. The planner has no operator, so
        # it presents its own config in that shape.
        self._algo = planner_config.CHARGING_ALGORITHM_TYPE(
            sim, SimpleNamespace(operations=SimpleNamespace(config=planner_config))
        )

        self.plan_announced = self._env.event()

        self._env.process(self.run())

    @property
    def participants(self) -> list[ChargingPlanParticipantInterface]:
        """Fleets that delegate their charging decision to this planner."""
        return self._participants

    @property
    def last_plan(self) -> dict[str, Any]:
        """Summary of the most recent planning round, empty before the first one."""
        return self._last_plan

    def register_participant(
        self, participant: ChargingPlanParticipantInterface
    ) -> int:
        """Register a fleet with the planner.

        Parameters
        ----------
        participant : ChargingPlanParticipantInterface
            Fleet operations that delegate their charging decision.

        Returns
        -------
        int
            Assigned participant identifier.
        """
        self._participants.append(participant)
        return len(self._participants) - 1

    def run(self) -> Generator[Event, None, None]:
        """Plan charging for all participants once per planning interval.

        Yields
        ------
        Event
            Timeout until the next planning round.
        """
        # The planner's own view of the infrastructure: real occupancy, plus the
        # vehicles it has already sent out that have not arrived yet.
        self._virtual_charging_infrastructure = VirtualChargingInfrastructure(
            sim=self._sim,
            charging_infrastructure=self._charging_infrastructure,
            lookahead=None,
            use_virtual_cs=True,
        )

        if self._config.PLANNING_START > 0:
            yield self._env.timeout(self._config.PLANNING_START)

        while True:
            yield self._env.timeout(self._config.PLANNING_INTERVAL)
            self.plan()

    def plan(self) -> None:
        """Run one planning round: collect demand, solve jointly, hand out the plan."""
        assert self._virtual_charging_infrastructure is not None

        owner: dict[int, int] = {}
        vehicles = []
        demand_per_participant: dict[int, int] = {}
        for participant_id, participant in enumerate(self._participants):
            demand = participant.report_charging_demand()
            demand_per_participant[participant_id] = len(demand)
            for vehicle in demand:
                owner[vehicle.id] = participant_id
                vehicles.append(vehicle)

        plan_per_participant: dict[int, list[ChargingAllocation]] = {
            participant_id: [] for participant_id in range(len(self._participants))
        }
        if vehicles:
            allocations: list[ChargingAllocation] = (
                self._algo.generate_charging_allocation(
                    vehicles, self._virtual_charging_infrastructure.charging_stations
                )
            )
            for allocation in allocations:
                plan_per_participant[owner[allocation["vehicle"].id]].append(allocation)

        for participant_id, participant_plan in plan_per_participant.items():
            if not participant_plan:
                continue
            sessions = self._participants[participant_id].execute_charging_plan(
                participant_plan
            )
            for session in sessions:
                self._block_capacity(session)
                self._env.process(self._release_capacity_after_arrival(session))

        self._last_plan = {
            "time": self._env.now,
            "demand": demand_per_participant,
            "allocated": {
                participant_id: len(participant_plan)
                for participant_id, participant_plan in plan_per_participant.items()
            },
        }
        log = self.logger.info if vehicles else self.logger.debug
        log(
            "Central charging plan: demand per fleet %s, allocated per fleet %s",
            self._last_plan["demand"],
            self._last_plan["allocated"],
        )

        self.plan_announced.succeed(self._last_plan)
        self.plan_announced = self._env.event()

    def _block_capacity(self, session: ChargingSession) -> None:
        # a vehicle on its way occupies a slot the real station does not know about yet
        self._shift_capacity(session.destination, -1)

    def _release_capacity_after_arrival(
        self, session: ChargingSession
    ) -> Generator[Event, Any, None]:
        # once the vehicle queues or plugs in (or the session is over because the task
        # was aborted), the real station accounts for it and the virtual block is lifted
        yield AnyOf(
            self._env,
            [
                session.pre_queuing_checkpoint,
                session.pre_charging_checkpoint,
                session.finished,
            ],
        )
        self._shift_capacity(session.destination, 1)

    def _shift_capacity(self, location: RegionId, delta: int) -> None:
        assert self._virtual_charging_infrastructure is not None
        # without a lookahead the availability is a plain location -> capacity mapping
        availability = cast(
            "dict[RegionId, int]",
            self._virtual_charging_infrastructure.get_available_capacity(),
        )
        availability[location] += delta
        self._virtual_charging_infrastructure.update(availability=availability)
