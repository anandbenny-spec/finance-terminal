"""MPC resolutions (Prompt 01 B6; Spec 01 §2 "RBI rates", "RBI votes (D4)", "Dissents (F23)", "Projections"; §3.3):
the parser and its page checks, against synthetic resolutions in the real template (policy_docs; real pages stay out of
the repo). The last tests read the 49 resolutions saved in data/fixtures/rbi (the private fixtures repo) when they're on
this machine, and check the spot values of Prompt 01 B6's done-when."""
import csv
import os
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from policy_docs import mpc_new, mpc_old, mpc_title, rbi_page

from ft.engines.document.text import sentence_spans
from ft.jobs.tasks.rbi_documents import WARN_CHECKS
from ft.policy import rbi_resolution as rr

FIXTURES = Path(os.environ.get("FT_FIXTURES", Path(__file__).resolve().parents[2] / "data" / "fixtures"))
URL = "https://rbi.org.in/scripts/BS_PressReleaseDisplay.aspx?prid=91234"
OLD_MEMBERS = ["Dr. Ada Rao", "Dr. Ben Iyer", "Prof. Cara N. Das", "Dr. Dev K. Shah", "Shri Eli Paul", "Shri Fay Roy"]


def page(body: str, *, day: str = "May 04, 2040", title: str | None = None) -> bytes:
    return rbi_page(body, title=title or mpc_title("May 2 to 4, 2040"), day=day).encode()


def parse(body: str, **kw) -> rr.Resolution:
    return rr.parse(page(body, **kw), URL)


def values(r: rr.Resolution) -> dict:
    return {k: (str(v.value), v.stated_bps, v.stated_from and str(v.stated_from), v.direction) for k, v in r.rates.items()}


def projections(r: rr.Resolution) -> dict:
    return {(p.variable, p.target_label): (str(p.value) if p.value is not None else f"{p.low}-{p.high}")
            for p in r.projections}


def votes(r: rr.Resolution, decision: int) -> dict:
    return {v.name: (v.voted_change_bps, v.stance_vote, v.is_dissent) for v in rr.member_votes(r, decision)}


CUT = mpc_old(
    decision="reduce the policy repo rate under the liquidity adjustment facility (LAF) by 25 basis points from 6.5 "
             "per cent to 6.25 per cent with immediate effect.",
    consequently="Consequently, the reverse repo rate under the LAF stands adjusted to 6.0 per cent, and the marginal "
                 "standing facility (MSF) rate and the Bank Rate to 6.5 per cent.",
    stance="The MPC also decided to change the monetary policy stance from calibrated tightening to neutral.",
    projections=[
        "In the April policy, CPI inflation was projected at 2.4 per cent for Q4:2039-40 and 2.9-3.0 per cent for H1.",
        ("Taking these factors into consideration, the path of CPI inflation is revised to 3.0-3.1 per cent for "
        "H1:2040-41 and to 3.4-3.7 per cent for H2:2040-41, with risks broadly balanced (Chart 1)."),
        ("Taking into consideration the above factors, GDP growth for 2040-41 is revised downwards from 7.2 per cent in "
        "the April policy to 7.0 per cent – in the range of 6.4-6.7 per cent for H1:2040-41 and 7.2-7.5 per cent for "
        "H2 – with risks evenly balanced (Chart 2).")],
    votes=[("The decision to change the monetary policy stance was unanimous. As regards the reduction in the policy "
           "repo rate, Dr. Ada Rao, Dr. Ben Iyer, Prof. Cara N. Das and Shri Fay Roy voted in favour of the decision. "
           "Dr. Dev K. Shah and Shri Eli Paul voted to keep the policy rate unchanged.")])


def test_an_old_era_cut_rates_stance_projections_and_votes():
    r = parse(CUT, day="May 04, 2019")
    assert (r.title, r.page_date, r.url) == (mpc_title("May 2 to 4, 2040"), date(2019, 5, 4),
                                             "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=91234")
    assert r.external_key == "/Scripts/BS_PressReleaseDisplay.aspx?prid=91234"
    assert values(r) == {"repo": ("6.25", -25, "6.5", -1), "reverse_repo": ("6.0", None, None, None),
                         "msf": ("6.5", None, None, None), "bank_rate": ("6.5", None, None, None)}
    s, e = r.repo.sentence
    assert r.text.text[s:e].startswith("reduce the policy repo rate")
    assert r.stance.label == "neutral"
    assert projections(r) == {("cpi", "H1 2040-41"): "3.0-3.1", ("cpi", "H2 2040-41"): "3.4-3.7",
                              ("gdp", "FY 2040-41"): "7.0", ("gdp", "H1 2040-41"): "6.4-6.7",
                              ("gdp", "H2 2040-41"): "7.2-7.5"}          # not the April vintage it restates
    gdp = next(p for p in r.projections if p.target_label == "H2 2040-41" and p.variable == "gdp")
    assert (gdp.target_start, gdp.target_end, gdp.low, gdp.high) == (date(2040, 10, 1), date(2041, 3, 31),
                                                                     Decimal("7.2"), Decimal("7.5"))
    assert r.unparsed == () and r.problems == ()
    assert r.votes.members_from == "vote sentences" and len(r.votes.members) == 6
    assert votes(r, -25) == {"Dr. Ada Rao": (-25, "neutral", False), "Dr. Ben Iyer": (-25, "neutral", False),
                             "Prof. Cara N. Das": (-25, "neutral", False), "Shri Fay Roy": (-25, "neutral", False),
                             "Dr. Dev K. Shah": (0, "neutral", True), "Shri Eli Paul": (0, "neutral", True)}
    shah = next(v for v in rr.member_votes(r, -25) if v.name == "Dr. Dev K. Shah")
    assert shah.dissent_text == "voted to keep the policy rate unchanged"
    assert all(c.passed for c in rr.checks(r, date(2019, 5, 4)))


