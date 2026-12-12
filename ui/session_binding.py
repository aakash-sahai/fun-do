"""Marshal notifications onto each browser's owning Bokeh document."""
def bind(controller, document, render):
    alive = True
    last = -1
    def apply(state):
        nonlocal last
        if alive and state.revision > last:
            last = state.revision
            render(state)
    def notify(state):
        if alive:
            document.add_next_tick_callback(lambda: apply(state))
    unsubscribe = controller.subscribe(notify)
    def close(context):
        nonlocal alive
        alive = False
        unsubscribe()
    document.on_session_destroyed(close)
    apply(controller.state)
    return close
