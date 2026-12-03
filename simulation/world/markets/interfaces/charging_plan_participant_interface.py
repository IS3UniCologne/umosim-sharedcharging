"""Interface for fleets that delegate their charging decisions to a central planner."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from simulation.infrastructure.charging_stations.virtual_charging_station import (
        VirtualChargingStation,
    )
    from simulation.operator.data_transfer_object import ChargingSession
    from simulation.vehicle.ride_hailing_vehicle import RideHailingVehicle


class ChargingAllocation(TypedDict):
    """One vehicle sent to one charging station."""

    vehicle: RideHailingVehicle
    charging_station: VirtualChargingStation


class ChargingPlanParticipantInterface(ABC):
    """Fleet side of the central charging planner.

    A participant is transparent about its charging demand and executes whatever
    part of the joint plan concerns its own vehicles.
    """

    @abstractmethod
    def report_charging_demand(self) -> list[RideHailingVehicle]:
        """Return the vehicles this fleet wants to charge right now."""

    @abstractmethod
    def execute_charging_plan(
        self, allocations: list[ChargingAllocation]
    ) -> list[ChargingSession]:
        """Send the given vehicles of this fleet to their assigned stations.

        Parameters
        ----------
        allocations : list of ChargingAllocation
            The part of the joint plan that concerns this fleet.

        Returns
        -------
        list of ChargingSession
            The sessions that were started, so the planner can follow them.
        """
