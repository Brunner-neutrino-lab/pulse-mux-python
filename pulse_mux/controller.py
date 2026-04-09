"""
pulse_mux/controller.py

High-level controller for the 96-channel IV-Pulse MUX.

Wraps the driver with:
  - select(channel)          — activate one channel for IV or pulse acquisition
  - sweep(channels, callback) — iterate over a list of channels, calling a
                                 measurement callback at each
  - zero()                    — all relays off
  - bypass_on() / bypass_off()
  - read_temperature()

Channel numbering: 1–96 (firmware convention).
"""

import time
from typing import Callable

from .driver import MuxDriver, MAX_CHANNEL


class MuxController:
    """
    High-level controller for the 96-channel IV-Pulse MUX.

    Parameters
    ----------
    port : str
        Serial port, e.g. "COM6" or "/dev/ttyACM0".
    mode : str
        "hardware" or "simulation".
    """

    # ------------------------------------------------------------------
    # Plugin interface (for future DAQ auto-discovery)
    # ------------------------------------------------------------------
    MODULE_NAME  = "IV_PULSE_MUX"
    DEVICE_NAME  = "ETS 96-Channel IV-Pulse MUX"
    CONFIG_FIELDS = [
        {"key": "port", "label": "Serial Port", "type": "str", "default": "COM6"},
        {"key": "mode", "label": "Mode",         "type": "choice",
         "default": "simulation", "choices": ["simulation", "hardware"]},
    ]

    def __init__(self, port: str = "COM6", mode: str = "simulation"):
        self._drv = MuxDriver(port=port, mode=mode)
        # Progress callback: fn(step, total)
        self.on_progress: Callable | None = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self):
        self._drv.connect()

    def disconnect(self):
        self._drv.zero()
        self._drv.disconnect()

    @property
    def mode(self) -> str:
        return self._drv.mode

    # ------------------------------------------------------------------
    # Single-channel operations
    # ------------------------------------------------------------------

    def select(self, channel: int, settle_s: float = 0.0):
        """
        Activate a single channel (bias + sense).  All other channels off.

        This is the normal call before each IV curve or pulse acquisition.

        Parameters
        ----------
        channel : int
            Target channel, 1–96.
        settle_s : float
            Optional relay settling delay after switching (s).
        """
        self._drv.activate(channel)
        if settle_s > 0:
            time.sleep(settle_s)

    def zero(self):
        """Deactivate all channels."""
        self._drv.zero()

    # ------------------------------------------------------------------
    # Bypass
    # ------------------------------------------------------------------

    def bypass_on(self):
        """Activate the bypass line (routes around relay matrix)."""
        self._drv.bypass_on()

    def bypass_off(self):
        """Deactivate the bypass line."""
        self._drv.bypass_off()

    # ------------------------------------------------------------------
    # Temperature
    # ------------------------------------------------------------------

    def read_temperature(self, n_samples: int = 3) -> list[float]:
        """
        Read the Arduino die temperature.

        Parameters
        ----------
        n_samples : int
            Number of 1-second samples to collect.

        Returns
        -------
        list of float — temperatures in Kelvin.
        """
        return self._drv.read_temperature(n_samples=n_samples)

    # ------------------------------------------------------------------
    # Multi-channel sweep
    # ------------------------------------------------------------------

    def sweep(self,
              channels: list[int],
              callback: Callable[[int], None],
              settle_s: float = 0.05,
              zero_after: bool = True) -> list[int]:
        """
        Iterate over a list of channels, activating each in turn and calling
        callback(channel) at each step.

        Parameters
        ----------
        channels : list[int]
            Ordered list of channel numbers to visit.
        callback : Callable[[int], None]
            Called after the channel is activated (and settle_s has elapsed).
            Do your IV sweep / pulse acquisition here.
        settle_s : float
            Relay settling delay after each channel switch (s).
        zero_after : bool
            If True, zero all relays after the sweep completes.

        Returns
        -------
        list of channels actually visited (same as input unless interrupted).
        """
        visited = []
        total   = len(channels)
        for step, ch in enumerate(channels):
            self.select(ch, settle_s=settle_s)
            callback(ch)
            visited.append(ch)
            if self.on_progress is not None:
                self.on_progress(step + 1, total)

        if zero_after:
            self._drv.zero()

        return visited

    # ------------------------------------------------------------------
    # State inspection
    # ------------------------------------------------------------------

    def active_channel(self) -> int | None:
        """
        Return the currently active channel (1–96), or None if no channel
        (or more than one) is active.

        Determined from bias relay state; only meaningful in simulation mode
        or after an `activate` command with no subsequent fine-grained changes.
        """
        state = self._drv.channel_state()
        active = [i + 1 for i, on in enumerate(state["bias"]) if on]
        if len(active) == 1:
            return active[0]
        return None

    def dump_state(self) -> list[int]:
        """Return shift-register state as 4 hex words (one per board)."""
        return self._drv.dump_state()

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *_):
        self.disconnect()