def test_an_off_cycle_cut_with_a_wider_corridor_and_quantum_votes():
    r = parse(mpc_old(
        decision="reduce the policy repo rate under the liquidity adjustment facility (LAF) by 75 basis points to 4.40 "
                 "per cent from 5.15 per cent with immediate effect;",
        consequently="accordingly, the marginal standing facility (MSF) rate and the Bank Rate stand reduced to 4.65 "
                     "per cent from 5.40 per cent;</p><p>further, consequent upon the widening of the LAF corridor, "
                     "the reverse repo rate under the LAF stands reduced by 90 basis points to 4.0 per cent.",
        stance="The MPC also decided to continue with the accommodative stance as long as it is necessary to revive "
               "growth.",
        votes=[("All members voted for a reduction in the policy repo rate and maintaining the accommodative stance as "
               "long as it is necessary to revive growth."),
               ("Dr. Ada Rao, Dr. Ben Iyer, Prof. Cara N. Das and Shri Fay Roy voted for a 75 bps reduction in the policy "
               "repo rate. Dr. Dev K. Shah voted for a 50 bps reduction in the policy repo rate, while Shri Eli Paul "
               "voted for a reduction by 25 bps.")]))
    assert values(r) == {"repo": ("4.40", -75, "5.15", -1), "msf": ("4.65", None, "5.40", -1),
                         "bank_rate": ("4.65", None, "5.40", -1), "reverse_repo": ("4.0", -90, None, -1)}
    assert r.stance.label == "accommodative" and r.projections == ()
    v = votes(r, -75)
    assert v["Dr. Dev K. Shah"] == (-50, "accommodative", True) and v["Shri Eli Paul"] == (-25, "accommodative", True)
    assert v["Shri Fay Roy"] == (-75, "accommodative", False) and len(v) == 6


SDF_HIKE = mpc_old(
    decision="Increase the policy repo rate under the liquidity adjustment facility (LAF) by 35 basis points to 6.25 "
             "per cent with immediate effect.",
    consequently="Consequently, the standing deposit facility (SDF) rate stands adjusted to 6.00 per cent and the "
                 "marginal standing facility (MSF) rate and the Bank Rate to 6.50 per cent.",
    stance="The MPC also decided to remain focused on withdrawal of accommodation to ensure that inflation remains "
           "within the target going forward, while supporting growth.",
    votes=[("Dr. Ada Rao, Dr. Ben Iyer, Prof. Cara N. Das, Shri Eli Paul and Shri Fay Roy voted to increase the policy "
           "repo rate by 35 basis points. Dr. Dev K. Shah voted against the repo rate hike."),
           ("Dr. Ada Rao, Prof. Cara N. Das, Shri Eli Paul and Shri Fay Roy voted to remain focused on withdrawal of "
           "accommodation to ensure that inflation remains within the target going forward, while supporting growth. "
           "Dr. Ben Iyer and Dr. Dev K. Shah voted against this part of the resolution.")],
    projections=[("Taking all these factors into consideration, the real GDP growth for 2040-41 is projected at 6.8 per "
                 "cent with Q3 at 4.4 per cent and Q4 at 4.2 per cent, with risks evenly balanced."),
                 "CPI inflation for Q1:2041-42 is projected at 5.0 per cent and for Q2 at 5.4 per cent (Chart 1)."])


def test_the_sdf_era_against_the_hike_and_stance_dissents():
    r = parse(SDF_HIKE, day="Dec 07, 2040")
    assert values(r) == {"repo": ("6.25", 35, None, 1), "sdf": ("6.00", None, None, None),
                         "msf": ("6.50", None, None, None), "bank_rate": ("6.50", None, None, None)}
    assert r.stance.label == "withdrawal of accommodation"
    assert projections(r) == {("gdp", "FY 2040-41"): "6.8", ("gdp", "Q3 2040-41"): "4.4", ("gdp", "Q4 2040-41"): "4.2",
                              ("cpi", "Q1 2041-42"): "5.0", ("cpi", "Q2 2041-42"): "5.4"}
    v = {x.name: x for x in rr.member_votes(r, 35)}
    assert (v["Dr. Dev K. Shah"].voted_change_bps, v["Dr. Dev K. Shah"].stance_vote) == (None, "against")
    assert v["Dr. Dev K. Shah"].dissent_text == ("voted against the repo rate hike; voted against this part of the "
                                                "resolution")
    assert (v["Dr. Ben Iyer"].voted_change_bps, v["Dr. Ben Iyer"].stance_vote, v["Dr. Ben Iyer"].is_dissent) == \
        (35, "against", True)
    assert sum(x.is_dissent for x in v.values()) == 2                      # each member counted once
    assert all(c.passed for c in rr.checks(r, date(2040, 12, 7)))


