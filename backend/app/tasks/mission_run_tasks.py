import random
import time
import uuid

from sqlalchemy import select

from app.config import settings
from app.db import get_sync_db
from app.discovery.geocode_live import geocode_live
from app.discovery.google_places_source import GooglePlacesDiscoverySource
from app.discovery.mock_sources import build_source
from app.discovery.tavily_source import TavilyDiscoverySource
from app.mock_data.generators import (
    deduplicate,
    extract_lead,
    extract_lead_from_google_places,
    extract_lead_from_tavily,
    generate_search_strategies,
    qualify,
    recommended_action_for,
    score_lead,
)
from app.mock_data.geocode import geocode
from app.models.lead import Lead, LeadScore, LeadSource
from app.models.mission import Mission, MissionRun


# Small seeded delay between stages so the frontend's polling UI is
# genuinely exercised, rather than the task completing instantly.
STAGE_DELAY_RANGE = (0.3, 0.8)


def _seed_for(mission: Mission) -> int:
    key = f"{mission.location_text}|{mission.lead_type}|{mission.objective_text}|{mission.id}"
    return abs(hash(key)) % (2**31)


def _real_source_for(mission: Mission, center: tuple[float, float]):
    """Returns a (DiscoverySource, extractor_fn) pair for real, live data
    when the relevant API key is configured -- otherwise None, meaning the
    mock pipeline is used. Vendors/organizations use Google Places
    (structured business data with real coordinates); events use Tavily
    web search (events aren't well-represented as "places")."""
    if mission.lead_type in ("vendor", "organization") and settings.google_places_api_key:
        source = GooglePlacesDiscoverySource(settings.google_places_api_key, center, float(mission.radius_miles))
        return source, lambda hit: extract_lead_from_google_places(hit, mission.lead_type, center)
    if mission.lead_type == "event" and settings.tavily_api_key:
        source = TavilyDiscoverySource(settings.tavily_api_key, mission.location_text, float(mission.radius_miles))
        return source, lambda hit: extract_lead_from_tavily(hit, mission.lead_type)
    return None


