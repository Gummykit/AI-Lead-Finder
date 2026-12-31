from app.llm.client import LLMRateLimited
from app.outreach.pipeline import (
    CheckOut,
    CheckProblem,
    DraftMessage,
    DraftOut,
    Evidence,
    LeadFacts,
    ResearchOut,
    SenderFacts,
    code_checks,
    prepare,
    render_footer,
    verify_evidence,
)
from app.outreach.web import FoundEmail, Page, SiteReadResult

PAGES = [
    Page("https://bakery.com/", "Corner Bakery has baked sourdough in Charlotte since 1998. We supply cafés across the city."),
    Page("https://bakery.com/wholesale", "Wholesale orders are delivered six days a week – call us to set up an account."),
]
CONTACT = FoundEmail("wholesale@bakery.com", "https://bakery.com/wholesale", "shared", True)
LEAD = LeadFacts("Corner Bakery", "vendor", "Bakery", "1 Main St, Charlotte", "bakery.com", "Find local food vendors")
SENDER = SenderFacts("Sam Lee", "Ssaye", "A marketplace for local vendors", "a 15-minute call", "PO Box 1, Charlotte NC 28202")

GOOD_RESEARCH = ResearchOut(
    enough_information=True,
    overview="Corner Bakery bakes sourdough in Charlotte.",
    business_model="Retail and wholesale bakery.",
    geographic_coverage="Charlotte.",
    fit_reason="A local food vendor that already sells wholesale.",
    pitch_angle="They deliver wholesale six days a week.",
    evidence=[
        Evidence(claim="Bakes sourdough since 1998", quote="baked sourdough in Charlotte since 1998", source_url="https://bakery.com/"),
        Evidence(claim="Delivers wholesale six days a week", quote="Wholesale orders are delivered six days a week", source_url="https://bakery.com/"),
        Evidence(claim="Won a national award", quote="voted best bakery in America", source_url="https://bakery.com/"),
    ],
)
BODY = "Hi Corner Bakery team, " + "I saw that you deliver wholesale six days a week and wanted to introduce our marketplace. " * 2
GOOD_DRAFT = DraftOut(subject="Wholesale and Ssaye", first_email=BODY, follow_up_1=BODY, follow_up_2=BODY)


class FakeReader:
    def __init__(self, result):
        self.result = result

    def read(self, website):
        return self.result


class FakeLLM:
    """Answers each schema from a queue, recording what it was asked."""

    def __init__(self, **answers):
        self.answers = {name: list(items) for name, items in answers.items()}
        self.asked: list[tuple[str, str]] = []

    def complete_json(self, *, system, user, schema):
        self.asked.append((schema.__name__, user))
        answer = self.answers[schema.__name__].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def site(emails=(CONTACT,), pages=PAGES, problem=None):
    return FakeReader(SiteReadResult(list(pages), list(emails), problem))


def test_verify_evidence_keeps_only_quotes_found_on_a_page():
    verified = verify_evidence(GOOD_RESEARCH.evidence, PAGES)
    assert [e.claim for e in verified] == ["Bakes sourdough since 1998", "Delivers wholesale six days a week"]
    # cited the wrong page; corrected to where the words really are
    assert verified[1].source_url == "https://bakery.com/wholesale"


def test_verify_evidence_tolerates_quote_marks_case_and_spacing():
    pages = [Page("https://x.com/", "We’re “family owned”   and proud – since 1990.")]
    evidence = [Evidence(claim="Family owned", quote="we're \"family owned\" and proud - since 1990", source_url="https://x.com/")]
    assert len(verify_evidence(evidence, pages)) == 1


def test_verify_evidence_rejects_trivial_quotes():
    assert verify_evidence([Evidence(claim="c", quote="Bakery", source_url="https://bakery.com/")], PAGES) == []


def test_no_website_or_no_email_never_reaches_the_model():
    llm = FakeLLM()
    result = prepare(LEAD, SENDER, site(problem="The website could not be opened.", emails=(), pages=()), llm)
    assert (result.status, result.contact, llm.asked) == ("no_contact", None, [])

    result = prepare(LEAD, SENDER, site(emails=()), llm)
    assert result.status == "no_contact" and "No email address could be found" in result.reason
    assert llm.asked == []


def test_ready_path_uses_only_verified_facts():
    llm = FakeLLM(ResearchOut=[GOOD_RESEARCH], DraftOut=[GOOD_DRAFT], CheckOut=[CheckOut(problems=[])])
    result = prepare(LEAD, SENDER, site(), llm)

    assert result.status == "ready" and result.problems == []
    assert result.contact.email == "wholesale@bakery.com"
    assert [m.step for m in result.messages] == [1, 2, 3]
    assert result.messages[0].subject == "Wholesale and Ssaye"
    assert result.messages[1].subject == "Re: Wholesale and Ssaye"
    assert len(result.research.evidence) == 2

    write_prompt = next(user for name, user in llm.asked if name == "DraftOut")
    assert "national award" not in write_prompt and "best bakery in America" not in write_prompt
    assert "shared inbox" in write_prompt
    assert [name for name, _ in llm.asked] == ["ResearchOut", "DraftOut", "CheckOut"]