def test_named_with_all_members_except_and_reservations():
    r = parse(mpc_old(
        decision="keep the policy repo rate under the liquidity adjustment facility (LAF) unchanged at 4.0 per cent.",
        consequently="The reverse repo rate under the LAF remains unchanged at 3.35 per cent and the marginal standing "
                     "facility (MSF) rate and the Bank Rate at 4.25 per cent.",
        stance="The MPC also decided to continue with the accommodative stance as long as necessary.",
        votes=[("All members of the MPC – Dr. Ada Rao; Dr. Ben Iyer; Prof. Cara N. Das; Dr. Dev K. Shah; Shri Eli Paul; "
               "and Shri Fay Roy – unanimously voted to keep the policy repo rate unchanged at 4.0 per cent."),
               ("All members, namely, Dr. Ada Rao, Dr. Ben Iyer, Dr. Dev K. Shah, Shri Eli Paul and Shri Fay Roy, except "
               "Prof. Cara N. Das, voted to continue with the accommodative stance as long as necessary. Prof. Cara N. "
               "Das expressed reservations on this part of the resolution.")]), day="Oct 08, 2039")
    assert values(r)["repo"] == ("4.0", None, None, 0) and values(r)["reverse_repo"][0] == "3.35"
    v = votes(r, 0)
    assert v["Prof. Cara N. Das"] == (0, "against", True) and v["Dr. Ada Rao"] == (0, "accommodative", False)
    assert len(v) == 6 and sum(x[2] for x in v.values()) == 1
    das = next(x for x in rr.member_votes(r, 0) if x.name == "Prof. Cara N. Das")
    assert das.dissent_text == "expressed reservations on this part of the resolution"


NEW = mpc_new(
    no=73, days="October 5 to 7, 2040", chair="Shri Gita Mehra",
    members=["Dr. Hari Lal", "Shri Ivan Sen", "Prof. Jaya Ram", "Dr. Kiran Bose", "Shri Lata Nair"],
    decision="voted unanimously to increase the policy repo rate under the liquidity adjustment facility (LAF) by 25 "
             "bps to 5.50 per cent. Consequently, the standing deposit facility (SDF) rate stands adjusted at 5.25 per "
             "cent and the marginal standing facility (MSF) rate and the Bank Rate at 5.75 per cent.",
    stance="change the stance to calibrated tightening.",
    projections=[("Taking all these factors into consideration, real GDP growth for 2040-41 is projected at (-)7.5 per "
                 "cent, with Q2 at 7.2 per cent; and Q3 and Q4 at 6.5 per cent each."),
                 ("Considering all factors, CPI inflation is projected to be 5.2 per cent for 2040-41 with Q2 at 4.9 per "
                 "cent; Q3 at 6.0 per cent; and Q4 at 5.7 per cent (Chart 2). CPI inflation for Q1:2041-42 and Q2 are "
                 "projected at 3.9 per cent and 4.0 per cent, respectively."),
                 "Core inflation is projected at 4.4 per cent for 2040-41."],
    rationale=[("Considering all these factors, the MPC unanimously voted to increase the policy repo rate by 25 basis "
               "points to 5.50 per cent. The MPC also decided to change the stance to calibrated tightening."),
               ("Two members - Dr. Hari Lal and Prof. Jaya Ram - were of the view that the stance be retained at "
               "neutral.")])


def test_a_new_era_resolution_names_its_members_and_dissenters():
    r = parse(NEW, day="Oct 07, 2040", title=mpc_title("October 5 to 7, 2040"))
    assert values(r) == {"repo": ("5.50", 25, None, 1), "sdf": ("5.25", None, None, None),
                         "msf": ("5.75", None, None, None), "bank_rate": ("5.75", None, None, None)}
    assert r.stance.label == "calibrated tightening" and r.meeting_no == 73
    assert r.votes.members_from == "attendance" and r.votes.members[0] == "Shri Gita Mehra"
    assert projections(r) == {("gdp", "FY 2040-41"): "-7.5", ("gdp", "Q2 2040-41"): "7.2", ("gdp", "Q3 2040-41"): "6.5",
                              ("gdp", "Q4 2040-41"): "6.5", ("cpi", "FY 2040-41"): "5.2", ("cpi", "Q2 2040-41"): "4.9",
                              ("cpi", "Q3 2040-41"): "6.0", ("cpi", "Q4 2040-41"): "5.7", ("cpi", "Q1 2041-42"): "3.9",
                              ("cpi", "Q2 2041-42"): "4.0"}                  # no core inflation
    v = {x.name: x for x in rr.member_votes(r, 25)}
    assert len(v) == 6 and all(x.voted_change_bps == 25 for x in v.values())
    assert {n for n, x in v.items() if x.is_dissent} == {"Dr. Hari Lal", "Prof. Jaya Ram"}
    assert v["Dr. Hari Lal"].stance_vote == "neutral" and v["Shri Ivan Sen"].stance_vote == "calibrated tightening"
    assert v["Shri Ivan Sen"].stance_how == "elimination" and v["Dr. Hari Lal"].rate_how == "all members"
    assert v["Dr. Hari Lal"].dissent_text == "were of the view that the stance be retained at neutral"


