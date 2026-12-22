"""DTO for a ridehailing vehicle charging session."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from simpy import Event

    from simulation.context.simulation_context import SimulationContext
    from simulation.infrastructure.charging_stations.charging_station import (
        ChargingStation,
    )
    from simulation.vehicle.ride_hailing_vehicle import RideHailingVehicle


@dataclass(slots=True)
class ChargingSession:
    """Data class representing a charging session."""

    destination: str
    start_time: float
    estimated_arrival_time: float
    scheduled_time: float | None
    charging_duration: float
    vehicle: RideHailingVehicle
    charging_station: ChargingStation
    arrival_at_cs_checkpoint: Event
    pre_queuing_checkpoint: Event
    pre_charging_checkpoint: Event

    finished: Event = None  # type: ignore[assignment]

    # Results
    waiting_time: float | None = None
    kWh_charged: float | None = None
    estimated_completion_time: float | None = None

    @classmethod
    def create(
        cls,
        sim: SimulationContext,
        vehicle: RideHailingVehicle,
        charging_station: ChargingStation,
        scheduled_time: float | None = None,
    ) -> ChargingSession:
        """Create a charging session.

        The drive to the station starts at the destination of the vehicle's current session.
        A parked vehicle starts now, from its position.

        Parameters
        ----------
        sim : SimulationContext
            Simulation context.
        vehicle : RideHailingVehicle
            Vehicle to charge.
        charging_station : ChargingStation
            Target charging station.
        scheduled_time : float or None
            Reserved timeslot start time.

        Returns
        -------
        ChargingSession
        """
        distance = vehicle.destination << charging_station.centre
        departure_time = max(sim.env.now, vehicle.estimated_completion_time)
        estimated_arrival_time = departure_time + vehicle.calculate_travel_time(
            distance
        )

        charging_duration = (
            (
                vehicle.energy_system.capacity
                - vehicle.energy_system.predicted_energy
                + vehicle.energy_system.calculate_energy_required(distance)
            )
            / charging_station.power
            * 60
        )
        timeslot_end = charging_station.timeslot_end(scheduled_time)
        if timeslot_end is not None and scheduled_time is not None:
            slot_window = max(0.0, timeslot_end - scheduled_time)
            charging_duration = min(charging_duration, slot_window)

        return cls(
            destination=charging_station.location,
            start_time=sim.env.now,
            estimated_arrival_time=estimated_arrival_time,
            scheduled_time=scheduled_time,
            charging_duration=charging_duration,
            vehicle=vehicle,
            charging_station=charging_station,
            arrival_at_cs_checkpoint=sim.env.event(),
            pre_queuing_checkpoint=sim.env.event(),
            pre_charging_checkpoint=sim.env.event(),
            finished=sim.env.event(),
        )
