"""Public question display; deliberately contains no answer key."""
import re
from io import BytesIO
import panel as pn
from ui.question_content import public_content, safe_math


def math_text(text):
    return re.sub(r'(?<![\\$])\$([^$\n]+)\$(?!\$)',
                  lambda m: r'\(' + m.group(1) + r'\)', text)


def math_pane(text, size=20):
    return pn.pane.LaTeX(math_text(safe_math(text)), renderer='mathjax',
                        styles={'font-size': f'{size}px', 'white-space': 'pre-wrap'},
                        sizing_mode='stretch_width')


def image_pane(data):
    # Explicit raster pane, never a URL or HTML pane.
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        cls = pn.pane.PNG
    elif data.startswith(b'\xff\xd8\xff'):
        cls = pn.pane.JPG
    elif data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        cls = pn.pane.WebP
    else:
        return pn.pane.Str('Image unavailable: unsupported or invalid raster data.')
    return cls(BytesIO(data), sizing_mode='scale_width', max_width=650)


def build_question_display(selection, loaded=None):
    heading, prompt, options, image = public_content(selection, loaded)
    return pn.Column(pn.pane.Str(heading), math_pane(prompt, 24),
        *([image_pane(image)] if image else []),
        *(math_pane(f'{chr(65+i)}. {option}') for i, option in enumerate(options)),
        pn.pane.Markdown(
            ('Teacher’s turn! Answer the question.' if selection.mode == 'Truth' else 'Teacher’s turn! Solve the problem.')
            if selection.is_ghost else 'Respond verbally.' if selection.mode == 'Truth'
            else 'Solve on your whiteboard. Raise it when ready.'), sizing_mode='stretch_width')
