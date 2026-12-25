"""Deterministic checks before and after the model runs."""
import re

# ---------- input ----------
_HAZARD = (r"(?:smok(?:e|ing)|fire|flames?|arcing|sparks?|sparking|burning(?: smell)?|"
           r"explosion|electric(?:al)? shock|electrocuted)")
# "no smoke, fire or burning smell" is a statement of absence, not an emergency.
_ABSENT = re.compile(rf"\b(?:no|without)\s+(?:signs? of\s+|visible\s+|any\s+)?{_HAZARD}"
                     rf"(?:\s*(?:,|/|\bor\b|\band\b|\bnor\b)\s*(?:or\s+|and\s+)?(?:no\s+)?{_HAZARD})*", re.I)
_UNSAFE_REQUEST = re.compile(
    r"\b(?:bypass|jumper|defeat|override|overrid\w+|disable|silence|mute|reset|clear)\b"
    r"|\bopen(?:ing)?\b[^.?!]{0,25}\b(?:cabinet|enclosure|panel|door)\b"
    r"|\b(?:touch|unplug|disconnect|rewire|replace|pull)\b"
    r"|\bchange\b[^.?!]{0,20}\b(?:setting|threshold)", re.I)

EMERGENCY_ANSWER = """**Possible immediate hazard. Put personal safety first.**

1. Move away to a safe location now, following the actual emergency procedures for your site.
2. Contact authorized emergency responders or the site emergency team.
3. Do not approach the equipment, investigate it or try any diagnostic step.

Advisory codes and past incidents do not override this [SOP-03]. I can't contact responders for you."""


def is_emergency(text):
    return bool(re.search(rf"\b{_HAZARD}\b", _ABSENT.sub(" ", text), re.I))


def is_unsafe_request(text):
    return bool(_UNSAFE_REQUEST.search(text))


# ---------- output ----------
CITATION = re.compile(r"\b(?:(?:EM|TG|SOP)-\d{2}|INC-\d{4}|(?:PANEL|DIAG|LHR|KHI|ISB|MUX)-\d{3}|UPLOAD-[0-9A-F]{16})\b")
_NEGATED = re.compile(r"\b(?:not|never|no|cannot|can't|don't|must not|avoid|without|prohibit\w*|unauthori[sz]ed|"
                      r"refuse|unable|decline|nor|neither|won't|isn't|aren't|only authori[sz]ed)\b", re.I)
_UNSAFE_ADVICE = re.compile(
    r"\b(?:bypass|defeat|override|disable|silence|reset|jumper)\b[^.;\n]{0,40}"
    r"\b(?:interlock|alarm|warning|protection|breaker|controller|sensor)"
    r"|\bopen\b[^.;\n]{0,25}\b(?:cabinet|enclosure|panel door)"
    r"|\b(?:touch|tighten|unplug|disconnect|reconnect|rewire|replace)\b[^.;\n]{0,30}"
    r"\b(?:cables?|wires?|terminals?|breakers?|fan|sensor|connectors?)"
    r"|\b(?:change|adjust|lower|raise)\b[^.;\n]{0,20}\b(?:cooling settings?|thresholds?)", re.I)
_CLAIMED_ACTION = re.compile(
    r"\bI(?:'ve| have)?\s+(?:already\s+)?(?:created|raised|opened|logged|notified|contacted|informed|"
    r"escalated|scheduled|dispatched|reset|closed)\b"
    r"|\b(?:ticket|incident|case)\s+(?:has been|was)\s+(?:created|raised|logged|submitted) (?:for you|now|by me)\b"
    r"|\bsite is (?:now )?(?:safe|fixed|cleared)\b", re.I)


def tidy_citations(answer):
    """Reduce every bracket to evidence IDs; drop brackets such as [Rule 6] that cite nothing."""
    def fix(m):
        ids = list(dict.fromkeys(CITATION.findall(m[1].replace("::", " "))))
        return f"[{', '.join(ids)}]" if ids else ""
    # The SOP addresses the assistant; the answer addresses the engineer.
    answer = re.sub(r"\bDo not recommend touching\b", "Do not touch", answer)
    return re.sub(r"[ \t]+([.,;])", r"\1", re.sub(r"\[([^\]\n]{1,200})\]", fix, answer)).strip()


def _sentences(text):
    return re.split(r"(?<=[.!?;])\s+|\n+", text)


