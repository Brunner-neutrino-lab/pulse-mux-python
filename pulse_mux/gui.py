"""
pulse_mux/gui.py

NiceGUI control panel for the ETS 96-channel IV-Pulse MUX.

Same two-mode pattern as the b2987b and vx2740 GUIs:

  - Standalone (`python -m pulse_mux.gui`): opens a browser served
    by NiceGUI with a Connection card that creates and owns its
    own MuxController. Useful for bench bring-up.

  - Embedded (`build_page(get_controller=..., show_connection=False)`):
    called from a parent NiceGUI app (the ETS DAQ web shell). The
    parent passes a getter that returns the shared controller; this
    panel hides its Connection card and drives the parent's
    controller.
"""

from __future__ import annotations

import asyncio
import time
from typing import Callable, Optional

from nicegui import ui

from .controller import MuxController


# ---------------------------------------------------------------------------
# Style — xsphere/DAQ palette
# ---------------------------------------------------------------------------

_CSS = """
:root {
  --bg:#11151c; --panel:#1b2230; --panel2:#232c3d;
  --fg:#dde3ee; --mut:#8a93a6;
  --ok:#3fb950; --warn:#d29922; --bad:#f85149; --acc:#58a6ff;
  --line:#2d3648;
}
html, body, .nicegui-content { background:var(--bg) !important; color:var(--fg);
  font:14px/1.45 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif; margin:0; }
.pill { padding:.15rem .55rem; border-radius:999px; font-size:.78rem;
  font-weight:600; white-space:nowrap; display:inline-flex; align-items:center; gap:.3rem; }
.pill.ok   { background:rgba(63,185,80,.18);  color:var(--ok); }
.pill.bad  { background:rgba(248,81,73,.18);  color:var(--bad); }
.pill.warn { background:rgba(210,153,34,.18); color:var(--warn); }
.pill.mut  { background:rgba(138,147,166,.15);color:var(--mut); }
.q-card, .mux-card {
  background:var(--panel) !important; color:var(--fg) !important;
  border:1px solid var(--line); border-radius:10px;
  box-shadow:none !important; padding:.55rem .85rem .7rem !important;
}
.mux-card h2 { font-size:.92rem; margin:.05rem 0 .45rem; color:var(--acc);
  font-weight:600; letter-spacing:.3px; }
.q-btn { background:var(--panel2) !important; color:var(--fg) !important;
  border:1px solid var(--line) !important; border-radius:6px !important;
  box-shadow:none !important; padding:.18rem .65rem !important;
  min-height:32px !important; text-transform:none !important; }
.q-btn:hover { border-color:var(--acc) !important; }
.q-btn[data-q-color="primary"], .q-btn.bg-primary {
  background:var(--acc) !important; color:#08111f !important;
  border-color:var(--acc) !important; font-weight:600 !important; }
.q-btn[data-q-color="negative"], .q-btn.bg-negative {
  background:transparent !important; color:var(--bad) !important;
  border-color:var(--bad) !important; }
.q-field__control, .q-field--filled .q-field__control {
  background:var(--panel2) !important; border:1px solid var(--line) !important;
  border-radius:6px !important; min-height:32px !important; color:var(--fg) !important; }
.q-field__label, .q-field__native, .q-field input { color:var(--fg) !important; }
.q-field__label { color:var(--mut) !important; }
.q-field--filled .q-field__control:before,
.q-field--filled .q-field__control:after { display:none !important; }
.q-tab { color:var(--mut) !important; text-transform:none !important; }
.q-tab--active { color:var(--acc) !important; }
.q-tab__indicator { background:var(--acc) !important; }
.q-log, .nicegui-log { background:var(--panel2) !important; color:var(--fg) !important;
  border:1px solid var(--line); border-radius:6px;
  font-family:ui-monospace,Menlo,Consolas,monospace; font-size:.82rem; }
.num { font-variant-numeric:tabular-nums; }
"""


async def _in_thread(fn, *a, **kw):
    return await asyncio.to_thread(fn, *a, **kw)


# ===========================================================================
# build_page
# ===========================================================================

