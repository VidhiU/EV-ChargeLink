from typing import Literal

from pydantic import BaseModel

from app.database import Connection, Row


# Conservative review bands for the local passenger-EV catalog. Values outside these
# bands require human review; they are never grounds for automatic rejection.
TECHNICAL_POLICY = {
    "version": "listing-rules-v1",
    "connector_modes": {"CCS2": ["DC"], "Type 2": ["AC"], "CHAdeMO": ["DC"],
                        "GB/T": ["AC", "DC"], "NACS": ["AC", "DC"]},
    "power_kw": {"AC": [1, 43], "DC": [5, 500]},
    "price_paise": [1000, 1_000_000],
    "duplicate_location_metres": 25,
}


class TechnicalCheck(BaseModel):
    check_type: Literal["connector_mode", "power_range", "hourly_rate", "duplicate_location", "duplicate_gallery"]
    outcome: Literal["pass", "manual", "not_available"]
    risk: Literal["low", "medium", "high"]
    explanation: str


def charger_checks(db: Connection, item: Row, policy: dict) -> list[TechnicalCheck]:
    charger = db.execute("""
        SELECT charger_type, connector_type, power_kw, price_per_hour_paise
        FROM charger_revisions WHERE id = %s
    """, (item["revision_id"],)).fetchone()
    mode, connector = charger["charger_type"], charger["connector_type"]
    compatible = mode in policy["connector_modes"].get(connector, [])
    minimum_kw, maximum_kw = policy["power_kw"][mode]
    power_ok = minimum_kw <= charger["power_kw"] <= maximum_kw
    minimum_price, maximum_price = policy["price_paise"]
    price_ok = minimum_price <= charger["price_per_hour_paise"] <= maximum_price
    return [
        TechnicalCheck(check_type="connector_mode", outcome="pass" if compatible else "manual", risk="low" if compatible else "high",
                       explanation=f"{connector} with {mode} charging is within the catalog review policy." if compatible else
                       f"Review the unusual {connector} and {mode} charger combination against its datasheet."),
        TechnicalCheck(check_type="power_range", outcome="pass" if power_ok else "manual", risk="low" if power_ok else "medium",
                       explanation=f"{charger['power_kw']} kW is within the {mode} review band ({minimum_kw}–{maximum_kw} kW)." if power_ok else
                       f"The declared {charger['power_kw']} kW is outside the {mode} review band ({minimum_kw}–{maximum_kw} kW)."),
        TechnicalCheck(check_type="hourly_rate", outcome="pass" if price_ok else "manual", risk="low" if price_ok else "medium",
                       explanation="The hourly rate is within the configured demo review band." if price_ok else
                       f"The hourly rate is outside the ₹{minimum_price / 100:,.0f}–₹{maximum_price / 100:,.0f} demo review band."),
    ]


def station_checks(db: Connection, item: Row, policy: dict) -> list[TechnicalCheck]:
    coordinate = db.execute("SELECT latitude, longitude FROM station_revisions WHERE id = %s", (item["revision_id"],)).fetchone()
    threshold = policy["duplicate_location_metres"]
    nearby_duplicate = db.execute("""
        SELECT EXISTS (
            SELECT 1 FROM station_revisions r JOIN stations s ON s.id = r.station_id
            WHERE s.operator_id <> %(operator)s AND s.archived_at IS NULL AND s.availability_status <> 'closed'
              AND (r.is_published OR r.approval_status IN ('submitted', 'resubmitted', 'under_review'))
              AND 6371000.0 * 2 * asin(sqrt(least(1.0,
                  power(sin(radians(r.latitude::double precision - %(latitude)s::double precision) / 2), 2)
                  + cos(radians(%(latitude)s::double precision)) * cos(radians(r.latitude::double precision))
                  * power(sin(radians(r.longitude::double precision - %(longitude)s::double precision) / 2), 2)
              ))) <= %(threshold)s
        ) AS suspect
    """, {**coordinate, "operator": item["operator_id"], "threshold": threshold}).fetchone()["suspect"]
    gallery = db.execute("""
        WITH submitted AS (
            SELECT sha256(content) AS fingerprint FROM station_gallery_photos WHERE station_revision_id = %s
        )
        SELECT EXISTS (SELECT 1 FROM submitted) AS has_photos,
               EXISTS (
                   SELECT 1 FROM station_gallery_photos p JOIN station_revisions r ON r.id = p.station_revision_id
                   JOIN stations s ON s.id = r.station_id JOIN submitted m ON m.fingerprint = sha256(p.content)
                   WHERE s.operator_id <> %s OR (%s AND s.id <> %s)
               ) AS duplicate
    """, (item["revision_id"], item["operator_id"], policy.get("duplicate_gallery_across_stations", False), item["station_id"])).fetchone()
    checks = [TechnicalCheck(check_type="duplicate_location", outcome="manual" if nearby_duplicate else "pass",
                             risk="high" if nearby_duplicate else "low",
                             explanation=f"Another operator has a submitted or published station within {threshold} metres. Check the pinned location." if nearby_duplicate else
                             f"No matching active or submitted location from another operator within {threshold} metres.")]
    checks.append(TechnicalCheck(check_type="duplicate_gallery", outcome="manual" if gallery["duplicate"] else "pass" if gallery["has_photos"] else "not_available",
                                 risk="high" if gallery["duplicate"] else "low",
                                 explanation="A matching normalized gallery image was previously uploaded for another listing." if gallery["duplicate"] else
                                 "Gallery images have no exact duplicate match." if gallery["has_photos"] else "No gallery photos were submitted."))
    return checks


def evaluate_technical_checks(db: Connection, item: Row, policy: dict | None) -> list[TechnicalCheck]:
    if not policy:
        return []
    return station_checks(db, item, policy) if item["station_revision_id"] else charger_checks(db, item, policy)