def test_a_title_without_its_period_and_a_preferred_stance_are_read():
    """The 4 Dec 2026 resolution writes "Dr Nagesh Kumar" with no period, and the stance votes as "preferred the
    stance" and "retained his view". Invented names in that shape."""
    r = parse(mpc_new(
        no=74, days="December 2 to 4, 2040", chair="Shri Gita Mehra",
        members=["Dr. Hari Lal", "Shri Ivan Sen", "Prof. Jaya Ram", "Dr. Kiran Bose", "Shri Lata Nair"],
        decision="voted to increase the policy repo rate under the liquidity adjustment facility (LAF) by 50 "
                 "bps to 6.00 per cent. Consequently, the standing deposit facility (SDF) rate stands adjusted at 5.75 per "
                 "cent and the marginal standing facility (MSF) rate and the Bank Rate at 6.25 per cent.",
        stance="retain the stance of calibrated tightening.",
        rationale=[("Shri Ivan Sen, Prof. Jaya Ram, Dr. Kiran Bose, Shri Lata Nair and Shri Gita Mehra voted to increase "
                    "the repo rate by 50 basis points. Dr Hari Lal voted to hike the repo rate by 25 basis points."),
                   ("Dr Hari Lal, Shri Ivan Sen, Dr. Kiran Bose, Shri Lata Nair and Shri Gita Mehra preferred the stance "
                    "of calibrated tightening. Prof. Jaya Ram retained his view of maintaining a neutral stance.")]),
        day="Dec 04, 2040", title=mpc_title("December 2 to 4, 2040"))
    v = {x.name: x for x in rr.member_votes(r, 50)}
    assert v["Dr. Hari Lal"].voted_change_bps == 25 and v["Dr. Hari Lal"].stance_vote == "calibrated tightening"
    assert v["Prof. Jaya Ram"].voted_change_bps == 50 and v["Prof. Jaya Ram"].stance_vote == "neutral"
    assert v["Prof. Jaya Ram"].is_dissent and v["Shri Ivan Sen"].stance_vote == "calibrated tightening"
    assert sum(x.voted_change_bps is not None for x in v.values()) == 6


def test_a_member_who_retained_a_view_on_the_stance_after_a_unanimous_rate_vote_dissents():
    """The 6 Feb 2026 resolution's shape: everyone votes for the rate, the MPC keeps its stance, and one member
    "retained his view that the stance be changed". Invented names."""
    r = parse(mpc_new(
        no=70, days="February 4 to 6, 2040", chair="Shri Gita Mehra",
        members=["Dr. Hari Lal", "Shri Ivan Sen", "Prof. Jaya Ram", "Dr. Kiran Bose", "Shri Lata Nair"],
        decision="voted unanimously to keep the policy repo rate under the liquidity adjustment facility (LAF) unchanged "
                 "at 5.25 per cent. Consequently, the standing deposit facility (SDF) rate remains at 5.00 per cent and "
                 "the marginal standing facility (MSF) rate and the Bank Rate at 5.50 per cent.",
        stance="continue with the neutral stance.",
        rationale=[("The MPC also agreed to retain the neutral stance. However, Prof. Jaya Ram retained his view that the "
                    "stance be changed from neutral to accommodative.")]),
        day="Feb 06, 2040", title=mpc_title("February 4 to 6, 2040"))
    v = {x.name: x for x in rr.member_votes(r, 0)}
    assert {n for n, x in v.items() if x.is_dissent} == {"Prof. Jaya Ram"}
    assert v["Prof. Jaya Ram"].stance_vote == "accommodative" and v["Dr. Hari Lal"].stance_vote == "neutral"
    assert len(v) == 6 and all(x.voted_change_bps == 0 for x in v.values())


def test_a_resolution_that_names_nobody_leaves_unanimous_votes_to_the_roster():
    r = parse(mpc_old(
        decision="keep the policy repo rate under the liquidity adjustment facility (LAF) unchanged at 6.5 per cent.",
        consequently="Consequently, the reverse repo rate under the LAF remains at 6.25 per cent, and the marginal "
                     "standing facility (MSF) rate and the Bank Rate at 6.75 per cent.",
        stance="The decision of the MPC is consistent with the stance of calibrated tightening of monetary policy.",
        votes=[("Against this backdrop, the MPC decided to keep the policy repo rate on hold. While the decision on "
               "keeping the policy rate unchanged was unanimous, Dr. Ben Iyer voted to change the stance to neutral.")]),
        day="Dec 05, 2038")
    assert r.votes.members == () and r.stance.label == "calibrated tightening"
    assert votes(r, 0) == {"Dr. Ben Iyer": (0, "neutral", True)}
    # D4's roster inference (the task passes the roster's six only while it's switched on).
    with_roster = {x.name: (x.voted_change_bps, x.stance_vote, x.rate_how)
                   for x in rr.member_votes(r, 0, tuple(OLD_MEMBERS))}
    assert with_roster["Dr. Ada Rao"] == (0, None, "roster") and with_roster["Dr. Ben Iyer"][:2] == (0, "neutral")
    assert len(with_roster) == 6


@pytest.mark.parametrize("clause, label", [
    ("change the monetary policy stance from calibrated tightening to neutral", "neutral"),
    ("maintain the neutral stance of monetary policy", "neutral"),
    ("continue with the accommodative stance as long as it is necessary", "accommodative"),
    ("remain accommodative while focusing on withdrawal of accommodation to ensure",
     "accommodative, focused on withdrawal of accommodation"),
    ("remain focused on withdrawal of accommodation", "withdrawal of accommodation"),
    ("voted for a change in stance from withdrawal of accommodation to 'neutral'", "neutral"),
    ("change the stance to calibrated tightening", "calibrated tightening"),
    ("the stance be changed from neutral to accommodative", "accommodative"),
    ("the stance be retained at neutral", "neutral"),
    ("a neutral or an accommodative stance", None),
    ("continue with the existing policy rate", None),
])
def test_stance_labels(clause, label):
    assert rr.stance_label(clause) == label


