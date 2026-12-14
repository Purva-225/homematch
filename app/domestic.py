"""Everyday-life rules for the worker and hirer sides: work limits, hire types, apartment matching, calendar and resume.

Kept free of Flask so it can be tested on its own. Health data is handled with care: workers pick from a short list of
work limits (for example "avoids dusty work"). We never store a diagnosis, and the reason a worker left earlier work is
private to the worker and our review team.
"""
from datetime import date, timedelta
import calendar as _cal

JOB_TYPES = {"full": "Full-time", "part": "Part-time", "livein": "Live-in"}
HIRE_TYPES = {"full": "Full time", "half": "Half day", "ondemand": "On demand"}
HIRE_HOURS = [2, 3, 4, 6, 8, 10, 12]
# which worker job types suit which kind of hiring
HIRE_FIT = {"full": {"full", "livein"}, "half": {"part", "full"}, "ondemand": {"part"}}

# Shared vocabulary: a worker chooses what she avoids, a family says what the work includes. A clash removes the worker.
LIMITS = {
    "dust": "Dust allergy: avoids dusty work",
    "chemicals": "Avoids strong cleaning chemicals",
    "smoke": "Avoids heavy cooking smoke",
    "heavy": "No heavy lifting",
    "standing": "Cannot stand for long hours",
    "stairs": "Avoids many stairs (no lift)",
    "pets": "Not comfortable with pets",
}
NEEDS = {
    "dust": "Dusty work (store rooms, deep dusting)",
    "chemicals": "Strong cleaning chemicals",
    "smoke": "Heavy cooking (oil, tandoor, frying)",
    "heavy": "Heavy lifting",
    "standing": "Long hours on their feet",
    "stairs": "Many stairs, no lift",
    "pets": "Pets at home",
}
LEFT_REASONS = {
    "moved": "The family moved away", "salary": "Salary issue", "timing": "Timing did not suit", "behaviour": "Behaviour of the family",
    "health": "Health reasons", "distance": "It was too far", "workload": "Too much work", "no_need": "The family no longer needed help", "other": "Something else",
}
DOC_KINDS = {"aadhaar": "Aadhaar card", "address": "Address proof", "photo": "Passport photo", "police": "Police verification", "voter": "Voter ID"}
SKILL_EXTRA = {
    "maid": ["Sweeping and mopping", "Dishes", "Laundry", "Bathroom cleaning", "Utensils"],
    "cook": ["North Indian", "Maharashtrian", "South Indian", "Chinese", "Tiffin packing", "Baking"],
    "cleaner": ["Deep cleaning", "Bathrooms", "Kitchen", "Windows and glass", "Sofa and carpet"],
    "babysitter": ["Infants", "Toddlers", "School kids", "First aid", "Homework help", "Night care"],
    "driver": ["Manual car", "Automatic car", "School runs", "Long trips", "Valid licence"],
}


def csv(s):
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def pick(values, allowed):
    """Keep only known keys, no duplicates, original order."""
    out = []
    for v in values if isinstance(values, (list, tuple)) else csv(values):
        if v in allowed and v not in out:
            out.append(v)
    return out


def age(dob, today=None):
    if not dob:
        return None
    t = today or date.today()
    return t.year - dob.year - ((t.month, t.day) < (dob.month, dob.day))


def parse_dob(text):
    try:
        d = date.fromisoformat(text)
    except (TypeError, ValueError):
        raise ValueError("Enter your date of birth like 1990-05-21.")
    a = age(d)
    if a < 18 or a > 75:
        raise ValueError("Workers must be between 18 and 75 years old.")
    return d


def hm_id(role, uid):
    return f"HM{'W' if role == 'worker' else 'C' if role == 'customer' else 'A'}-{int(uid):06d}"


def fits_hire(job_type, hire):
    return not hire or job_type in HIRE_FIT.get(hire, set(JOB_TYPES))


def conflicts(limits, needs):
    return sorted(set(pick(limits, LIMITS)) & set(pick(needs, NEEDS)))


def willing(work_areas, area, dist, max_km):
    """Is this job inside what the worker said she will accept (areas and distance)?"""
    areas = csv(work_areas)
    if areas and area and area not in areas:
        return False
    return dist is None or dist <= max(1, max_km or 10)


def group_of(same_society, is_willing):
    return 0 if same_society else 1 if is_willing else 2


GROUPS = {0: "In your apartment", 1: "Near you", 2: "Further away or outside their preferred area"}


def month_bounds(ym):
    y, m = (int(x) for x in ym.split("-"))
    if not (2000 <= y <= 2100 and 1 <= m <= 12):
        raise ValueError("bad month")
    return date(y, m, 1), date(y, m, _cal.monthrange(y, m)[1])


def daterange(a, b):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


def pitch(p, society, open_here, capacity):
    """One friendly sentence for the worker about openings in her own apartment."""
    if not society:
        return "Add your apartment name in My details and we will tell you when families there need help."
    if not p.open_to_more:
        return f"You told us you are not taking more homes. You currently work in {p.houses_in_society} home(s) in {society}."
    if p.houses_in_society and capacity <= 0:
        return f"You work in {p.houses_in_society} homes in {society}, which is your daily limit of {p.max_houses_day}."
    if open_here:
        more = f" You can take up to {capacity} more today." if p.houses_in_society else ""
        return f"{open_here} {'family' if open_here == 1 else 'families'} in {society} need a {p.skill}. You already work there, so travel is easy.{more}"
    return f"No family in {society} is looking for a {p.skill} right now. We will tell you as soon as one posts."
