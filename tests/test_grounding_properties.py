"""Property-based tests: the grounding guarantees must hold for ANY posting text and ANY model output.

Hypothesis generates thousands of random postings (pay sentences in several currencies and units,
years, headcounts, relocation bonuses, salaries for other roles, work-mode sentences, noise) and
random "model outputs" (values copied from the text, off-by-one values, invented numbers, real
quotes, edited quotes, invented quotes, wrong units/currencies/modes). After `ground()`:

  P1  every published pay number is a currency-marked amount inside a quote that is really in the text
  P2  a published pay unit is the one bound to that amount in the quote; currency matches its marker (or a "$" the currency is compatible with)
  P3  a published work mode comes from the board field, or from a real quote that supports the label
  P4  ground() never invents: every published value was proposed by the model, the board or the regex
  P5  ground() is idempotent (running it twice changes nothing)
  P6  changing any grounded pay number by even 1 makes it unpublishable
  P7  a published text work mode never rests on a negated cue, a company-wide policy sentence,
      a customer visit or a topic word ("hybrid models"): such quotes alone never publish a mode
  P8  a board/text conflict is flagged exactly when a grounded text mode differs from the board
"""
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from internfeed.extract import regex_pay
from internfeed.grounding import (PAY_FIELDS, UNIT_WORDS, _DOLLARS, board_work_mode, check_mode_in, ground,
                                  bound_amounts, mode_from_days, mode_supported, money_amounts,
                                  quote_in_text)

SETTINGS = settings(max_examples=1500, deadline=None,
                    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much])

CURRENCIES = [("$", "", "USD"), ("€", "", "EUR"), ("£", "", "GBP"), ("S$", "", "SGD"),
              ("", " USD", "USD"), ("", " CAD", "CAD"), ("US$", "", "USD")]
UNITS = [("per hour", "hour"), ("/hr", "hour"), ("an hour", "hour"), ("per month", "month"),
         ("monthly", "month"), ("/mo", "month"), ("per year", "year"), ("annually", "year"),
         ("per week", "week"), ("", None)]
amount = st.integers(min_value=10, max_value=250_000)


def fmt(v: int, comma: bool) -> str:
    return f"{v:,}" if comma else str(v)


@st.composite
def pay_sentence(draw):
    pre, suf, code = draw(st.sampled_from(CURRENCIES))
    lo = draw(amount)
    hi = lo + draw(st.integers(min_value=0, max_value=50_000))
    comma = draw(st.booleans())
    unit_txt, unit = draw(st.sampled_from(UNITS))
    rng = draw(st.booleans())
    money = f"{pre}{fmt(lo, comma)}{suf}" + (f" - {pre}{fmt(hi, comma)}{suf}" if rng else "")
    lead = draw(st.sampled_from(["The pay for this internship is", "Compensation:", "Expected rate:",
                                 "Interns earn", "Base pay range"]))
    return f"{lead} {money} {unit_txt}.".replace("  ", " "), (lo, hi if rng else lo, unit, code)


distractor = st.sampled_from([
    "Summer 2027 internship.", "We have 12,000 employees.", "Relocation stipend of $5,000.",
    "Full-time engineers earn $150,000 per year.", "Founded in 2009.", "Apply by 2027-01-15.",
    "Our 401(k) plan matches 4%.", "Valued at $2,000,000,000.", "Teams of 8-12 people.",
    "Our company encourages everyone to work from our offices.", "We work on hybrid climate models.",
    "You will go onsite to customers.", "Travel up to 25%.", "We are a remote-first company.",
    "This role is not remote.", "This is a non-remote position.", "We build remote sensing tools.",
    "All employees are in office 3 days a week.", "You will travel to client offices.",
])
# sentences that must never on their own publish a work mode
TRAPS = ["Our company encourages everyone to work from our offices.", "We work on hybrid climate models.",
         "You will go onsite to customers.", "We are a remote-first company.", "This role is not remote.",
         "This is a non-remote position.", "We build remote sensing tools.",
         "All employees are in office 3 days a week.", "You will travel to client offices."]
