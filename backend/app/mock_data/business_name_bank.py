"""Vocabulary the mock discovery pipeline draws from.

Extends the sample data used in the approved UI design (Piedmont Fresh
Farms, Carolina Craft Provisions, etc.) combinatorially so different
missions produce different-looking, but plausible, results.
"""

REGION_ADJECTIVES = [
    "Piedmont", "Carolina", "Blue Ridge", "Southern", "Tarheel",
    "Queen City", "Foothills", "Catawba Valley", "Old Mill", "Cedar Creek",
    "Riverbend", "Heritage", "Crossroads", "Highland", "Copperline",
]

FOOD_CATEGORIES = [
    ("Produce · Wholesale", ["Produce", "Wholesale", "Organic", "Fresh Foods"]),
    ("Specialty Foods", ["Condiments", "Sauces", "Specialty Foods"]),
    ("Honey & Preserves", ["Honey", "Preserves", "Jams"]),
    ("Bakery · Wholesale", ["Bread", "Pastries", "Wholesale"]),
    ("Coffee", ["Coffee", "Roasting"]),
    ("Beverages", ["Kombucha", "Beverages", "Non-Alcoholic"]),
    ("Dairy", ["Dairy", "Cheese", "Milk"]),
    ("Meat & Poultry", ["Meat", "Poultry", "Butcher"]),
]

ORG_CATEGORIES = [
    ("Nonprofit · Agriculture", ["Sustainable Agriculture", "Community Programs"]),
    ("Trade Association", ["Industry Association", "Advocacy"]),
    ("Chamber of Commerce", ["Business Network", "Local Economy"]),
    ("Community Development", ["Economic Development", "Local Business"]),
]

EVENT_CATEGORIES = [
    ("Farmers Market", ["Market", "Local Vendors"]),
    ("Trade Show", ["B2B", "Networking"]),
    ("Industry Conference", ["Conference", "Networking"]),
    ("Community Festival", ["Festival", "Public Event"]),
]

FOOD_SUFFIXES = ["Farms", "Provisions", "Co.", "Roasters", "Bakery", "Farmstead", "Meats", "Bee Co."]
ORG_SUFFIXES = ["Alliance", "Coalition", "Network", "Association", "Collective"]
EVENT_SUFFIXES = ["Market", "Expo", "Summit", "Gathering"]

DESCRIPTION_TEMPLATES = {
    "vendor": [
        "{category} supplier serving the {location} area, with {trait}.",
        "Regional {category_lower} business based near {location}, known for {trait}.",
        "Small-batch {category_lower} producer with {trait}.",
    ],
    "organization": [
        "{category} organization operating in and around {location}, focused on {trait}.",
        "Nonprofit supporting {trait} across the {location} region.",
    ],
    "event": [
        "{category} held near {location}, drawing attendees interested in {trait}.",
    ],
}

TRAITS = [
    "an established wholesale distribution network",
    "active direct-to-consumer online sales",
    "strong regional brand recognition",
    "growing demand from local retailers",
    "a loyal base of repeat customers",
    "recent expansion into new product lines",
]


def category_bank(lead_type: str) -> list[tuple[str, list[str]]]:
    if lead_type == "organization":
        return ORG_CATEGORIES
    if lead_type == "event":
        return EVENT_CATEGORIES
    return FOOD_CATEGORIES


def suffix_bank(lead_type: str) -> list[str]:
    if lead_type == "organization":
        return ORG_SUFFIXES
    if lead_type == "event":
        return EVENT_SUFFIXES
    return FOOD_SUFFIXES