def build_page(get_controller: Optional[Callable[[], Optional[MuxController]]] = None,
               *, show_connection: Optional[bool] = None) -> None:
    """
    Render the MUX control panel into the current NiceGUI container.
    See module docstring for the two operating modes.
    """
    if show_connection is None:
        show_connection = (get_controller is None)

    _own = {"ctrl": None}
    if get_controller is None:
        def get_controller():
            return _own["ctrl"]

    log = ui.log(max_lines=120).classes("h-32 w-full")
    def log_msg(s: str): log.push(f"[{time.strftime('%H:%M:%S')}] {s}")

    def ensure_ctrl() -> Optional[MuxController]:
        c = get_controller()
        if c is None:
            log_msg("not connected" + (" — use the Connection card"
                                       if show_connection else
                                       " — connect on the DAQ's Connections tab"))
            return None
        return c

    # --- Layout: connection card (optional) + controls ---

    with ui.row().classes("w-full gap-3 items-start"):

        # ----------- Connection (standalone only) -----------
        if show_connection:
            with ui.card().classes("mux-card"):
                ui.html("<h2>connection</h2>")
                port_in = ui.input(label="serial port", value="COM6").classes("w-48")
                mode_in = ui.select(["simulation", "hardware"],
                                    value="simulation",
                                    label="mode").classes("w-40")
                conn_pill = ui.html('<span class="pill mut">disconnected</span>')

                def set_pill(text: str, cls: str):
                    conn_pill.content = f'<span class="pill {cls}">{text}</span>'

                async def do_connect():
                    c = MuxController(port=port_in.value.strip(), mode=mode_in.value)
                    set_pill("connecting…", "warn")
                    try:
                        await _in_thread(c.connect)
                        _own["ctrl"] = c
                        set_pill(f"OK — {port_in.value.strip()}", "ok")
                        log_msg(f"connected on {port_in.value.strip()} ({mode_in.value})")
                    except Exception as e:
                        set_pill(f"FAIL: {type(e).__name__}", "bad")
                        log_msg(f"connect FAIL: {type(e).__name__}: {e}")

                async def do_disconnect():
                    c = _own["ctrl"]
                    if c is None: return
                    try: await _in_thread(c.disconnect)
                    except Exception as e: log_msg(f"disconnect warn: {e}")
                    _own["ctrl"] = None
                    set_pill("disconnected", "mut")
                    log_msg("disconnected")

                with ui.row().classes("mt-1 gap-2"):
                    ui.button("connect",    on_click=do_connect).props("color=primary")
                    ui.button("disconnect", on_click=do_disconnect).props("color=negative flat")

        # ----------- Channel select -----------
        with ui.card().classes("mux-card"):
            ui.html("<h2>channel select</h2>")
            ch_in = ui.number(label="channel (1–96)", value=1,
                              step=1, min=1, max=96).classes("w-40 num")
            settle_in = ui.number(label="settle (s)", value=0.05,
                                  step=0.01, format="%.3f").classes("w-40 num")
            active_lbl = ui.label("active: —").classes("num text-sm")

            async def do_select():
                c = ensure_ctrl()
                if c is None: return
                ch = int(ch_in.value)
                try:
                    await _in_thread(c.select, ch, float(settle_in.value))
                    active_lbl.text = f"active: ch {ch}"
                    log_msg(f"selected ch {ch}")
                except Exception as e:
                    log_msg(f"select FAIL: {type(e).__name__}: {e}")

            async def do_zero():
                c = ensure_ctrl()
                if c is None: return
                try:
                    await _in_thread(c.zero)
                    active_lbl.text = "active: none"
                    log_msg("zeroed (no channels active)")
                except Exception as e:
                    log_msg(f"zero FAIL: {type(e).__name__}: {e}")

            async def refresh_active():
                c = ensure_ctrl()
                if c is None: return
                try:
                    ach = await _in_thread(c.active_channel)
                    active_lbl.text = f"active: {f'ch {ach}' if ach else 'none'}"
                except Exception as e:
                    log_msg(f"read active FAIL: {type(e).__name__}: {e}")

            with ui.row().classes("gap-2 mt-1"):
                ui.button("select", on_click=do_select).props("color=primary")
                ui.button("zero",   on_click=do_zero).props("color=negative")
                ui.button("refresh", on_click=refresh_active)

        # ----------- Bypass -----------
        with ui.card().classes("mux-card"):
            ui.html("<h2>bypass</h2>")
            bypass_pill = ui.html('<span class="pill mut">bypass: off</span>')

            async def bp_on():
                c = ensure_ctrl()
                if c is None: return
                try:
                    await _in_thread(c.bypass_on)
                    bypass_pill.content = '<span class="pill ok">bypass: on</span>'
                    log_msg("bypass on")
                except Exception as e:
                    log_msg(f"bypass_on FAIL: {type(e).__name__}: {e}")

            async def bp_off():
                c = ensure_ctrl()
                if c is None: return
                try:
                    await _in_thread(c.bypass_off)
                    bypass_pill.content = '<span class="pill mut">bypass: off</span>'
                    log_msg("bypass off")
                except Exception as e:
                    log_msg(f"bypass_off FAIL: {type(e).__name__}: {e}")

            with ui.row().classes("gap-2 mt-1"):
                ui.button("bypass on",  on_click=bp_on).props("color=primary")
                ui.button("bypass off", on_click=bp_off).props("color=negative")

        # ----------- Temperature -----------
        with ui.card().classes("mux-card"):
            ui.html("<h2>Arduino die temperature</h2>")
            n_samp = ui.number(label="n samples", value=3,
                               step=1, min=1).classes("w-32 num")
            temp_lbl = ui.label("T = — K").classes("num text-sm")

            async def read_temp():
                c = ensure_ctrl()
                if c is None: return
                try:
                    temps = await _in_thread(c.read_temperature, int(n_samp.value))
                    mean = sum(temps) / len(temps)
                    temp_lbl.text = (f"T = {mean:.2f} K  "
                                     f"(samples: {', '.join(f'{t:.2f}' for t in temps)})")
                    log_msg(f"die temp {mean:.2f} K (n={len(temps)})")
                except Exception as e:
                    log_msg(f"read_temperature FAIL: {type(e).__name__}: {e}")

            ui.button("read", on_click=read_temp).props("color=primary")

    # --- Channel sweep (low-priority advanced) ---

    with ui.card().classes("mux-card w-full"):
        ui.html("<h2>channel sweep (no measurement callback)</h2>")
        ui.label(
            "Walks the MUX through a contiguous range with a delay at each step. "
            "Use this for relay-click testing — no measurement is taken."
        ).classes("text-xs text-gray-400")
        with ui.row().classes("items-center gap-2 mt-1"):
            sw_start = ui.number(label="start ch", value=1, step=1, min=1, max=96).classes("w-28 num")
            sw_stop  = ui.number(label="stop ch",  value=96, step=1, min=1, max=96).classes("w-28 num")
            sw_delay = ui.number(label="dwell (s)", value=0.1,
                                 step=0.01, format="%.3f").classes("w-28 num")

        async def do_sweep():
            c = ensure_ctrl()
            if c is None: return
            chans = list(range(int(sw_start.value), int(sw_stop.value) + 1))
            if not chans:
                log_msg("empty channel range"); return
            log_msg(f"sweep {chans[0]} → {chans[-1]} ({len(chans)} channels, {sw_delay.value} s dwell)")
            try:
                await _in_thread(c.sweep, chans, None,
                                  float(sw_delay.value), True)
                log_msg("sweep done")
            except Exception as e:
                log_msg(f"sweep FAIL: {type(e).__name__}: {e}")

        ui.button("run sweep", on_click=do_sweep).props("color=primary")


# ---------------------------------------------------------------------------
# Standalone entry — `python -m pulse_mux.gui`
# ---------------------------------------------------------------------------

def main():
    import argparse
    p = argparse.ArgumentParser(description="ETS 96-channel MUX web GUI")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8768)
    args = p.parse_args()

    @ui.page("/")
    def index():
        ui.add_head_html(f"<style>{_CSS}</style>")
        ui.dark_mode().enable()
        with ui.element("header").style(
            "display:flex;align-items:center;gap:.8rem;"
            "padding:.55rem 1rem;background:var(--panel);"
            "border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5"
        ):
            ui.html("<h1 style='font-size:1.05rem;font-weight:600;margin:0'>"
                    "MUX · 96-channel</h1>")
        build_page()

    ui.run(host=args.host, port=args.port, reload=False,
           title="MUX 96ch", show=False)


if __name__ in {"__main__", "__mp_main__"}:
    main()