def run_mission(mission_run_id: str) -> None:
    db = get_sync_db()
    try:
        run = db.get(MissionRun, uuid.UUID(mission_run_id))
        if run is None:
            return
        mission = db.get(Mission, run.mission_id)
        if mission is None:
            run.status = "failed"
            run.error_message = "Mission not found"
            db.commit()
            return

        rng = random.Random(_seed_for(mission))

        def advance(status: str, sleep: bool = True):
            run.status = status
            db.commit()
            if sleep:
                time.sleep(rng.uniform(*STAGE_DELAY_RANGE))

        advance("planning")
        strategies = generate_search_strategies(mission.lead_type, mission.objective_text, rng)
        run.search_strategies = [
            {"source": s.source, "query": s.query, "category": s.category} for s in strategies
        ]
        db.commit()

        center = None
        if settings.google_places_api_key:
            center = geocode_live(mission.location_text, settings.google_places_api_key)
        if center is None:
            center = geocode(mission.location_text, rng)
        mission.location_lat, mission.location_lng = center
        db.commit()

        real_source = _real_source_for(mission, center)

        advance("discovering")
        raw_hits_by_strategy = []
        failed_searches = 0
        for strategy in strategies:
            if real_source is not None:
                source, extractor = real_source
                try:
                    hits = source.search(strategy, rng=rng)
                except Exception:  # noqa: BLE001
                    # A live API hiccup shouldn't sink the whole mission run,
                    # but it must not be papered over with mock results
                    # either: made-up organizations would sit next to real
                    # ones. Skip this search and report it.
                    failed_searches += 1
                    continue
            else:
                fallback = build_source(strategy.source, mission.lead_type, center, float(mission.radius_miles))
                hits = fallback.search(strategy, rng=rng)
                extractor = None
            raw_hits_by_strategy.append((strategy, hits, extractor))

        if real_source is not None and failed_searches == len(strategies):
            raise RuntimeError("the live search service could not be reached")

        advance("extracting")
        created_leads: list[Lead] = []
        extracted_by_lead_id = {}
        real_lead_ids: set = set()
        for strategy, hits, extractor in raw_hits_by_strategy:
            for hit in hits:
                if extractor is not None:
                    extracted = extractor(hit)
                else:
                    extracted = extract_lead(hit, mission.lead_type, mission.location_text, center, rng)
                lead = Lead(
                    mission_run_id=run.id,
                    org_name=extracted.org_name,
                    org_type=extracted.org_type,
                    description=extracted.description,
                    industry_category=extracted.industry_category,
                    address=extracted.address,
                    lat=extracted.lat,
                    lng=extracted.lng,
                    distance_miles=extracted.distance_miles,
                    website=extracted.website,
                    business_email=extracted.business_email,
                    business_phone=extracted.business_phone,
                    rating=extracted.rating,
                    rating_count=extracted.rating_count,
                    is_mock=extractor is None,
                )
                db.add(lead)
                db.flush()  # assign lead.id
                db.add(
                    LeadSource(
                        lead_id=lead.id,
                        source_name=hit.source_name,
                        source_url=hit.source_url,
                        external_id=hit.external_id,
                        raw_payload=hit.raw_payload,
                    )
                )
                created_leads.append(lead)
                extracted_by_lead_id[lead.id] = extracted
                if extractor is not None:
                    real_lead_ids.add(lead.id)
        db.commit()
        advance("deduplicating")
        names = [lead.org_name for lead in created_leads]
        merges = deduplicate(names)
        for dup_idx, canon_idx in merges.items():
            created_leads[dup_idx].is_duplicate = True
            created_leads[dup_idx].canonical_lead_id = created_leads[canon_idx].id
        db.commit()

        advance("qualifying")
        active_leads = [lead for lead in created_leads if not lead.is_duplicate]
        for lead in active_leads:
            distance = float(lead.distance_miles) if lead.distance_miles is not None else None
            status, reason = qualify(distance, float(mission.radius_miles), rng)
            lead.qualification_status = status
            lead.disqualify_reason = reason
        db.commit()

        advance("scoring")
        qualified_leads = [lead for lead in active_leads if lead.qualification_status == "qualified"]
        for lead in qualified_leads:
            extracted = extracted_by_lead_id[lead.id]
            result = score_lead(extracted, float(mission.radius_miles), rng, is_real=lead.id in real_lead_ids)
            db.add(
                LeadScore(
                    lead_id=lead.id,
                    total_score=result["total_score"],
                    factor_breakdown=result["factor_breakdown"],
                    ai_reasoning=result["ai_reasoning"],
                    scoring_model=result["scoring_model"],
                )
            )
            lead.recommended_action = recommended_action_for(result["total_score"])
            lead.relationship_type = "vendor" if mission.lead_type == "vendor" else mission.lead_type
        db.commit()

        actual_sources = {hit.source_name for _, hits, _ in raw_hits_by_strategy for hit in hits}
        run.stats = {
            "raw_results": len(created_leads),
            "after_dedup": len(active_leads),
            "qualified": len(qualified_leads),
            "sources_used": sorted(actual_sources),
            "failed_searches": failed_searches,
        }
        from datetime import datetime, timezone

        if any(lead.id in real_lead_ids for lead in qualified_leads):
            # The contact lookup starts right after this job. Announced here
            # so the results page keeps watching from the moment it opens.
            run.stats["contact_search"] = {
                "state": "running",
                "started_at": datetime.now(timezone.utc).isoformat(),
                "total": 0,
                "found": 0,
            }
        run.status = "completed"
        run.completed_at = datetime.now(timezone.utc)
        db.commit()

    except Exception as exc:  # noqa: BLE001
        db.rollback()
        run = db.get(MissionRun, uuid.UUID(mission_run_id))
        if run is not None:
            run.status = "failed"
            run.error_message = str(exc)
            db.commit()
        raise
    finally:
        db.close()