def test_the_page_checks_refuse_a_wrong_corridor_floor_date_or_title():
    def failed(body: str, d: date, **kw) -> set[str]:
        return {c.name for c in rr.checks(parse(body, day=f"{d:%b %d, %Y}", **kw), d) if not c.passed}

    may19 = date(2019, 5, 4)
    assert failed(CUT, may19) == set()
    assert failed(CUT.replace("the Bank Rate to 6.5 per cent", "the Bank Rate to 6.75 per cent"), may19) == \
        {"msf_spread"}                                                 # one clause: MSF and Bank Rate both 6.75
    assert failed(CUT.replace("rate and the Bank Rate to 6.5 per cent", "rate to 6.5 per cent and the Bank Rate to "
                              "6.75 per cent"), may19) == {"bank_rate"}
    assert failed(CUT.replace("MSF) rate and the Bank Rate to 6.5", "MSF) rate to 6.5"), may19) == \
        {"instruments", "bank_rate"}
    assert rr.checks(parse(CUT, day="May 05, 2019"), may19)[2].name == "resolution_date"
    assert failed(CUT, may19, title="Statement on Developmental and Regulatory Policies") == {"resolution_title"}
    # From 8 Apr 2022 the floor is the SDF (= repo - 25 bps): a reverse repo floor fails, and so does an SDF before.
    assert failed(CUT, date(2022, 5, 4)) == {"instruments", "sdf_spread"}
    assert failed(SDF_HIKE, date(2021, 12, 7)) == {"instruments"}
    assert failed(SDF_HIKE.replace("adjusted to 6.00 per cent", "adjusted to 5.90 per cent"), date(2040, 12, 7)) == \
        {"sdf_spread"}
    # A stance outside the vocabulary warns (the stance votes and the AI output stay drafts), never blocks.
    odd = [c for c in rr.checks(parse(CUT.replace("from calibrated tightening to neutral", "to growth-supportive"),
                                      day="May 04, 2019"), may19) if not c.passed]
    assert [(c.name, c.blocking) for c in odd] == [("stance_label", False)]
    with pytest.raises(rr.ResolutionError, match="tableheader"):
        rr.parse(b"<html><body><p>Press Releases</p></body></html>", URL)


# ---- a projection that says "it" (#705: 30 Sep 2022's Q1 2023-24 GDP was dropped without a trace)
def figures(text: str) -> tuple[dict, list[str]]:
    found, unparsed = rr.read_projections(text)
    return ({(p.variable, p.target_label): str(p.value) for p in found}, [text[s:e] for s, e in unparsed])


@pytest.mark.parametrize(("what", "variable"), [("real GDP growth", "gdp"), ("CPI inflation", "cpi")])
def test_a_sentence_saying_it_takes_what_the_sentence_before_projected(what, variable):
    text = (f"Taking these factors into consideration, {what} for 2040-41 is projected at 7.0 per cent with Q2 at 6.3 "
            "per cent, and risks broadly balanced. For Q1:2041-42, it is projected at 7.2 per cent (Chart 2). "
            "For Q2:2041-42, it is projected at 7.1 per cent.")
    got, unparsed = figures(text)
    assert got == {(variable, "FY 2040-41"): "7.0", (variable, "Q2 2040-41"): "6.3",
                   (variable, "Q1 2041-42"): "7.2", (variable, "Q2 2041-42"): "7.1"}
    assert unparsed == []


@pytest.mark.parametrize("text", [
    # Nothing before it says what "it" is.
    "For Q1:2041-42, it is projected at 7.2 per cent.",
    # Another sentence came between.
    ("CPI inflation is projected at 5.0 per cent for 2040-41. Output was firm. For Q1:2041-42, it is projected at 4.8 "
     "per cent."),
    # The sentence before was about core inflation, which isn't stored: "it" must not reach past it.
    ("Real GDP growth is projected at 7.0 per cent for 2040-41. Core inflation is projected at 4.0 per cent in Q4. "
     "For Q1:2041-42, it is projected at 4.2 per cent."),
    # A quarter's projection that names nothing at all.
    "For Q3:2040-41, the figure is now placed at 6.1 per cent.",
])
def test_a_projection_that_names_nothing_is_listed_never_dropped(text):
    got, unparsed = figures(text)
    assert not [k for k in got if k[1].endswith("2041-42") or k[1] == "Q3 2040-41"]
    assert len(unparsed) == 1 and ("it is projected" in unparsed[0] or "is now placed" in unparsed[0])


# ---- the rows of #707's review (29 Dec 2026), on made-up sentences
GDP_FY = "Real GDP growth for 2041-42 is projected at 7.0 per cent."
CPI_FY = "CPI inflation for 2041-42 is projected at 4.5 per cent."


def test_an_it_sentence_that_mentions_the_other_measure_cannot_remove_a_good_figure():
    second = "For Q1:2042-43, it is projected at 7.2 per cent, as lower inflation supports incomes."
    got, unparsed = figures(f"{GDP_FY} {second}\n\n{CPI_FY} CPI inflation for Q1:2042-43 is projected at 5.0 per cent.")
    assert got[("cpi", "Q1 2042-43")] == "5.0" and ("gdp", "Q1 2042-43") not in got
    assert unparsed == [second]


@pytest.mark.parametrize(("first", "second"), [
    (GDP_FY, "For Q1:2042-43, it is projected at 7.2 per cent, as lower inflation supports incomes."),
    (CPI_FY, "For Q1:2042-43, it is projected at 4.2 per cent even as real GDP growth stays firm."),
    (GDP_FY, "Export growth has picked up and it is projected at 12.0 per cent in Q1:2042-43."),
    (CPI_FY, "The current account deficit is modest and it is expected to be 1.2 per cent in Q1:2042-43."),
    (CPI_FY, "Given the outturn in Q2:2041-42, it is projected at 5.2 per cent for the full year."),
    # The sentence before names both measures, so "it" can't be told.
    ("Given the inflation outlook, " + GDP_FY, "For Q1:2042-43, it is projected at 7.2 per cent."),
    # ... or also projects something this reader doesn't store.
    (GDP_FY[:-1] + ", with GVA growth also firm.", "For Q1:2042-43, it is projected at 7.2 per cent."),
])
def test_an_it_sentence_that_cannot_be_told_is_listed_and_stores_nothing(first, second):
    got, unparsed = figures(f"{first} {second}")
    assert [k for _, k in got] == ["FY 2041-42"]                        # the first sentence's figure, and no other
    assert unparsed == [second]


