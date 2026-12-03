"""Ride-hailing charging operations that delegate the charging decision to a central planner."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pandas as pd
from simpy import AnyOf

from simulation.operator.data_transfer_object import ChargingSession
from simulation.operator.operations_management.ride_hailing_operations import (
    RideHailingOperations,
)
from simulation.world.markets.interfaces.charging_plan_participant_interface import (
    ChargingPlanParticipantInterface,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from simpy import Event

    from simulation.operator.operations_management.operations import (
        OperationsDependencies,
    )
    from simulation.vehicle.ride_hailing_vehicle import RideHailingVehicle
    from simulation.world.markets.interfaces.charging_plan_participant_interface import (
        ChargingAllocation,
    )


class RideHailingCentrallyPlannedChargingOperations(
    RideHailingOperations, ChargingPlanParticipantInterface
):
    """Charging operations of a fleet that cooperates with a central planner.

    The fleet makes no charging decision of its own. It reports the vehicles below its
    recharge threshold to the planner of its charging infrastructure and sends its
    vehicles wherever the joint plan says. Sessions are still executed and recorded
    per fleet, so fleets remain comparable to the competitive setups.
    """

    def __init__(self, deps: OperationsDependencies) -> None:
        super().__init__(deps)

        planner = self._operator.charging_infrastructure.planner
        if planner is None:
            raise ValueError(
                "RideHailingCentrallyPlannedChargingOperations requires a charging "
                "infrastructure with a PLANNER_CONFIG."
            )
        self._planner = planner
        self._planner_participant_id = planner.register_participant(self)

        self._recharge_threshold = self._config.RECHARGE_THRESHOLD
        self._job_transactions: list[dict[str, Any]] = []

    @property
    def planner_participant_id(self) -> int:
        """Identifier of this fleet at the central planner."""
        return self._planner_participant_id

    @property
    def job_transactions(self) -> pd.DataFrame:  # noqa: D102
        return pd.DataFrame(self._job_transactions)

    def execute(self) -> Generator[Event, None, None]:
        """Do nothing: the planner decides when to plan and calls back into this fleet.

        Yields
        ------
        Event
            A single zero-length timeout, to satisfy the operations process contract.
        """
        yield self._env.timeout(0)

    def report_charging_demand(self) -> list[RideHailingVehicle]:
        """Return all vehicles of this fleet below its recharge threshold."""
        return self._operator.fleet.mark_vehicles_to_be_charged(
            self._recharge_threshold
        )

    def execute_charging_plan(
        self, allocations: list[ChargingAllocation]
    ) -> list[ChargingSession]:
        """Start a charging session for every vehicle of this fleet in the plan."""
        sessions: list[ChargingSession] = []
        for allocation in allocations:
            session = ChargingSession.create(
                sim=self._sim,
                vehicle=allocation["vehicle"],
                charging_station=allocation["charging_station"],
            )
            self._env.process(self._track_session(session))
            self._env.process(self._execute_autonomous_charging_session(session))
            sessions.append(session)

        self.logger.debug("Charging sessions started: %s.", len(sessions))
        return sessions

    def _track_session(self, session: ChargingSession) -> Generator[AnyOf, Any, None]:
        yield AnyOf(self._env, [session.finished, self._world.simulation_finished])
        self._job_transactions.append(
            {
                "start_time": session.start_time,
                "estimated_arrival_time": session.estimated_arrival_time,
                "scheduled_time": session.scheduled_time,
                "end_time": self._env.now,
                "vehicle": session.vehicle.uid,
                "fleet": session.vehicle.fleet.uid,
                "charging_station": session.charging_station.location,
                "waiting_time": session.waiting_time,
                "charging_duration": session.charging_duration,
                "estimated_completion_time": session.estimated_completion_time,
                "kWh_charged": session.kWh_charged,
            }
        )
