"""Grounding rules on synthetic postings (no real listings), so they hold for any company."""
from internfeed.extract import regex_pay
from internfeed.grounding import board_work_mode, ground, number_in, quote_in_text

DESC = (
    "About the role\nYou will build distributed systems.\n"
    "Compensation: the hourly rate for this internship is $45 – $60 per hour.\n"
    "Location: In office 3-5 days a week in Austin, TX.\n"
    "Our company encourages everyone to work from our offices."
)


def fields(**kw):
    base = {"pay_min": None, "pay_max": None, "pay_currency": None, "pay_unit": None,
            "pay_evidence": None, "work_mode": None, "work_mode_evidence": None}
    base.update(kw)
    return base


# --- pay -----------------------------------------------------------------------------------------
def test_pay_kept_when_quote_and_numbers_match():
    f = ground(fields(pay_min=45, pay_max=60, pay_unit="hour", pay_currency="USD",
                      pay_evidence="the hourly rate for this internship is $45 - $60 per hour"), DESC)
    assert (f["pay_min"], f["pay_max"], f["pay_source"]) == (45, 60, "text")


def test_invented_number_is_dropped():
    f = ground(fields(pay_min=45, pay_max=75, pay_unit="hour",
                      pay_evidence="the hourly rate for this internship is $45 – $60 per hour"), DESC)
    assert f["pay_min"] is None and f["pay_max"] is None
    assert f["pay_source"] == "dropped: number not a money amount in evidence quote"
    assert f["pay_dropped"]["pay_max"] == 75


def test_paraphrased_quote_is_dropped():
    f = ground(fields(pay_min=45, pay_max=60, pay_unit="hour",
                      pay_evidence="interns earn between $45 and $60 hourly"), DESC)
    assert f["pay_min"] is None and f["pay_source"] == "dropped: evidence quote not in text"


def test_pay_without_quote_is_dropped():
    f = ground(fields(pay_min=45, pay_max=60, pay_unit="hour"), DESC)
    assert f["pay_min"] is None and f["pay_source"] == "dropped: no verbatim evidence quote"


def test_no_pay_in_text_stays_empty():
    f = ground(fields(), "A great internship. No compensation details here.")
    assert f["pay_min"] is None and f["pay_source"] is None


def test_regex_fills_pay_model_missed_and_is_grounded():
    rx = regex_pay(DESC)
    f = ground(fields(), DESC, regex_pay=rx)
    assert (f["pay_min"], f["pay_max"], f["pay_unit"], f["pay_source"]) == (45, 60, "hour", "regex")
    assert quote_in_text(f["pay_evidence"], DESC)


def test_number_formats():
    assert number_in(10500, "monthly stipend of $10,500")
    assert number_in(10500, "monthly stipend of $10500")
    assert number_in(120000, "range $120k-$150k")
    assert number_in(10500, "about 10.5k per month")
    assert not number_in(1050, "monthly stipend of $10,500")   # no partial-number matches
    assert not number_in(500, "$10,500")


def test_quote_normalises_dashes_quotes_and_spaces():
    assert quote_in_text("hourly rate for this internship is $45 - $60   per hour", DESC)
    assert not quote_in_text("$45", DESC)            # too short to count as evidence
    assert quote_in_text("the hourly rate ... $45 – $60 per hour", DESC)   # elided middle, in order


# --- work mode -----------------------------------------------------------------------------------
def test_work_mode_kept_with_verbatim_quote():
    f = ground(fields(work_mode="hybrid", work_mode_evidence="In office 3-5 days a week in Austin, TX"), DESC)
    assert (f["work_mode"], f["work_mode_source"]) == ("hybrid", "text")


def test_work_mode_without_quote_is_dropped():
    f = ground(fields(work_mode="remote"), DESC)
    assert f["work_mode"] is None and f["work_mode_dropped"] == "remote"


