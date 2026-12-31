"""Screen DRRMF transfer lines against Trust Fund closing liabilities using only workbooks."""

import re

from .fundColumns import readings, resolve


def account(title, label):
    if "performance" in title:
        if re.fullmatch(r"5[- ]02[- ]15[- ]010(?: (?:p|₱))*", label) or re.search(
            r"\btransfers?\b.*\bunspent\b.*(?:drrm|disaster risk).*\bto (?:the )?(?:trust funds?|tfs?)\b",
            label,
        ):
            return "sender"
    elif re.fullmatch(r"2[- ]04[- ]01[- ]020(?: (?:p|₱))*", label) or re.search(
        r"\btrust liabilit(?:y|ies)\W+(?:disaster risk|l?drrmf?\b)", label
    ):
        return "closing"
    return None


def reconcile(sheets):
    for (town, year), candidates in sorted(readings(sheets, account).items()):
        evidence = [
            item
            for item in candidates
            if (item["fund"], item["role"]) in {("GF", "sender"), ("TF", "closing")}
        ]
        if not evidence:
            continue
        sender, senderState = resolve(evidence, "GF", "sender")
        closing, closingState = resolve(evidence, "TF", "closing")
        residual = None
        if "CONFLICT" in (senderState, closingState):
            status = "CONFLICT"
        elif sender is None or closing is None:
            status = "INCOMPLETE"
        else:
            residual = sender - closing
            status = "CLOSING_BELOW_SENDER" if closing < sender else "NO_SHORTFALL"
        yield {
            "town": town,
            "year": year,
            "status": status,
            "sender": sender,
            "sender_state": senderState,
            "closing": closing,
            "closing_state": closingState,
            "residual": residual,
            "evidence": evidence,
        }