@pytest.mark.parametrize("first", [CPI_FY, GDP_FY])
@pytest.mark.parametrize("second", [
    "For Q1:2042-43, it is projected at 4.0 per cent, even as core inflation stays firm.",
    "For Q1:2042-43, it is projected at 4.0 per cent, with GVA growth also firm.",
    "For Q1:2042-43, it is projected at 4.0 per cent, as was projected earlier.",
    "For Q1:2042-43, it is also projected at 4.0 per cent.",
    "For Q1:2042-43, it is seen at 4.0 per cent.",
    "In the baseline, for Q1:2042-43, it is projected at 4.0 per cent.",
    "In the baseline, CPI inflation for Q1:2042-43 is projected at 4.0 per cent.",
    "CPI inflation for Q1:2042-43 is seen at 4.0 per cent.",
    "For Q1:2042-43, the figure is seen at 4.0 per cent, with GVA growth also firm.",
    "While core inflation is sticky, CPI inflation for Q1:2042-43 is projected at 4.0 per cent.",
])
def test_a_quarter_figure_the_reader_will_not_read_is_listed(first, second):
    got, unparsed = figures(f"{first} {second}")
    assert [k for _, k in got] == ["FY 2041-42"] and unparsed == [second]


@pytest.mark.parametrize(("first", "variable"), [(CPI_FY, "cpi"), (GDP_FY, "gdp")])
def test_every_it_sentence_with_a_quarter_figure_is_read_as_the_right_measure_or_listed(first, variable):
    """The whole kind, over every combination: never dropped, never filed under the other measure."""
    leads = ["For Q1:2042-43, it", "In the baseline, for Q1:2042-43, it", "Exports rose and in Q1:2042-43 it",
             "For Q1:2042-43, as the deficit narrows, it"]
    verbs = ["is projected at", "is now projected at", "is also projected at", "has been projected at", "is placed at",
             "is seen at", "is revised to", "is retained at", "is expected to be", "is forecast at"]
    tails = ["", " (Chart 2)", ", with GVA growth also firm", ", even as core inflation stays firm",
             ", as was projected earlier", ", as lower inflation supports incomes", " even as real GDP growth stays firm",
             ", while the deficit is 1.2 per cent of GDP"]
    read = 0
    for lead in leads:
        for verb in verbs:
            for tail in tails:
                second = f"{lead} {verb} 4.0 per cent{tail}."
                got, unparsed = figures(f"{first} {second}")
                quarter = {k: v for k, v in got.items() if k[1] != "FY 2041-42"}
                if quarter:
                    read += 1
                    assert quarter == {(variable, "Q1 2042-43"): "4.0"} and unparsed == [], second
                    assert lead == leads[0] and verb in verbs[:2] and tail in tails[:2], second
                else:
                    assert unparsed == [second], second
    assert read == 4                                       # the one shape, with and without "now" and "(Chart 2)"


@pytest.mark.parametrize("clause", ["it is expected that", "it is also expected that", "it has been expected that"])
def test_it_is_expected_that_is_not_an_it_that_stands_for_a_figure(clause):
    """The review of 98a2ad9: the pronoun rule listed the whole sentence, so its named quarters were lost."""
    said = ("CPI inflation for Q1:2042-43 is projected at 4.0 per cent and Q2 at 4.4 per cent, and "
            f"{clause} food prices will ease.")
    assert figures(said) == ({("cpi", "Q1 2042-43"): "4.0", ("cpi", "Q2 2042-43"): "4.4"}, [])
    # A quarter's figure under it, naming nothing the reader stores, is still listed, never dropped or filed.
    after = f"For Q1:2042-43, {clause} it will be 7.2 per cent."
    got, unparsed = figures(f"Real GDP growth for 2041-42 is projected at 7.0 per cent. {after}")
    assert set(got) == {("gdp", "FY 2041-42")} and unparsed == [after]
    # Another "it" claim in the same sentence still counts.
    both = f"For Q1:2042-43, {clause} exports rise, and it is projected at 7.2 per cent."
    assert figures(f"Real GDP growth for 2041-42 is projected at 7.0 per cent. {both}")[1] == [both]


def meetings(*gives: tuple[date, str]) -> dict:
    """{meeting date: {(variable, period)}} from "cpi Q1 2041-42, gdp FY 2041-42"."""
    return {d: {tuple(x.split(" ", 1)) for x in what.split(", ")} for d, what in gives}


