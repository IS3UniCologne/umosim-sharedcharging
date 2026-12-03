"""Internal Combustion System Module."""

from __future__ import annotations

from typing import TYPE_CHECKING

from simulation.vehicle.energy_system.base_energy_system import EnergySystem

if TYPE_CHECKING:
    from collections.abc import Generator

    from simpy import Event

    from simulation.context.simulation_context import SimulationContext
    from simulation.helper.configuration.configuration import VehicleConfig


class InternalCombustionSystem(EnergySystem):
    """
    Energy system for Internal Combustion Engine Vehicles.

    Parameters
    ----------
    sim : SimulationContext
        The simulation context.
    vehicle_config : VehicleConfig
        The vehicle configuration.
    """

    def __init__(self, sim: SimulationContext, vehicle_config: VehicleConfig) -> None:
        super().__init__(sim, vehicle_config)
        if hasattr(vehicle_config, "EV_RELATIVE_ENERGY_CONSUMPTION"):
            self._energy_consumption = (
                vehicle_config.ENERGY_CONSUMPTION_PER_KM
                * vehicle_config.EV_RELATIVE_ENERGY_CONSUMPTION
            )
            self.logger.debug(
                "Adjusted ICE consumption to %s based on relative factor",
                self._energy_consumption,
            )

    @property
    def fuel_level(self) -> float:
        """Return the current fuel level."""
        return self.current_energy_absolute

    def consume_for_distance(self, distance: float) -> float:
        """
        Consume fuel for a given distance.

        Parameters
        ----------
        distance : float
            Distance traveled in meters.

        Returns
        -------
        float
            Amount of fuel consumed in liters.
        """
        from simulation.helper.exceptions import EnergyDepletedError

        consumed = self.calculate_energy_required(distance)
        self._current_energy -= consumed
        if self._current_energy < 0:
            deficit = -self._current_energy
            self._current_energy = 0.0
            raise EnergyDepletedError(
                f"Fuel depleted after traveling {distance}m. Deficit: {deficit:.2f} L."
            )

        self._lifetime_energy_consumed += consumed
        self._lifetime_emissions += (distance / 1000) * self._co2_per_km

        self.logger.debug(
            "Consumed %s l of fuel for %s meters. Remaining: %s l (%.2f%%)",
            consumed,
            distance,
            self.current_energy_absolute,
            self.current_energy_relative * 100,
        )
        return consumed

    def refill(self, amount: float, duration: float) -> Generator[Event]:
        """
        Refuel the tank.

        Parameters
        ----------
        amount : float
            Amount of fuel to add in liters.
        duration : float
            Duration of the refueling process in minutes.

        Yields
        ------
        simpy.Event
            Simpy timeout event for the refueling duration.
        """
        if amount <= 0:
            amount = self._capacity - self._current_energy

        self.logger.debug("Refueling %s fuel over %s minutes", amount, duration)
        yield self._env.timeout(duration)
        self._current_energy += amount
        if self._current_energy > self._capacity:
            self._current_energy = self._capacity

        self.logger.debug("Refueling complete. Current fuel: %s", self._current_energy)
