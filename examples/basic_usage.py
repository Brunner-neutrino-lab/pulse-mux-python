"""
96-channel IV-Pulse MUX basic usage — simulation mode.

Demonstrates:
  1. Activate a single channel
  2. Inspect relay state
  3. Channel sweep with a measurement callback
  4. Temperature readout
  5. Bypass line control
  6. Fine-grained bias / sense control
"""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pulse_mux import MuxController

mux = MuxController(mode="simulation")

with mux:
    # --- 1. Activate single channel ---
    print("1. Activate channel 42")
    mux.select(42, settle_s=0.0)
    active = mux.active_channel()
    print(f"   Active channel: {active}")

    # --- 2. Inspect state ---
    print("\n2. Dump relay state (4 words, one per board)")
    words = mux.dump_state()
    for b, w in enumerate(words):
        chs = [b * 24 + bit + 1 for bit in range(24) if w & (1 << bit)]
        print(f"   Board {b}: 0x{w:06X}  active bias channels: {chs}")

    # --- 3. Zero ---
    print("\n3. Zero all relays")
    mux.zero()
    print(f"   Active channel after zero: {mux.active_channel()}")

    # --- 4. Channel sweep ---
    results = {}

    def acquire(channel: int):
        # Placeholder: in real use, trigger IV sweep or pulse acquisition here
        results[channel] = f"measurement @ ch{channel}"

    channels = list(range(1, 10))   # channels 1–9 for demo
    print(f"\n4. Sweep channels {channels}")
    mux.sweep(
        channels  = channels,
        callback  = acquire,
        settle_s  = 0.0,
        zero_after = True,
    )
    for ch, r in results.items():
        print(f"   ch {ch:2d}: {r}")

    # --- 5. Temperature ---
    print("\n5. MCU temperature (simulated)")
    temps = mux.read_temperature(n_samples=3)
    for i, t in enumerate(temps):
        print(f"   sample {i}: {t:.1f} K")

    # --- 6. Bypass ---
    print("\n6. Bypass control")
    mux.bypass_on()
    print(f"   Bypass ON")
    mux.bypass_off()
    print(f"   Bypass OFF")

    # --- 7. Fine-grained control (driver-level) ---
    print("\n7. Fine-grained: set bias ch5 ON, sense ch5 ON, then write")
    from pulse_mux import MuxDriver
    drv = MuxDriver(mode="simulation")
    drv.connect()
    drv.zero()
    drv.set_bias(5, True)
    drv.set_sense(5, True)
    drv.write()
    state = drv.channel_state()
    print(f"   Bias ch5: {state['bias'][4]}")
    print(f"   Sense board 0: {state['sense'][0]}")
    drv.disconnect()

print("\nDone.")
