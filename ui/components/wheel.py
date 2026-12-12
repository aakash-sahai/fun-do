"""Reusable Bokeh wheel. Call spin from its owning server document."""
import math
import random
import time
from bokeh.models import ColumnDataSource
from bokeh.plotting import figure
from .animation import sector_width, target_rotation, rotation_at, TAU

COLORS = ['#285e86', '#397b62', '#a65b32', '#85639d', '#986e25', '#476e80']


class Wheel:
    def __init__(self, labels, *, title='Wheel', size=320, label_colors=None):
        self.label_colors = dict(label_colors or {})
        self.rotation = 0.0
        self.spinning = False
        self._callback = None
        self.source = ColumnDataSource(data=dict(start=[], end=[], x=[], y=[], angle=[], label=[], color=[]))
        self.figure = figure(title=title, width=size, height=size, x_range=(-1.15, 1.15), y_range=(-1.15, 1.15), toolbar_location=None, match_aspect=True)
        self.figure.axis.visible = False
        self.figure.grid.visible = False
        self.figure.outline_line_color = None
        self.figure.wedge(x=0, y=0, radius=1, start_angle='start', end_angle='end', direction='anticlock', fill_color='color', line_color='white', source=self.source)
        self.text = self.figure.text(x='x', y='y', text='label', angle='angle', text_align='center', text_baseline='middle', text_color='white', text_font_style='bold', source=self.source)
        self.figure.scatter(x=[0], y=[0], size=19, fill_color='#eeeeee', line_color='#333333')
        self.figure.patch(x=[-.09,.09,0], y=[1.12,1.12,.91], fill_color='#d3a32b', line_color='#333333')
        self.set_labels(labels)

    def set_labels(self, labels):
        if self.spinning:
            raise RuntimeError('Cannot replace labels during spin')
        labels = tuple(str(label).strip() for label in labels)
        sector_width(len(labels))
        if any(not label for label in labels):
            raise ValueError('Labels cannot be empty')
        self.labels = labels
        self.text.glyph.text_font_size = f'{max(7, min(14, 180 // len(labels)))}pt'
        self._draw()

    def _draw(self):
        width = sector_width(len(self.labels))
        starts = [self.rotation + i * width for i in range(len(self.labels))]
        mids = [a + width/2 for a in starts]
        angles = [a if math.cos(a) >= 0 else a + math.pi for a in mids]
        self.source.data = dict(start=starts, end=[a+width for a in starts], x=[.62*math.cos(a) for a in mids], y=[.62*math.sin(a) for a in mids], angle=angles, label=list(self.labels), color=[self.label_colors.get(label, COLORS[i % len(COLORS)]) for i, label in enumerate(self.labels)])

    def spin(self, document, *, index=None, duration=4.0, fps=30, on_complete=None):
        """Start asynchronous spin; callback receives (index, label)."""
        if self.spinning:
            raise RuntimeError('Wheel already spinning')
        if not math.isfinite(duration) or duration <= 0 or not 1 <= fps <= 60:
            raise ValueError('Invalid duration or FPS')
        index = random.randrange(len(self.labels)) if index is None else index
        start = self.rotation
        end = target_rotation(len(self.labels), index, start)
        started = time.monotonic()
        self.spinning = True

        def tick():
            progress = (time.monotonic() - started) / duration
            self.rotation = rotation_at(start, end, progress) % TAU
            self._draw()
            if progress >= 1:
                document.remove_periodic_callback(self._callback)
                self._callback = None
                self.spinning = False
                if on_complete:
                    on_complete(index, self.labels[index])

        try:
            self._callback = document.add_periodic_callback(tick, max(1, round(1000/fps)))
        except Exception:
            self.spinning = False
            raise
        return index
