from math import radians, sin, cos, asin, sqrt


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 6371.0 * 2 * asin(sqrt(a))


def estimate_travel_minutes(lat1: float, lon1: float, lat2: float, lon2: float, speed_kmph: float = 25.0) -> float:
    distance = haversine_km(lat1, lon1, lat2, lon2) * 1.35
    return distance / max(speed_kmph, 1.0) * 60
