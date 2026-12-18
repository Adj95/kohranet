"""Transport corridors across the Indo-Gangetic Plain that fog shuts down.

Waypoints are approximate city coordinates along each route (not survey-grade
alignments); they are used to sample the fog map at ~10 km spacing.
"""
from __future__ import annotations

ROADS = {
    "yamuna_expressway": {
        "name": "Yamuna Expressway (Greater Noida - Agra)",
        "stops": [("Greater Noida", 28.47, 77.50), ("Jewar", 28.13, 77.56),
                  ("Mathura", 27.49, 77.67), ("Agra", 27.18, 78.02)],
    },
    "agra_lucknow_expressway": {
        "name": "Agra-Lucknow Expressway",
        "stops": [("Agra", 27.18, 78.02), ("Firozabad", 27.15, 78.39), ("Etawah", 26.78, 79.02),
                  ("Kannauj", 27.05, 79.92), ("Unnao", 26.55, 80.49), ("Lucknow", 26.85, 80.95)],
    },
    "nh44_delhi_amritsar": {
        "name": "NH-44 / GT Road (Delhi - Amritsar)",
        "stops": [("Delhi", 28.70, 77.10), ("Panipat", 29.39, 76.97), ("Karnal", 29.69, 76.99),
                  ("Ambala", 30.38, 76.78), ("Ludhiana", 30.90, 75.85), ("Jalandhar", 31.33, 75.58),
                  ("Amritsar", 31.63, 74.87)],
    },
    "purvanchal_expressway": {
        "name": "Purvanchal Expressway (Lucknow - Ghazipur)",
        "stops": [("Lucknow", 26.80, 81.10), ("Sultanpur", 26.26, 82.07),
                  ("Azamgarh", 26.07, 83.18), ("Ghazipur", 25.58, 83.58)],
    },
    "nh19_kanpur_kolkata": {
        "name": "NH-19 (Kanpur - Varanasi - Kolkata)",
        "stops": [("Kanpur", 26.45, 80.33), ("Prayagraj", 25.44, 81.85), ("Varanasi", 25.32, 82.97),
                  ("Aurangabad (Bihar)", 24.75, 84.37), ("Dhanbad", 23.80, 86.43), ("Kolkata", 22.57, 88.36)],
    },
}

RAIL = {
    "delhi_howrah": {
        "name": "Delhi - Howrah trunk line",
        "stops": [("New Delhi", 28.64, 77.22), ("Aligarh", 27.88, 78.08), ("Kanpur", 26.45, 80.35),
                  ("Prayagraj", 25.44, 81.83), ("Pt. DD Upadhyaya Jn", 25.28, 83.12), ("Gaya", 24.80, 85.00),
                  ("Dhanbad", 23.79, 86.43), ("Howrah", 22.58, 88.34)],
    },
    "delhi_patna": {
        "name": "Delhi - Patna (via Pt. DD Upadhyaya)",
        "stops": [("New Delhi", 28.64, 77.22), ("Kanpur", 26.45, 80.35), ("Prayagraj", 25.44, 81.83),
                  ("Pt. DD Upadhyaya Jn", 25.28, 83.12), ("Buxar", 25.56, 83.98), ("Patna", 25.60, 85.14)],
    },
    "delhi_lucknow": {
        "name": "Delhi - Lucknow",
        "stops": [("New Delhi", 28.64, 77.22), ("Moradabad", 28.84, 78.77), ("Bareilly", 28.36, 79.43),
                  ("Lucknow", 26.83, 80.92)],
    },
    "delhi_amritsar": {
        "name": "Delhi - Amritsar",
        "stops": [("New Delhi", 28.64, 77.22), ("Ambala", 30.37, 76.78), ("Ludhiana", 30.91, 75.85),
                  ("Jalandhar", 31.33, 75.58), ("Amritsar", 31.63, 74.87)],
    },
}


def waypoints(route: dict):
    return [(lat, lon) for _, lat, lon in route["stops"]], [n for n, _, _ in route["stops"]]
