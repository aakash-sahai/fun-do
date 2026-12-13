"""Admin timer controls; server state is authoritative."""
import panel as pn
from decimal import Decimal, InvalidOperation
from engine.state import Phase


def build_timer_settings(controller, command):
    truth = pn.widgets.TextInput(name="Truth duration (minutes)", width=180)
    dare = pn.widgets.TextInput(name="Default Dare duration (minutes)", width=180)
    override = pn.widgets.Checkbox(name="Override all Dare question-bank durations")
    apply = pn.widgets.Button(name="Apply timer settings", button_type="primary")
    status = pn.pane.Str("")

    def submit(event):
        def update():
            try:
                t, d = Decimal(truth.value), Decimal(dare.value)
            except InvalidOperation as exc:
                raise ValueError("Enter numeric minutes") from exc
            controller.configure_timers(t, d, override.value)
        command(update)

    apply.on_click(submit)

    last = None
    def render(state):
        nonlocal last
        values = (state.truth_duration, state.dare_duration, state.override_dare_duration)
        locked = state.phase not in (Phase.NO_SESSION, Phase.READY, Phase.ROUND_COMPLETE)
        if values != last or locked:
            truth.value = format(Decimal(values[0])/60, '.28g')
            dare.value = format(Decimal(values[1])/60, '.28g')
            override.value = values[2]
            last = values
        truth.disabled = dare.disabled = override.disabled = apply.disabled = locked
        status.object = f"Applied: Truth {values[0]}s | Dare {values[1]}s | Override {'on' if values[2] else 'off'}"

    return pn.Column(pn.pane.Markdown("## Response Timer Settings"),
                     pn.Row(truth, dare), override, apply, status), render
