"""
pulse_mux/driver.py

Serial driver for the ETS 96-Channel IV-Pulse Multiplexer.

Hardware
--------
Arduino Nano Every (ATmega4809) running iv-mux.ino (IVPULSEMUX build).
4 boards × 24 channels = 96 channels total.
Connected over USB-to-UART virtual COM port at 9600 baud.

Protocol
--------
Text commands terminated by '\\n'.  Responses end with "Command complete\\n"
or "Error in command\\n".  The firmware echoes each command before executing.

Command set (from serial-commands.md):
  a <ch>        Activate single channel — zeros all, sets bias + sense for <ch>
  b <ch> <s>    Set bias relay for <ch> to state s (1=on, 0=off), write immediately
  s <ch> <s>    Set sense relay for <ch> to state s (does NOT auto-write)
  w             Write current shift-register state to hardware
  z             Zero all relay states and write
  d             Dump state (4 hex words, one per board)
  t             Stream die temperature in Kelvin until any char received
  Y             Activate bypass line
  y             Deactivate bypass line

Channels are numbered 1–96.

Two modes
---------
"hardware"   — connects via pyserial
"simulation" — tracks relay state in software; no hardware needed
"""

import time
import threading

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

BAUD_RATE       = 9600
READ_TIMEOUT_S  = 5.0
CMD_TIMEOUT_S   = 10.0

BOARD_COUNT        = 4
CHANNELS_PER_BOARD = 24
MAX_CHANNEL        = BOARD_COUNT * CHANNELS_PER_BOARD   # 96

RESPONSE_OK  = "Command complete"
RESPONSE_ERR = "Error in command"