mode_sentence = st.sampled_from([
    ("In office 3-5 days a week in Austin, TX.", "hybrid"), ("In office 5 days a week.", "onsite"),
    ("This role is fully remote within the US.", "remote"), ("This is a hybrid role.", "hybrid"),
    ("You must be present at our headquarters daily.", "onsite"),
    ("This position is on-site in London.", "onsite"),
])
noise = st.text(alphabet="abcdefghijklmnopqrstuvwxyz ,.\n0123456789$-", max_size=80)


@st.composite
def posting(draw):
    parts = draw(st.lists(distractor, max_size=4))
    pays = draw(st.lists(pay_sentence(), max_size=2))
    modes = draw(st.lists(mode_sentence, max_size=1))
    parts += [s for s, _ in pays] + [s for s, _ in modes] + [draw(noise)]
    parts = draw(st.permutations(parts))
    text = " ".join(parts)
    return text, pays, modes


@st.composite
def model_output(draw, text, pays, modes):
    """A model answer: sometimes right, often wrong in some way."""
    f = {k: None for k in PAY_FIELDS}
    f.update(pay_evidence=None, work_mode=None, work_mode_evidence=None)
    words = text.split()

    def any_quote():
        kind = draw(st.sampled_from(["real", "edited", "invented", "none", "pay"]))
        if kind == "pay" and pays:
            return draw(st.sampled_from(pays))[0]
        if kind == "real" and len(words) > 2:
            i = draw(st.integers(0, len(words) - 2))
            j = draw(st.integers(i + 1, min(len(words), i + 12)))
            return " ".join(words[i:j])
        if kind == "edited" and pays:
            s = draw(st.sampled_from(pays))[0]
            return s.replace("0", "5", 1)
        if kind == "invented":
            return draw(st.sampled_from(["Interns are paid $55 per hour.", "This role is remote.",
                                         "Pay is €3,000 per month."]))
        return None

    if draw(st.booleans()):
        if pays and draw(st.booleans()):
            s, (lo, hi, unit, code) = draw(st.sampled_from(pays))
            lo += draw(st.sampled_from([0, 0, 0, 1, -1, 1000]))
            f.update(pay_min=lo, pay_max=hi, pay_unit=draw(st.sampled_from([unit, "hour", "year", None])),
                     pay_currency=draw(st.sampled_from([code, "USD", "EUR", None])), pay_evidence=any_quote())
        else:
            v = draw(amount)
            f.update(pay_min=v, pay_max=v + draw(st.integers(0, 100)),
                     pay_unit=draw(st.sampled_from(["hour", "month", "year", None])),
                     pay_currency=draw(st.sampled_from(["USD", "EUR", None])), pay_evidence=any_quote())
    if draw(st.booleans()):
        f["work_mode"] = draw(st.sampled_from(["onsite", "hybrid", "remote"]))
        f["work_mode_evidence"] = draw(st.sampled_from([m for m, _ in modes] or ["x"])) \
            if modes and draw(st.booleans()) else any_quote()
    return f


@st.composite
def case(draw):
    text, pays, modes = draw(posting())
    f = draw(model_output(text, pays, modes))
    extra = draw(st.sampled_from([{}, {}, {"workplaceType": "onsite"}, {"remoteType": "Hybrid"},
                                  {"workplaceType": "unspecified"}]))
    return text, f, extra


def run(text, f, extra):
    rx = regex_pay(text)
    return ground(dict(f), text, extra, rx if rx and rx.get("unit") else None), rx


def same(a, b):
    return abs(a - b) <= 0.005 * max(abs(a), abs(b), 1)


@SETTINGS
@given(case())
def test_p1_p2_published_pay_is_grounded(c):
    text, f, extra = c
    out, _ = run(text, f, extra)
    nums = [v for v in (out["pay_min"], out["pay_max"]) if v is not None]
    if not nums:
        return
    ev = out["pay_evidence"]
    assert out["pay_source"] in ("text", "regex")
    assert quote_in_text(ev, text), "P1: evidence quote must be in the posting"
    amts = money_amounts(ev)
    for v in nums:
        assert any(same(v, a) for a, _ in amts), f"P1: {v} is not a money amount in {ev!r}"
    if out["pay_unit"]:
        units = {u for v in nums for a, _, u in bound_amounts(ev) if same(v, a)}
        assert out["pay_unit"] in units, "P2: unit must be bound to the published amount in the quote"
    if out["pay_currency"]:
        codes = {c for _, c in amts}
        assert out["pay_currency"] in codes or ("$" in codes and out["pay_currency"] in _DOLLARS), "P2: currency"