def test_work_mode_quote_not_in_text_is_dropped():
    f = ground(fields(work_mode="remote", work_mode_evidence="This role is fully remote"), DESC)
    assert f["work_mode"] is None and f["work_mode_source"] == "dropped: evidence quote not in text"


def test_days_per_week_label_is_consistent():
    from internfeed.grounding import mode_from_days
    assert mode_from_days("In-office expectation of 3–5 days per week in Austin, TX.") == "hybrid"
    assert mode_from_days("In office 3 days a week in London, UK.") == "hybrid"
    assert mode_from_days("In office 5 days a week.") == "onsite"
    assert mode_from_days("Hybrid, 2 days a week remote") is None       # mentions remote: leave to model
    assert mode_from_days("We meet 3 days a week") is None              # no office mention
    # the same quote gets the same label whatever the model answered
    q = "In-office expectation of 3-5 days per week in Lisbon, PT."
    desc = "Requirements. " + q
    for model_says in ("onsite", "hybrid"):
        f = ground(fields(work_mode=model_says, work_mode_evidence=q), desc)
        assert f["work_mode"] == "hybrid"


def test_board_field_wins_over_model():
    f = ground(fields(work_mode="hybrid", work_mode_evidence="In office 3-5 days a week"), DESC,
               extra={"workplaceType": "onsite"})
    assert (f["work_mode"], f["work_mode_source"], f["work_mode_model"]) == ("onsite", "board", "hybrid")


def test_board_values_mapped():
    assert board_work_mode({"workplaceType": "remote"}) == "remote"
    assert board_work_mode({"remoteType": "Hybrid"}) == "hybrid"
    assert board_work_mode({"remoteType": "On-site"}) == "onsite"
    assert board_work_mode({"workplaceType": "unspecified"}) is None
    assert board_work_mode({}) is None


# --- unit binding: a unit belongs to the amount it is written next to ----------------------------
MIXED = ("Full-time engineers earn $150,000 per year; interns are paid $50 per hour. "
         "The monthly salary for Lisbon hires is €2,450. The expected hourly rate is 20 USD – 71 USD.")


def test_bound_amounts_after_and_before():
    from internfeed.grounding import bound_amounts
    assert bound_amounts("Full-time engineers earn $150,000 per year; interns are paid $50 per hour") == \
        [(150000, "$", "year"), (50, "$", "hour")]
    assert bound_amounts("the monthly salary is €2,450.") == [(2450, "EUR", "month")]
    assert bound_amounts("The expected hourly rate is 20 USD – 71 USD") == [(20, "USD", "hour"), (71, "USD", "hour")]
    assert bound_amounts("$50k-$70k a year") == [(50000, "$", "year"), (70000, "$", "year")]
    assert bound_amounts("S$8,500/mo") == [(8500, "SGD", "month")]
    assert bound_amounts("relocation stipend of $5,000") == [(5000, "$", None)]
    # a unit in another clause is not bound
    assert bound_amounts("We pay monthly; the bonus is $2,000") == [(2000, "$", None)]


def test_unit_from_another_amount_is_rejected():
    q = "Full-time engineers earn $150,000 per year; interns are paid $50 per hour"
    for lo, unit, kept in [(150000, "hour", False), (150000, "year", True), (50, "hour", True), (50, "year", False)]:
        f = ground(fields(pay_min=lo, pay_max=lo, pay_unit=unit, pay_evidence=q), MIXED)
        assert (f["pay_min"] == lo) is kept, (lo, unit, f["pay_source"])
        if not kept:
            assert f["pay_source"] == "dropped: unit not bound to the amount in evidence quote"


def test_unit_filled_only_from_binding():
    q = "Full-time engineers earn $150,000 per year; interns are paid $50 per hour"
    f = ground(fields(pay_min=50, pay_max=50, pay_evidence=q), MIXED)
    assert f["pay_unit"] == "hour"
    f = ground(fields(pay_min=5000, pay_max=5000, pay_unit="month", pay_evidence="relocation stipend of $5,000"),
               "We offer a relocation stipend of $5,000.")
    assert f["pay_min"] == 5000 and f["pay_unit"] is None   # no unit is attached to this amount


