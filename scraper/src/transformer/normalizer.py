"""Transforms raw commodity records into canonical pipeline records."""

from datetime import datetime
from typing import Iterable, List

from models.commodity import CommodityRecord, RawCommodity
from transformer.cleaner import parse_date, parse_int_price, title_name


CANONICAL_DISTRICT_MAP = {
    # Salem District
    "ATTUR": "Salem", "THALAIVASAL": "Salem", "JALAKANDAPURAM": "Salem",
    "METTUR": "Salem", "SALEM": "Salem", "SALEM CITY": "Salem", "SALEM MARKET": "Salem",
    
    # Erode District
    "GOBI": "Erode", "GOBICHETTIPALAYAM": "Erode", "BHAVANI": "Erode",
    "ANTHIYUR": "Erode", "KODUMUDI": "Erode", "KAVUNTHAPAADI": "Erode",
    "BOOTHAPADI": "Erode", "ERODE": "Erode", "ERODE CITY": "Erode",
    
    # Namakkal District
    "THIRUCHENKODU": "Namakkal", "TIRUCHENGODE": "Namakkal",
    "RASIPURAM": "Namakkal", "PARAMATHI VELUR": "Namakkal", "NAMAKKAL": "Namakkal",
    
    # Tiruppur District
    "KANGEYAM": "Tiruppur", "KANGAYAM": "Tiruppur", "MULANUR": "Tiruppur",
    "UDUMALAIPETAI": "Tiruppur", "DHARAPURAM": "Tiruppur", "TIRUPPUR": "Tiruppur",
    
    # Coimbatore District
    "POLLACHI": "Coimbatore", "METTUPALAYAM": "Coimbatore",
    "KINATHUKADAVU": "Coimbatore", "COIMBATORE": "Coimbatore",
    
    # Dindigul District
    "PALANI": "Dindigul", "ODDANCHATRAM": "Dindigul", "NILAKKOTTAI": "Dindigul", "DINDIGUL": "Dindigul",
    
    # Tenkasi District
    "ALANGULAM": "Tenkasi", "PAVOORCHATRAM": "Tenkasi", "SIVAGIRI": "Tenkasi", "TENKASI": "Tenkasi",
    
    # Thanjavur District
    "THANJAVUR": "Thanjavur", "KUMBAKONAM": "Thanjavur", "PATTUKKOTTAI": "Thanjavur",
    
    # Theni District
    "THENI": "Theni", "PERIYAKULAM": "Theni", "CUMBUM": "Theni"
}


def resolve_canonical_district(dist_raw: str, mkt_raw: str) -> str:
    d_clean = (dist_raw or "").strip().upper().replace(" CITY", "").replace(" MARKET", "")
    m_clean = (mkt_raw or "").strip().upper().replace(" CITY", "").replace(" MARKET", "")
    
    if d_clean in CANONICAL_DISTRICT_MAP:
        return CANONICAL_DISTRICT_MAP[d_clean]
    if m_clean in CANONICAL_DISTRICT_MAP:
        return CANONICAL_DISTRICT_MAP[m_clean]
        
    for k, v in CANONICAL_DISTRICT_MAP.items():
        if k in d_clean or k in m_clean:
            return v
            
    return title_name(dist_raw or "Tamilnadu")


class CommodityTransformer:
    """Normalize dates, prices, and naming conventions."""

    def transform(self, records: Iterable[RawCommodity]) -> List[CommodityRecord]:
        transformed: List[CommodityRecord] = []
        for record in records:
            modal_price = parse_int_price(record.modal_price)
            normalized_date = parse_date(record.date)
            if modal_price is None or normalized_date is None:
                continue

            scraped_time = record.scraped_time
            if not isinstance(scraped_time, datetime):
                scraped_time = datetime.utcnow()

            canonical_dist = resolve_canonical_district(record.district, record.market)

            transformed.append(
                CommodityRecord(
                    commodity=title_name(record.commodity),
                    category=title_name(record.category or "Other"),
                    district=canonical_dist,
                    market=title_name(record.market),
                    variety=title_name(record.variety),
                    minimum_price=parse_int_price(record.minimum_price),
                    maximum_price=parse_int_price(record.maximum_price),
                    modal_price=modal_price,
                    date=normalized_date,
                    source_url=str(record.source_url or ""),
                    scraped_time=scraped_time,
                    unit=str(record.unit or "Kg").strip() or "Kg",
                )
            )
        return transformed