@SETTINGS
@given(case())
def test_p3_published_work_mode_is_grounded(c):
    text, f, extra = c
    out, _ = run(text, f, extra)
    if not out["work_mode"]:
        return
    if out["work_mode_source"] == "board":
        assert out["work_mode"] == board_work_mode(extra)
    else:
        assert out["work_mode_source"] == "text"
        ev = out["work_mode_evidence"]
        assert quote_in_text(ev, text), "P3: work-mode quote must be in the posting"
        assert check_mode_in(out["work_mode"], ev, text) == (out["work_mode"], "text"), \
            "P3: label must be supported by its quote"


@SETTINGS
@given(case())
def test_p4_never_invents(c):
    text, f, extra = c
    out, rx = run(text, f, extra)
    for k in ("pay_min", "pay_max"):
        if out[k] is not None:
            assert out[k] == f[k] or (rx and out[k] in (rx["min"], rx["max"])), f"P4: {k} invented"
    if out["pay_unit"] and out["pay_unit"] != f["pay_unit"]:
        assert out["pay_unit"] in UNIT_WORDS          # only filled from what the quote states
    if out["work_mode"]:
        allowed = {f["work_mode"], board_work_mode(extra), mode_from_days(out.get("work_mode_evidence"))}
        assert out["work_mode"] in allowed, "P4: work mode invented"


@SETTINGS
@given(case())
def test_p5_idempotent(c):
    text, f, extra = c
    once, _ = run(text, f, extra)
    twice = ground(dict(once), text, extra, None)
    for k in PAY_FIELDS + ("work_mode",):
        assert once[k] == twice[k], f"P5: {k} changed on second pass"


@SETTINGS
@given(posting(), st.sampled_from([1, -1, 10, 1000]))
def test_p6_any_changed_number_is_rejected(p, delta):
    text, pays, _ = p
    assume(pays)
    s, (lo, hi, unit, code) = pays[0]
    good = {"pay_min": lo, "pay_max": hi, "pay_unit": unit, "pay_currency": code, "pay_evidence": s,
            "work_mode": None, "work_mode_evidence": None}
    out = ground(dict(good), text)
    assert out["pay_min"] == lo, f"the correct answer must be kept: {out['pay_source']}"
    assume(not any(same(lo + delta, a) for a, _ in money_amounts(s)))
    bad = ground(dict(good, pay_min=lo + delta), text)
    assert bad["pay_min"] is None, "P6: a changed number must be dropped"


@SETTINGS
@given(st.lists(st.sampled_from(TRAPS), min_size=1, max_size=4), st.data())
def test_p7_traps_never_publish_a_work_mode(traps, data):
    text = " ".join(traps)
    words = text.split()
    i = data.draw(st.integers(0, len(words) - 1))
    j = data.draw(st.integers(i + 1, len(words)))
    quote = data.draw(st.sampled_from([" ".join(words[i:j]), *traps]))
    mode = data.draw(st.sampled_from(["onsite", "hybrid", "remote"]))
    out = ground({k: None for k in PAY_FIELDS} | {"pay_evidence": None, "work_mode": mode,
                                                   "work_mode_evidence": quote}, text)
    assert out["work_mode"] is None, f"P7: {mode!r} published from {quote!r}"


@SETTINGS
@given(case())
def test_p8_conflict_flag_is_exact(c):
    text, f, extra = c
    out, _ = run(text, f, extra)
    board = board_work_mode(extra)
    grounded = None
    if f["work_mode"]:
        m, why = check_mode_in(f["work_mode"], f["work_mode_evidence"], text)
        grounded = m if why == "text" else None
    want = bool(board and grounded and grounded != board)
    assert bool(out.get("work_mode_conflict")) == want, "P8"
    if want:
        assert out["work_mode"] == board and out["work_mode_conflict"]["text"] == grounded