class MuxDriver:
    """
    Serial driver for the 96-channel IV-Pulse MUX.

    Parameters
    ----------
    port : str
        Serial port name, e.g. "COM6" or "/dev/ttyACM0".
    mode : str
        "hardware" or "simulation".
    """

    def __init__(self, port: str = "COM6", mode: str = "simulation"):
        if mode not in ("hardware", "simulation"):
            raise ValueError(f"mode must be 'hardware' or 'simulation', got {mode!r}")

        self._port      = port
        self._mode      = mode
        self._ser       = None
        self._connected = False
        self._lock      = threading.Lock()

        # Simulation state
        # _sim_bias[ch-1]  : bias relay state for channel ch (True=on)
        # _sim_sense[b]    : sense relay state for board b (True=on)
        # _sim_bypass      : bypass line state
        self._sim_bias   = [False] * MAX_CHANNEL
        self._sim_sense  = [False] * BOARD_COUNT
        self._sim_bypass = False

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    def connect(self):
        if self._connected:
            return
        if self._mode == "hardware":
            self._connect_hardware()
        self._connected = True

    def disconnect(self):
        if not self._connected:
            return
        if self._mode == "hardware":
            self._disconnect_hardware()
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def mode(self) -> str:
        return self._mode

    # ------------------------------------------------------------------
    # High-level commands
    # ------------------------------------------------------------------

    def activate(self, channel: int):
        """
        Activate a single channel: zero all relays, then enable bias + sense
        for <channel>.  This is the normal command for IV/pulse acquisition.

        Parameters
        ----------
        channel : int
            Channel number, 1–96.
        """
        self._validate_channel(channel)
        if self._mode == "hardware":
            self._send_command(f"a {channel}")
        else:
            self._sim_zero()
            self._sim_bias[channel - 1] = True
            board = (channel - 1) // CHANNELS_PER_BOARD
            self._sim_sense[board] = True

    def zero(self):
        """Deactivate all relays."""
        if self._mode == "hardware":
            self._send_command("z")
        else:
            self._sim_zero()

    def set_bias(self, channel: int, state: bool):
        """
        Set the bias relay for a single channel independently.

        The firmware writes to hardware immediately after this command.

        Parameters
        ----------
        channel : int   Channel 1–96.
        state : bool    True = energize, False = de-energize.
        """
        self._validate_channel(channel)
        s = 1 if state else 0
        if self._mode == "hardware":
            self._send_command(f"b {channel} {s}")
        else:
            self._sim_bias[channel - 1] = bool(state)

    def set_sense(self, channel: int, state: bool):
        """
        Set the sense relay for the board containing <channel>.

        In IV-Pulse Mux firmware this does NOT auto-write shift registers;
        follow with write() if needed (though sense is a direct GPIO and takes
        effect immediately on the iv_on_pin regardless).

        Parameters
        ----------
        channel : int   Any channel on the target board; 1–96.
        state : bool    True = enable, False = disable.
        """
        self._validate_channel(channel)
        s = 1 if state else 0
        if self._mode == "hardware":
            self._send_command(f"s {channel} {s}")
        else:
            board = (channel - 1) // CHANNELS_PER_BOARD
            self._sim_sense[board] = bool(state)

    def write(self):
        """Latch the current shift-register state to hardware."""
        if self._mode == "hardware":
            self._send_command("w")
        # simulation: state is always in sync

    def dump_state(self) -> list[int]:
        """
        Read the current shift-register state from the firmware.

        Returns
        -------
        list of 4 ints (one 32-bit word per board, hex-decoded).
        In simulation mode returns the reconstructed state.
        """
        if self._mode == "hardware":
            return self._dump_hardware()
        else:
            return self._sim_dump()

    def read_temperature(self, n_samples: int = 3, interval_s: float = 1.0) -> list[float]:
        """
        Read the ATmega4809 die temperature.

        The firmware streams one reading per second until any character is
        received.  This method collects n_samples readings, then stops the
        stream.

        Parameters
        ----------
        n_samples : int
            Number of readings to collect (default 3).
        interval_s : float
            Approximate sample interval on the firmware side (firmware does
            ~1 s per sample).

        Returns
        -------
        list of float  — temperature readings in Kelvin.
        """
        if self._mode == "hardware":
            return self._read_temperature_hardware(n_samples, interval_s)
        else:
            # Simulate MCU self-heating ~300 K
            return [300.0 + i * 0.1 for i in range(n_samples)]

    def bypass_on(self):
        """Activate bypass line (uppercase Y command — case-sensitive)."""
        if self._mode == "hardware":
            self._send_command("Y")
        else:
            self._sim_bypass = True

    def bypass_off(self):
        """Deactivate bypass line (lowercase y command — case-sensitive)."""
        if self._mode == "hardware":
            self._send_command("y")
        else:
            self._sim_bypass = False

    # ------------------------------------------------------------------
    # State inspection (simulation-friendly)
    # ------------------------------------------------------------------

    def channel_state(self) -> dict:
        """
        Return a snapshot of the current relay state.

        Returns
        -------
        dict with keys:
          "bias"   : list[bool]  — bias relay state, index 0 = channel 1
          "sense"  : list[bool]  — sense relay state per board, index 0 = board 0
          "bypass" : bool
        """
        if self._mode == "simulation":
            return {
                "bias":   list(self._sim_bias),
                "sense":  list(self._sim_sense),
                "bypass": self._sim_bypass,
            }
        # In hardware mode, reconstruct from dump_state
        words = self.dump_state()
        bias = []
        for b, w in enumerate(words):
            for bit in range(CHANNELS_PER_BOARD):
                bias.append(bool(w & (1 << bit)))
        return {
            "bias":   bias,
            "sense":  [None] * BOARD_COUNT,  # GPIO state not directly readable
            "bypass": None,
        }

    # ------------------------------------------------------------------
    # Hardware internals
    # ------------------------------------------------------------------

    def _connect_hardware(self):
        try:
            import serial
        except ImportError as e:
            raise ImportError(
                "pyserial not installed. Run: pip install pyserial"
            ) from e

        import serial as _serial
        self._ser = _serial.Serial(
            port     = self._port,
            baudrate = BAUD_RATE,
            bytesize = _serial.EIGHTBITS,
            parity   = _serial.PARITY_NONE,
            stopbits = _serial.STOPBITS_ONE,
            timeout  = READ_TIMEOUT_S,
        )
        # Give Arduino time to reset after DTR toggle on connect
        time.sleep(2.0)
        self._ser.reset_input_buffer()

    def _disconnect_hardware(self):
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None

    def _send_command(self, cmd: str) -> list[str]:
        """
        Send a command string and collect response lines until
        "Command complete" or "Error in command".

        Returns all response lines (excluding the echo and status line).

        Raises RuntimeError on error response or timeout.
        """
        with self._lock:
            self._ser.reset_input_buffer()
            self._ser.write((cmd + "\n").encode())
            return self._collect_response(cmd, CMD_TIMEOUT_S)

    def _collect_response(self, cmd: str, timeout_s: float) -> list[str]:
        """Read lines until terminal status line; return content lines."""
        lines   = []
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            raw = self._ser.readline()
            if not raw:
                continue
            line = raw.decode(errors="replace").strip()
            if not line:
                continue
            if line.startswith("Command:"):
                continue                      # firmware echo — skip
            if RESPONSE_OK in line:
                return lines
            if RESPONSE_ERR in line:
                raise RuntimeError(f"MUX firmware error for command {cmd!r}")
            lines.append(line)
        raise TimeoutError(f"Timeout waiting for response to {cmd!r}")

    def _dump_hardware(self) -> list[int]:
        lines = self._send_command("d")
        # Firmware prints 4 hex words, one per line, under "Dump"
        words = []
        for line in lines:
            line = line.strip()
            if line.lower() == "dump":
                continue
            try:
                words.append(int(line, 16))
            except ValueError:
                pass
        # Pad to 4 entries in case of short response
        while len(words) < BOARD_COUNT:
            words.append(0)
        return words[:BOARD_COUNT]

    def _read_temperature_hardware(self, n_samples: int,
                                    interval_s: float) -> list[float]:
        with self._lock:
            self._ser.reset_input_buffer()
            self._ser.write(b"t\n")
            temps  = []
            deadline = time.monotonic() + (n_samples + 2) * (interval_s + 1)
            while time.monotonic() < deadline and len(temps) < n_samples:
                raw = self._ser.readline()
                if not raw:
                    continue
                line = raw.decode(errors="replace").strip()
                if not line or line.startswith("Command"):
                    continue
                try:
                    temps.append(float(line))
                except ValueError:
                    pass
            # Send any character to stop the temperature loop
            self._ser.write(b"x")
            # Drain until "Command complete"
            deadline2 = time.monotonic() + 5.0
            while time.monotonic() < deadline2:
                raw = self._ser.readline()
                if not raw:
                    break
                if RESPONSE_OK in raw.decode(errors="replace"):
                    break
            return temps

    # ------------------------------------------------------------------
    # Simulation helpers
    # ------------------------------------------------------------------

    def _sim_zero(self):
        self._sim_bias   = [False] * MAX_CHANNEL
        self._sim_sense  = [False] * BOARD_COUNT

    def _sim_dump(self) -> list[int]:
        words = []
        for b in range(BOARD_COUNT):
            w = 0
            base = b * CHANNELS_PER_BOARD
            for bit in range(CHANNELS_PER_BOARD):
                if self._sim_bias[base + bit]:
                    w |= (1 << bit)
            words.append(w)
        return words

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_channel(channel: int):
        if not (1 <= channel <= MAX_CHANNEL):
            raise ValueError(
                f"Channel {channel} out of range (1–{MAX_CHANNEL})"
            )

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *_):
        self.disconnect()
