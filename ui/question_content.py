"""Presentation projections: public content never includes answer fields."""
import re
import posixpath
from html import escape
from engine.question_bank import DareQuestion


def public_content(selection, loaded=None):
    q = selection.question
    return (f'{selection.student} — {selection.mode.upper()} — {q.code}' +
            (f' — {q.question_type}' if isinstance(q, DareQuestion) else ''),
            q.prompt, q.options,
            loaded.assets.get(q.prompt_image) if loaded and isinstance(q, DareQuestion) else None)


def exemplar_parts(q, loaded=None):
    """Return ordered text/image parts; never resolve external URLs."""
    source = loaded.exemplar(q) if loaded else q.worked_solution
    parts = []
    used = set()
    if q.exemplar_file and loaded:
        pattern = re.compile(r'!\[([^\]\n]*)\]\(([^)\n]+)\)')
        offset = 0
        for match in pattern.finditer(source):
            if source[offset:match.start()].strip():
                parts.append(('text', source[offset:match.start()]))
            path = posixpath.normpath(posixpath.join(posixpath.dirname(q.exemplar_file), match[2]))
            if path.startswith('images/') and path in loaded.assets:
                parts.append(('image', loaded.assets[path]))
                used.add(path)
            offset = match.end()
        source = source[offset:]
    if source.strip():
        parts.append(('text', source))
    if loaded and q.solution_image and q.solution_image not in used:
        parts.append(('image', loaded.assets[q.solution_image]))
    return tuple(parts)


def safe_math(text):
    """Escape HTML before passing authored text to MathJax."""
    return escape(text, quote=False)