def test_unverifiable_research_stops_before_writing():
    made_up = GOOD_RESEARCH.model_copy(update={"evidence": GOOD_RESEARCH.evidence[2:]})
    llm = FakeLLM(ResearchOut=[made_up])
    result = prepare(LEAD, SENDER, site(), llm)
    assert result.status == "needs_info" and result.messages == []
    assert [name for name, _ in llm.asked] == ["ResearchOut"]


def test_model_saying_not_enough_information_stops_before_writing():
    llm = FakeLLM(ResearchOut=[GOOD_RESEARCH.model_copy(update={"enough_information": False})])
    assert prepare(LEAD, SENDER, site(), llm).status == "needs_info"


def test_problems_trigger_exactly_one_rewrite_and_leftovers_are_reported():
    bad = GOOD_DRAFT.model_copy(update={"first_email": BODY + " Best, [Your name]"})
    still_wrong = CheckOut(problems=[CheckProblem(email="follow_up_1", problem='"award-winning" is not supported.')])
    llm = FakeLLM(ResearchOut=[GOOD_RESEARCH], DraftOut=[bad, GOOD_DRAFT], CheckOut=[CheckOut(problems=[]), still_wrong])
    result = prepare(LEAD, SENDER, site(), llm)

    assert result.status == "ready"
    assert [(p.step, p.problem) for p in result.problems] == [(2, '"award-winning" is not supported.')]
    assert "[Your name]" not in result.messages[0].body
    assert [name for name, _ in llm.asked] == ["ResearchOut", "DraftOut", "CheckOut", "DraftOut", "CheckOut"]
    assert "[Your name]" in llm.asked[3][1]  # the rewrite was told what was wrong


def test_model_failure_is_reported_and_keeps_the_contact():
    llm = FakeLLM(ResearchOut=[LLMRateLimited("The model's free usage limit was reached. Try again later.")])
    result = prepare(LEAD, SENDER, site(), llm)
    assert result.status == "failed" and "usage limit" in result.reason
    assert result.contact.email == "wholesale@bakery.com" and result.messages == []


def _messages(first=BODY, subject="Hello from Ssaye"):
    return [DraftMessage(1, subject, first), DraftMessage(2, f"Re: {subject}", BODY), DraftMessage(3, f"Re: {subject}", BODY)]


def test_code_checks_pass_a_clean_sequence():
    assert code_checks(_messages()) == []


def test_code_checks_catch_placeholders_links_length_and_subjects():
    def problems(**kwargs):
        return " | ".join(p.problem for p in code_checks(_messages(**kwargs)))

    assert "placeholder" in problems(first=BODY + " Best, [Your name]")
    assert "placeholder" in problems(first=BODY + " {{first_name}}")
    assert "placeholder" in problems(first=BODY + " <company>")
    assert "link" in problems(first=BODY + " See https://ssaye.club/vendors")
    assert "words; the limit is 150" in problems(first="word " * 151)
    assert "too short" in problems(first="Hi there.")
    assert "misleading" in problems(subject="RE: our chat")
    assert "all capitals" in problems(subject="BIG OPPORTUNITY")
    assert "empty" in problems(subject="")


def test_footer_carries_identity_address_and_opt_out():
    footer = render_footer(SENDER)
    assert "Sam Lee" in footer and "Ssaye, PO Box 1, Charlotte NC 28202" in footer and "no thanks" in footer
    assert render_footer(SenderFacts("Sam", "Ssaye", "o", "c", "addr", signature="Cheers,\nSam")).startswith("Cheers,\nSam")


def test_an_address_found_earlier_is_used_when_the_site_lists_none():
    known = FoundEmail("orders@bakery.com", "https://directory.example/corner-bakery", "shared", True)
    llm = FakeLLM(ResearchOut=[GOOD_RESEARCH], DraftOut=[GOOD_DRAFT], CheckOut=[CheckOut(problems=[])])
    result = prepare(LEAD, SENDER, FakeReader(SiteReadResult(PAGES, [])), llm, known_contacts=[known])
    assert result.status == "ready" and result.contact == known


def test_an_address_on_the_site_wins_over_one_found_earlier():
    known = FoundEmail("orders@bakery.com", "https://directory.example/corner-bakery", "shared", True)
    llm = FakeLLM(ResearchOut=[GOOD_RESEARCH], DraftOut=[GOOD_DRAFT], CheckOut=[CheckOut(problems=[])])
    result = prepare(LEAD, SENDER, FakeReader(SiteReadResult(PAGES, [CONTACT])), llm, known_contacts=[known])
    assert result.contact == CONTACT and result.other_contacts == []