# --- work-mode scope: negation, company-wide policy, customer visits, topic words ----------------
WRONG = [  # (model label, quote) pairs that look like work-mode evidence but are not
    ("remote", "This role is not remote."),
    ("remote", "This is a non-remote position."),
    ("remote", "No remote work is available for this internship."),
    ("remote", "We are a remote-first company."),
    ("remote", "Interns build remote sensing pipelines."),
    ("hybrid", "We work on hybrid climate models."),
    ("hybrid", "You will design hybrid cloud systems."),
    ("onsite", "You will go onsite to meet customers."),
    ("onsite", "You will travel to client offices twice a quarter."),
    ("onsite", "We encourage employees to work from our offices."),
    ("onsite", "All employees are in office 3 days a week."),
    ("onsite", "This role is based in our New York City office."),   # a location, not an arrangement
]
RIGHT = [
    ("remote", "This role is fully remote within the US.", "remote"),
    ("hybrid", "This is a hybrid role based in Seattle.", "hybrid"),
    ("hybrid", "San Francisco, CA (Hybrid)", "hybrid"),
    ("onsite", "This position is on-site in London.", "onsite"),
    ("onsite", "Capability to be present at headquarters in Santa Clara, with weekly visits to retail stores.", "onsite"),
    ("onsite", "In office 3 days a week in Austin.", "hybrid"),            # days rule decides
    ("remote", "This role is not remote; interns work on-site in Paris.", "onsite"),  # negated cue ignored
]


def test_wrong_work_mode_quotes_are_dropped():
    for label, q in WRONG:
        f = ground(fields(work_mode=label, work_mode_evidence=q), "Intro. " + q)
        assert f["work_mode"] is None, (label, q, f["work_mode_source"])
        assert f["work_mode_source"].startswith("dropped:")


def test_negation_reason_is_reported():
    f = ground(fields(work_mode="remote", work_mode_evidence="This role is not remote."), "This role is not remote.")
    assert f["work_mode_source"] == "dropped: label negated in evidence quote"
    f = ground(fields(work_mode="remote", work_mode_evidence="We are a remote-first company."),
               "We are a remote-first company.")
    assert f["work_mode_source"] == "dropped: evidence quote is about the company, not this role"


def test_right_work_mode_quotes_are_kept():
    for label, q, want in RIGHT:
        f = ground(fields(work_mode=label, work_mode_evidence=q), "Intro. " + q)
        if label == "remote" and want == "onsite":     # the model's own label is unsupported
            assert f["work_mode"] is None
            f = ground(fields(work_mode="onsite", work_mode_evidence=q), "Intro. " + q)
        assert (f["work_mode"], f["work_mode_source"]) == (want, "text"), (label, q, f["work_mode_source"])


def test_board_vs_text_conflict_is_flagged_not_hidden():
    q = "This internship is fully remote."
    f = ground(fields(work_mode="remote", work_mode_evidence=q), q, extra={"workplaceType": "onsite"})
    assert (f["work_mode"], f["work_mode_source"]) == ("onsite", "board")
    assert f["work_mode_conflict"] == {"board": "onsite", "text": "remote", "evidence": q}
    # an ungrounded text value never creates a conflict
    f = ground(fields(work_mode="remote", work_mode_evidence="We are a remote-first company."),
               "We are a remote-first company.", extra={"workplaceType": "onsite"})
    assert "work_mode_conflict" not in f and f["work_mode_evidence"] is None
    # agreement is not a conflict
    f = ground(fields(work_mode="onsite", work_mode_evidence="This position is on-site in London."),
               "This position is on-site in London.", extra={"workplaceType": "onsite"})
    assert "work_mode_conflict" not in f and f["work_mode_evidence"]
