"""Questions for the owner: the page shows one at a time, never says what the model guessed, and saves the answers to a file."""

import json
from html import escape
from pathlib import Path

from sampaguita.reports.builders.branding import asset

QUESTIONS = Path("results/answerKey/ownerQuestions.json")
PLACE = "ASK_DATA_GOES_HERE"
KINDS = {"meaning": "Statement Lines", "problem": "COA Findings"}


def render(questions):
    present = [kind for kind in KINDS if any(question["kind"] == kind for question in questions)]
    switches = "".join(f'<button type="button" data-kind="{kind}" aria-pressed="false">{escape(KINDS[kind])}</button>' for kind in present)
    return f"""<style>{asset("questions.css")}</style>
<div class="ask" id="ask">
  <div class="ask-bar">
    <div class="ask-switch" role="group" aria-label="Kind of question"{"" if len(present) > 1 else " hidden"}>{switches}</div>
    <span class="ask-count" id="ask-count" role="status"></span>
    <button type="button" class="ask-save" id="ask-save">Save Answers</button>
  </div>
  <progress id="ask-progress" max="1" value="0" aria-label="Answered"></progress>
  <div class="ask-body" id="ask-body"></div>
</div>
<script type="application/json" id="ask-data">{PLACE}</script>
<script>{asset("questions.js")}</script>"""


def with_questions(page, questions):
    """Added after the page text is tidied, so COA's words stay exactly as printed."""
    return page.replace(PLACE, json.dumps(questions, ensure_ascii=False).replace("<", "\\u003c"))
