# pulse-mux-python

Python driver and controller for the ETS 96-Channel IV-Pulse Multiplexer.

Communicates with the Arduino Nano Every (iv-mux.ino, IVPULSEMUX build) over
a USB-to-UART virtual COM port at 9600 baud.

## Quick Start

```bash
pip install -r requirements.txt

python examples/basic_usage.py   # simulation mode, no hardware needed
```

## API

```python
from pulse_mux import MuxController

with MuxController(port="COM6", mode="hardware") as mux:

    # Activate a single channel (bias + sense, all others off)
    mux.select(42, settle_s=0.05)

    # Deactivate everything
    mux.zero()

    # Sweep a list of channels with a measurement callback
    def my_measurement(channel):
        # trigger IV curve / pulse acquisition here
        pass

    mux.sweep(
        channels  = list(range(1, 97)),
        callback  = my_measurement,
        settle_s  = 0.05,
        zero_after = True,
    )

    # Read Arduino die temperature (Kelvin)
    temps = mux.read_temperature(n_samples=5)

    # Bypass line
    mux.bypass_on()
    mux.bypass_off()
```

## Fine-grained control

Use the low-level `MuxDriver` directly for calibration or diagnostics:

```python
from pulse_mux import MuxDriver

with MuxDriver(port="COM6", mode="hardware") as drv:

    drv.zero()

    # Independent bias and sense control
    drv.set_bias(5, True)    # energize bias relay for ch 5
    drv.set_sense(5, True)   # enable sense relay for board containing ch 5
    drv.write()              # latch shift registers

    # Read back state
    words = drv.dump_state()    # list of 4 hex ints, one per board
    state = drv.channel_state() # {"bias": [...], "sense": [...], "bypass": ...}
```

## Channel numbering

Channels are numbered **1–96** (firmware convention).

| Global channel | Board | Channel on board |
|----------------|-------|-----------------|
| 1–24  | Board 0 | 1–24 |
| 25–48 | Board 1 | 1–24 |
| 49–72 | Board 2 | 1–24 |
| 73–96 | Board 3 | 1–24 |

## Serial protocol

| Parameter | Value |
|-----------|-------|
| Baud rate | 9600 |
| Data bits | 8 |
| Parity    | None |
| Stop bits | 1 |
| Line ending | `\n` |

Key commands sent by this driver:

| Command | Description |
|---------|-------------|
| `a <ch>` | Activate channel (bias + sense), zero everything else |
| `b <ch> <0\|1>` | Set bias relay independently |
| `s <ch> <0\|1>` | Set sense relay independently |
| `w` | Write current state to shift registers |
| `z` | Zero all relays |
| `d` | Dump state (4 hex words) |
| `t` | Stream die temperature in Kelvin |
| `Y` / `y` | Bypass on / off (case-sensitive) |
