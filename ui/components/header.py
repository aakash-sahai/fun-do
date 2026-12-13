"""Shared session header; admin supplies its own editable widgets."""
import panel as pn


def build_header(*controls):
    title = pn.pane.Str('Math Truth or Dare', styles={'font-size':'22px','color':'white'})
    context = pn.pane.Str('', styles={'font-size':'18px','color':'white'})
    content = pn.Row(*controls, sizing_mode='stretch_width') if controls else context
    status = pn.pane.Str('', styles={'color':'white','font-size':'16px'})
    header = pn.Column(title, content, status, styles={'background':'#184d35','padding':'12px','color':'white'}, sizing_mode='stretch_width')
    return header, (context, status)


def update_header(context, state):
    context, status = context
    status.object = f'Round {state.round_number if state.class_name else "—"} | {state.phase.value}'
    context.object = f'{state.class_name} | Period {state.period}' if state.class_name else ''
