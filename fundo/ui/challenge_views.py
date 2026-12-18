"""Toolkit layer for reusable challenge editors and audience-safe renderers."""
import html
import panel as pn


class ChallengeEditor:
    def __init__(self, projection):
        self.kind = projection["type"]
        self.prompt = pn.widgets.TextAreaInput(name="Question / prompt", value=projection.get("prompt", ""), height=105, sizing_mode="stretch_width")
        self.exemplar = pn.widgets.TextAreaInput(name="Teacher-only exemplar / explanation", value=projection.get("exemplar", ""), height=105, sizing_mode="stretch_width")
        self.question_upload = pn.widgets.FileInput(name="Question image", accept=".png,.jpg,.jpeg")
        self.exemplar_upload = pn.widgets.FileInput(name="Exemplar image (teacher only)", accept=".png,.jpg,.jpeg")
        self.remove_question = pn.widgets.Checkbox(name="Remove question image", value=False)
        self.remove_exemplar = pn.widgets.Checkbox(name="Remove exemplar image", value=False)
        self.existing = {key: projection.get(key) for key in ("question_image", "exemplar_image")}
        self.options = pn.widgets.TextAreaInput(name="Choices (one per line, 2–6)", value="\n".join(projection.get("options", [])), height=90, sizing_mode="stretch_width")
        self.correct = pn.widgets.IntInput(name="Correct choice number (1–6)", value=projection.get("correct_index", 0) + 1, start=1, end=6, width=215)
        left = [self.prompt, pn.pane.Str("Question image attached" if self.existing["question_image"] else "No question image"), self.question_upload, self.remove_question]
        if self.kind == "mcq":
            left += [self.options, self.correct]
        right = [self.exemplar, pn.pane.Str("Exemplar image attached" if self.existing["exemplar_image"] else "No exemplar image"), self.exemplar_upload, self.remove_exemplar]
        self.view = pn.Row(pn.Column(*left, sizing_mode="stretch_width"),
                           pn.Column(*right, sizing_mode="stretch_width"), sizing_mode="stretch_width")

    def values(self):
        payload = {"prompt": self.prompt.value.strip(), "exemplar": self.exemplar.value.strip(),
                   "question_image": None if self.remove_question.value else self.existing["question_image"],
                   "exemplar_image": None if self.remove_exemplar.value else self.existing["exemplar_image"]}
        if self.kind == "mcq":
            payload.update(options=[line.strip() for line in self.options.value.splitlines() if line.strip()],
                           correct_index=self.correct.value - 1)
        uploads = {key: widget.value for key, widget in (("question_image", self.question_upload),
                                                         ("exemplar_image", self.exemplar_upload)) if widget.value}
        return payload, uploads


def render_challenge(projection):
    """Render escaped text and only the image bytes present in a safe projection."""
    def img(field):
        data = projection.get(field + "_data")
        if not data:
            return ""
        # Data from the service is normalized PNG base64, not user markup or URLs.
        return (f'<img alt="{field.replace("_", " ")}" src="data:image/png;base64,{html.escape(data, quote=True)}" '
                'style="display:block;max-width:100%;max-height:390px;object-fit:contain;box-sizing:border-box;'
                'border:8px solid #fff;margin:12px auto;">')

    prompt = html.escape(projection.get("prompt", ""))
    result = ('<section style="background:#142d50;color:#fff;padding:16px;border-radius:6px;'
              'font-size:22px;white-space:pre-wrap;overflow-wrap:anywhere;">'
              + prompt + img("question_image"))
    for index, choice in enumerate(projection.get("options", [])):
        result += f'<div style="margin:8px 0;">{chr(65+index)}. {html.escape(choice)}</div>'
    result += "</section>"
    if "exemplar" in projection or "correct_index" in projection:
        detail = ""
        if "correct_index" in projection:
            detail += f'<p><b>Correct choice: {chr(65 + projection["correct_index"])}</b></p>'
        detail += '<div style="white-space:pre-wrap;overflow-wrap:anywhere;">' + html.escape(projection.get("exemplar", "")) + "</div>"
        result += '<section style="background:#e9f3e8;color:#17452d;padding:12px;margin-top:12px;"><b>Teacher-only exemplar</b>' + detail + img("exemplar_image") + "</section>"
    return pn.pane.HTML(result, sizing_mode="stretch_width")