@pytest.mark.parametrize(("before", "day", "now", "dropped"), [
    # a period still running that isn't given again; one that has ended
    ("cpi Q2 2041-42, cpi Q3 2041-42", date(2041, 8, 6), "cpi Q2 2041-42", ["cpi Q3 2041-42"]),
    ("cpi Q1 2041-42, cpi Q2 2041-42", date(2041, 8, 6), "cpi Q2 2041-42", []),
    ("gdp Q1 2041-42", date(2041, 6, 30), "cpi Q1 2041-42", ["gdp Q1 2041-42"]),      # it ends that day
    # the other measure's figure for the same period doesn't stand in
    ("gdp Q3 2041-42", date(2041, 8, 6), "cpi Q3 2041-42", ["gdp Q3 2041-42"]),
    # a half given as its quarters: all those still running
    ("cpi H2 2041-42", date(2041, 8, 6), "cpi Q3 2041-42, cpi Q4 2041-42", []),
    ("cpi H2 2041-42", date(2041, 8, 6), "cpi Q3 2041-42", ["cpi H2 2041-42"]),
    ("cpi H1 2041-42", date(2041, 8, 6), "cpi Q2 2041-42", []),                       # Q1 has ended
    # a quarter given only inside its half; not once the half's other quarter is given without it
    ("cpi Q3 2041-42", date(2041, 8, 6), "cpi H2 2041-42", []),
    ("cpi Q3 2041-42", date(2041, 8, 6), "cpi H2 2041-42, cpi Q4 2041-42", ["cpi Q3 2041-42"]),
    ("cpi Q3 2041-42", date(2041, 8, 6), "cpi H1 2041-42", ["cpi Q3 2041-42"]),
    # GDP for the year the meeting is in, January to March only; never CPI, never next year
    ("gdp FY 2041-42, gdp Q4 2041-42, gdp H2 2041-42", date(2042, 2, 8), "gdp Q1 2042-43", []),
    ("cpi Q4 2041-42", date(2042, 2, 8), "cpi Q1 2042-43", ["cpi Q4 2041-42"]),
    ("gdp Q1 2042-43", date(2042, 2, 8), "gdp Q2 2042-43", ["gdp Q1 2042-43"]),
    ("gdp Q4 2041-42", date(2041, 12, 8), "gdp Q1 2042-43", ["gdp Q4 2041-42"]),
])
def test_a_period_the_meeting_before_gave_is_dropped_unless_it_ended_or_changed_form(before, day, now, dropped):
    got = rr.dropped_periods(meetings((date(2041, 4, 6), before), (day, now)))
    assert got == ({day: [tuple(x.split(" ", 1)) for x in dropped]} if dropped else {})


def test_a_period_is_compared_only_with_the_meeting_just_before():
    gives = meetings((date(2041, 4, 6), "cpi Q3 2041-42, cpi Q4 2041-42"), (date(2041, 6, 6), "cpi Q4 2041-42"),
                     (date(2041, 8, 6), "cpi Q4 2041-42"))
    assert rr.dropped_periods(gives) == {date(2041, 6, 6): [("cpi", "Q3 2041-42")]}


def test_two_figures_for_one_quarter_are_held_back_and_a_check_says_so():
    body = CUT.replace("In the April policy, CPI inflation was projected",
                       "CPI inflation for Q1:2041-42 is projected at 5.0 per cent. CPI inflation for Q1:2041-42 is "
                       "projected at 5.4 per cent. In the April policy, CPI inflation was projected")
    r = parse(body, day="May 04, 2019")
    assert ("cpi", "Q1 2041-42") not in projections(r)
    failed = [c for c in rr.checks(r, date(2019, 5, 4)) if not c.passed]
    assert [(c.name, c.blocking) for c in failed] == [("projection_stated_twice", False)]
    assert "cpi Q1 2041-42 stated twice: 5.0 and 5.4" in failed[0].detail


def test_every_warning_the_page_checks_give_reaches_the_runs_report():
    warnings = [c.name for c in rr.checks(parse(CUT, day="May 04, 2019"), date(2019, 5, 4)) if not c.blocking]
    assert {"stance_label", "projection_stated_twice"} <= set(warnings) <= set(WARN_CHECKS)


def test_the_rss_feed_and_links():
    feed = ("﻿<?xml version=\"1.0\" encoding=\"utf-8\"?><rss version=\"2.0\"><channel><title>PRESS RELEASES FROM RBI"
            "</title><item><title><![CDATA[Monetary Policy Statement, 2040-41 Resolution of the Monetary Policy Committee"
            " (MPC) October 5 to 7, 2040]]></title><link>https://www.rbi.org.in/scripts/BS_PressReleaseDisplay.aspx?"
            "prid=99001</link><pubDate>Sun, 07 Oct 2040 10:00:00</pubDate></item><item><title><![CDATA[Auction of State "
            "Government Securities]]></title><link>https://www.rbi.org.in/scripts/BS_PressReleaseDisplay.aspx?prid=99002"
            "</link><pubDate>Sun, 07 Oct 2040 09:40:00</pubDate></item></channel></rss>").encode()
    items = rr.parse_rss(feed)
    assert [i.is_resolution for i in items] == [True, False]
    assert items[0].published == datetime(2040, 10, 7, 4, 30, tzinfo=UTC)
    assert rr.page_url(items[0].link) == "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=99001"
    with pytest.raises(rr.ResolutionError):
        rr.parse_rss(b"<html></html>")
    with pytest.raises(rr.ResolutionError):
        rr.page_url("https://www.rbi.org.in/Scripts/BS_SpeechesView.aspx?Id=1583")


# ---------------------------------------------------------------------------------------------- the saved resolutions
RBI = FIXTURES / "rbi"


def saved() -> list[tuple[date, rr.Resolution]]:
    rows = [r for r in csv.DictReader((RBI / "INDEX.tsv").open(encoding="utf-8"), delimiter="\t")
            if r["kind"] == "resolution"]
    return [(date.fromisoformat(r["posted_on"]), rr.parse((RBI / r["file"]).read_bytes(), r["url"])) for r in rows]


