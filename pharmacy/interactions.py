"""
Built-in drug interaction table (starter set of well-established pairs).

Each entry: (keywords for drug A, keywords for drug B, severity, effect). Matching is by lowercase
substring on the generic name, so "ACE inhibitor" covers enalapril, lisinopril and similar names.
Pharmacists review this list; it is not a substitute for a full interaction database.
"""
INTERACTIONS = [
    (("warfarin",), ("aspirin",), "Major", "Bleeding risk"),
    (("warfarin",), ("ibuprofen", "diclofenac", "naproxen"), "Major", "Bleeding risk"),
    (("warfarin",), ("co-trimoxazole", "cotrimoxazole", "metronidazole"), "Major", "Raised INR, bleeding risk"),
    (("simvastatin",), ("clarithromycin",), "Major", "Muscle damage (myopathy); combination should be avoided"),
    (("ciprofloxacin",), ("theophylline",), "Major", "Theophylline toxicity"),
    (("methotrexate",), ("co-trimoxazole", "cotrimoxazole"), "Major", "Bone marrow suppression"),
    (("sildenafil",), ("nitroglycerin", "isosorbide"), "Major", "Severe hypotension; combination is contraindicated"),
    (("ace inhibitor", "lisinopril", "enalapril"), ("potassium",), "Moderate", "Hyperkalaemia"),
    (("ace inhibitor", "lisinopril", "enalapril"), ("ibuprofen", "diclofenac", "naproxen"), "Moderate",
     "Kidney injury and reduced blood pressure control"),
]


def _matches(keywords, name):
    return any(k in name for k in keywords)


def find_interactions(new_name, other_names):
    """Returns [(other name, severity, effect)] for each interaction between the new drug and the others."""
    new = (new_name or "").lower()
    found = []
    for other in other_names:
        low = (other or "").lower()
        for a, b, severity, effect in INTERACTIONS:
            if (_matches(a, new) and _matches(b, low)) or (_matches(b, new) and _matches(a, low)):
                found.append((other, severity, effect))
    return found
