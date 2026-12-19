from app.services.mapped_candidates import screen

def test_screen_is_not_clinical_verification():
    assert screen({"name":"Example General Hospital"}) is None
    assert screen({"name":"Example Eye Hospital"}) is not None
    assert screen({"name":"Example Ayurvedic Hospital"}) is not None
    assert screen({"name":"Example Clinic"}) is not None
