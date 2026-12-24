from app.models.lead import Lead, LeadScore
from app.models.research import ResearchNote


def _as_url(website: str | None) -> str | None:
    if not website:
        return None
    return website if website.startswith(("http://", "https://")) else f"https://{website}"


def build_research_note(lead: Lead, score: LeadScore | None) -> ResearchNote:
    products = ", ".join(lead.products_services) if lead.products_services else lead.industry_category or "products"

    overview = (
        f"{lead.org_name} is a {lead.org_type or 'business'} operating near {lead.address or 'the target area'}. "
        f"{lead.description or ''}"
    ).strip()

    evidence = [
        {
            "claim": lead.description or f"{lead.org_name} matches the mission's target category.",
            "source_url": _as_url(lead.website),
            "confidence": "medium",
        },
        {
            "claim": f"Located approximately {lead.distance_miles} miles from the mission's target location.",
            "source_url": None,
            "confidence": "high",
        },
    ]

    pitch = (
        f"Lead with how partnering with your marketplace extends {lead.org_name}'s existing reach "
        f"without adding operational overhead on their end."
    )

    return ResearchNote(
        lead_id=lead.id,
        overview=overview,
        business_model="B2B wholesale" if lead.org_type == "vendor" else "Organization / community partner",
        geographic_coverage=f"Serves an area within approximately {lead.distance_miles} miles.",
        potential_relationship=lead.relationship_type or lead.org_type,
        evidence=evidence,
        suggested_pitch=pitch,
    )
