import json
from html import escape
from pathlib import Path

from sampaguita.core.shared import RESULTS
from sampaguita.reports.builders.reportPage import report_page, write_page

QUESTIONS = Path("results/answerKey/ownerQuestions.json")
PAGE = RESULTS / "dashboard" / "Teach.html"
KINDS = {"meaning": "Statement Lines", "problem": "COA Findings"}


def render(questions):
    present = [kind for kind in KINDS if any(question["kind"] == kind for question in questions)]
    switches = "".join(f'<button type="button" data-kind="{kind}" aria-pressed="false">{escape(KINDS[kind])}</button>' for kind in present)
    data = json.dumps(questions, ensure_ascii=False).replace("<", "\\u003c")
    body = f"""<div class="ask" id="ask">
  <h1>Teach Sampaguita</h1>
  <div class="ask-bar">
    <div class="ask-switch" role="group" aria-label="Kind of question"{"" if len(present) > 1 else " hidden"}>{switches}</div>
    <span class="ask-count" id="ask-count" role="status"></span>
    <button type="button" class="ask-save" id="ask-save">Save Answers</button>
  </div>
  <div class="ask-body" id="ask-body"></div>
</div>
<script type="application/json" id="ask-data">{data}</script>"""
    return report_page("Teach Sampaguita", body, "questions.css", "questions.js")


def write():
    return write_page(PAGE, render(json.loads(QUESTIONS.read_text(encoding="utf8"))))