@pytest.mark.skipif(not (RBI / "INDEX.tsv").exists(), reason="the saved pages aren't checked out (data/fixtures)")
def test_every_saved_resolution_passes_and_the_spot_checks_hold():
    res = saved()
    assert len(res) == 49 and res[0][0] == date(2018, 12, 5) and res[-1][0] == date(2026, 10, 7)
    by = {}
    prev = None
    for d, r in res:
        failed = [f"{c.name}: {c.detail}" for c in rr.checks(r, d) if not c.passed]
        assert not failed, (d, failed)
        assert r.problems == () and r.unparsed == (), d
        change = 0 if prev is None else int((r.repo.value - prev) * 100)
        prev = r.repo.value
        by[d] = (r, change, {v.name.split()[-1]: v for v in rr.member_votes(r, change)})
    # Prompt 01 B6, done when: the spot checks.
    assert [by[d][1] for d in (date(2019, 8, 7), date(2020, 3, 27), date(2020, 5, 22), date(2022, 5, 4))] == \
        [-35, -75, -40, 40]
    apr22 = by[date(2022, 4, 8)][0]
    assert apr22.rates["sdf"].value == Decimal("3.75") and "reverse_repo" not in apr22.rates
    oct26 = by[date(2026, 10, 7)]
    assert (oct26[0].repo.value, oct26[1]) == (Decimal("5.50"), 25)
    # Votes: every 2019→ meeting gives six rate votes and six stance votes; Aug 2024 "Rate 4–2" with Goyal and Varma
    # at −25 bps; Oct 2026's stance dissenters counted, each member once.
    for d, (r, change, v) in by.items():
        if d.year >= 2019:
            assert sum(x.rate_stated for x in v.values()) == 6 and sum(x.stance_vote is not None for x in v.values()) \
                == 6, d
    # Feb 2026: the rate was unanimous and Prof. Ram Singh "retained his view" on another stance (missed until 26 Dec 2026).
    feb26 = by[date(2026, 2, 6)][2]
    assert {n: x.stance_vote for n, x in feb26.items() if x.is_dissent} == {"Singh": "accommodative"}
    assert sum(x.voted_change_bps == 0 for x in feb26.values()) == 6
    aug24 = by[date(2024, 8, 8)][2]
    assert sorted((n, x.voted_change_bps) for n, x in aug24.items() if x.voted_change_bps != 0) == \
        [("Goyal", -25), ("Varma", -25)]
    assert sum(x.voted_change_bps == 0 for x in aug24.values()) == 4
    oct26v = oct26[2]
    assert {n for n, x in oct26v.items() if x.is_dissent} == {"Kumar", "Singh"}
    assert sum(x.stance_vote == "calibrated tightening" for x in oct26v.values()) == 4
    # Projections: every resolution that publishes them has CPI and GDP rows (none at 2020's COVID meetings or the
    # May 2022 off-cycle meeting).
    none = {d for d, (r, _, _) in by.items() if not r.projections}
    assert none == {date(2020, 3, 27), date(2020, 5, 22), date(2020, 8, 6), date(2022, 5, 4)}
    assert all({p.variable for p in r.projections} == {"cpi", "gdp"} for r, _, _ in by.values() if r.projections)
    assert sum(len(r.projections) for r, _, _ in by.values()) == 420       # 419 until #705's missed sentence
    sep22 = {(p.variable, p.target_label): p.value for p in by[date(2022, 9, 30)][0].projections}
    assert sep22[("gdp", "Q1 2023-24")] == Decimal("7.2")


@pytest.mark.skipif(not (RBI / "INDEX.tsv").exists(), reason="the saved pages aren't checked out (data/fixtures)")
def test_no_saved_projection_for_a_quarter_is_dropped_in_silence():
    """Every sentence giving a current figure for a quarter or half ends up read or listed as unparsed (#705: "For
    Q1:2023-24, it is projected at 7.2 per cent" was neither, so nothing flagged it). Its own pattern, deliberately
    wider than the reader's: a verb the reader doesn't know must fail here."""
    says = re.compile(r"\b(?:is|are|has\s+been|have\s+been|remains?|stands?|will\s+be)\s+(?:\w+\s+){0,3}?"
                      r"(?:projected|placed|retained|revised|expected|seen|forecast|pegged|at)\b")
    not_stored = re.compile(r"\bcore\b|\bexcluding\b|\bGVA\b|than\s+expected")
    looked = 0
    for d, r in saved():
        text = r.text.text
        for s, e in sentence_spans(text):
            sent = text[s:e]
            if not (says.search(sent) and re.search(r"per\s*cent", sent) and re.search(r"\b(?:Q[1-4]|H[12])\b", sent)):
                continue
            if not_stored.search(sent):
                continue
            looked += 1
            assert any(s <= p.span[0] < e for p in r.projections) or (s, e) in r.unparsed, (d, sent)
    assert looked > 80


def test_no_saved_meeting_drops_a_period_and_the_sep_2022_gap_would_be_seen():
    """#705: the reader skipped 30 Sep 2022's Q1 2023-24 GDP and listed nothing. Only its absence showed it."""
    gives = {d: {(p.variable, p.target_label) for p in r.projections} for d, r in saved() if r.projections}
    assert len(gives) == 45 and rr.dropped_periods(gives) == {}
    sep22, lost = date(2022, 9, 30), ("gdp", "Q1 2023-24")
    assert lost in gives[sep22]
    assert rr.dropped_periods({**gives, sep22: gives[sep22] - {lost}}) == {sep22: [lost]}
