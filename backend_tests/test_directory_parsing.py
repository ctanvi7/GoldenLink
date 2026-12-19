from app.services.facility_discovery import parse_hospitals

def test_directory_never_claims_readiness():
    data={"elements":[{"id":123,"type":"node","lat":12.97,"lon":77.59,"tags":{"name":"Example mapped hospital","emergency":"yes"}}]}
    records=parse_hospitals(data,12.97,77.59)
    assert records[0]["readiness"]=="unknown"
    assert records[0]["clinical_capabilities_verified"] is False
    assert records[0]["id"]=="osm-node-123"