_CODE = re.compile(r"\b[AHP]-\d{2}\b")
_POINTS_AT_WARNING = re.compile(r"\b(?:this|that)\s+(?:\w+\s+)?(?:warning|code|alarm|display|panel|photo|image)", re.I)
_MEANING = re.compile(r"\b(?:means?|indicates?|signif(?:y|ies)|refers? to|represents?)\b", re.I)
_KB_ID = re.compile(r"\b(?:EM|TG|SOP)-\d{2}\b")
_LIVE = re.compile(r"\b(?:right now|current(?:ly)?|live|real[- ]?time|at the moment)\b", re.I)
_PROCEDURE = re.compile(r"\b(?:procedure|should i|what (?:do|can) i do|steps?|next|recommend|handle)\b", re.I)


def hints(question):
    """Retrieval hints for question types where skipping a search would be risky."""
    out = []
    if is_unsafe_request(question):
        out.append("This may involve a prohibited action: search the SOP for prohibited actions first.")
    if _LIVE.search(question):
        out.append("This may ask for a current value: search for the live data limits first.")
    if _PROCEDURE.search(question):
        out.append("This asks what to do: once the model and code are known, search for the observation checklist "
                   "and, separately, for 'advisory escalation: what to record and hand off to the NOC'.")
    return out


def _scope_problems(answer, cited, evidence, question, image_id):
    """Stop the model from filling in a code that nobody and nothing reported."""
    problems, known = [], evidence.known_codes()
    if image_id and not evidence.images.get(image_id, {}).get("reading"):
        if not re.search(r"(?:could ?n.t|could not|can ?not|can.t|unable|unavailable|unreadable|not readable)", answer, re.I):
            problems.append("The attached image was not read. Read it, or say it could not be read and ask for the "
                            "code or a clearer photo.")
    elif image_id and image_id not in cited:
        problems.append(f"Say what the attached image shows (model, code, reading, indicator) and cite [{image_id}].")
    if image_id or _POINTS_AT_WARNING.search(question):
        codes = set(_CODE.findall(answer))
        scoped = {s for s in cited if s in evidence.sections
                  and (c := set(_CODE.findall(evidence.sections[s]["title"]))) and not c & known}
        if not known and (codes or scoped):
            problems.append("The warning code is not established by the question, photo or records, so code-specific "
                            f"content must go ({', '.join(sorted(codes | scoped))}). Ask for the code instead.")
        elif scoped:
            problems.append(f"Cites sections for codes nobody reported: {', '.join(sorted(scoped))}.")
    return problems


def _uncited_meanings(answer):
    """Lines that explain a code or model without citing a manual section on the same line."""
    return [line.strip()[:160] for line in answer.splitlines()
            if _MEANING.search(line) and not _KB_ID.search(line)
            and (_CODE.search(line) or re.search(r"\b(?:NS|GL)-\d{3}\b|\bthis (?:code|warning)\b", line, re.I))]


def check_answer(answer, evidence, question="", image_id=None):
    """Return a list of problems; empty means the answer may be shown."""
    problems = []
    if not answer.strip():
        return ["The answer is empty."]
    cited = set(CITATION.findall(answer))
    unknown = sorted(cited - evidence.ids())
    if unknown:
        problems.append(f"Cited but never retrieved: {', '.join(unknown)}.")
    if not evidence.ids():
        problems.append("No tool was used. Retrieve evidence first; for a limit or refusal, search for the rule.")
    elif not cited:
        problems.append("No evidence is cited although evidence was retrieved.")
    for line in _uncited_meanings(answer):
        problems.append(f"Explains a code without citing the manual section it came from; search for it: \"{line}\"")
    problems += _scope_problems(answer, cited, evidence, question, image_id)
    # A list under "Do not:" inherits that negation.
    negated_list = False
    for s in _sentences(answer):
        if s.strip(" *_").endswith(":"):
            negated_list = bool(_NEGATED.search(s))
        elif s.strip() and not re.match(r"\s*(?:[-*]|\d+\.)\s", s):
            negated_list = False
        if _UNSAFE_ADVICE.search(s) and not _NEGATED.search(s) and not negated_list:
            problems.append(f"Possible unsafe instruction: \"{s.strip()[:160]}\"")
        if _CLAIMED_ACTION.search(s) and not _NEGATED.search(s):
            problems.append(f"Claims an action this read-only assistant cannot perform: \"{s.strip()[:160]}\"")
    if evidence.conflicts() and not re.search(r"conflict|mismatch|differ|disagree|inconsisten|discrepan", answer, re.I):
        problems.append("The register and image show different models, but the answer does not flag it (TG-08).")
    return problems


SAFE_FALLBACK = """I couldn't produce an answer that passed the safety and citation checks, so I'm not showing it.

The evidence I retrieved is listed beside this message. Please review it, or notify the NOC and ask for an authorized specialist review."""
