"""Simulated pay data and the feature table used by the salary models.

There is no real pay data yet, so the generator below encodes a pricing world with known properties. Each property is
there to test one algorithm honestly:
  * pay = base x city x locality x experience-curve x rating-curve x verified      (multiplicative => interactions)
  * the experience curve flattens with years and is steeper for cooks and drivers   (curved + interaction)
  * rating matters like an S-curve, not a straight line                              (nonlinear)
  * real wage steps: head-cook tier (cook, 8+ yrs), licensed driver (5+ yrs), top-rated sitter (4.5+),
    and an affluent-area premium for cooks and sitters in premium Mumbai localities  (thresholds + 3-way interactions)
  * jobs_done is almost a copy of experience, and has no pay effect of its own       (multicollinearity)
  * languages and bio_len have no pay effect at all                                  (decoys for Lasso)
Because the true pricing rule is known, we can also measure the error floor no model can beat.
"""
import numpy as np

SKILLS = ["maid", "cook", "cleaner", "babysitter", "driver"]
BASE = {"maid": 7000, "cook": 9000, "cleaner": 6500, "babysitter": 10000, "driver": 12500}
CITY_BUMP = {"Mumbai": 1.18, "Pune": 1.0, "Sangli": 0.82}
CITIES = list(CITY_BUMP)
AREAS = {
    "Pune": {"Kothrud": (18.5074, 73.8077), "Baner": (18.5590, 73.7868), "Hinjewadi": (18.5912, 73.7389),
             "Wakad": (18.5987, 73.7607), "Viman Nagar": (18.5679, 73.9143), "Hadapsar": (18.5089, 73.9260),
             "Aundh": (18.5580, 73.8075), "Kharadi": (18.5515, 73.9400)},
    "Mumbai": {"Andheri": (19.1136, 72.8697), "Bandra": (19.0596, 72.8295), "Powai": (19.1176, 72.9060),
               "Borivali": (19.2307, 72.8567), "Thane": (19.2183, 72.9781)},
    "Sangli": {"Vishrambag": (16.8524, 74.5815), "Miraj": (16.8300, 74.6400), "Madhavnagar": (16.8700, 74.5600)},
}
# locality tier: 0 = outer / lower rent, 1 = typical, 2 = premium
AREA_TIER = {"Kothrud": 1, "Baner": 2, "Hinjewadi": 2, "Wakad": 1, "Viman Nagar": 2, "Hadapsar": 0, "Aundh": 2, "Kharadi": 2,
             "Andheri": 1, "Bandra": 2, "Powai": 2, "Borivali": 0, "Thane": 0, "Vishrambag": 1, "Miraj": 0, "Madhavnagar": 0}
TIER_MULT = {0: 0.93, 1: 1.0, 2: 1.11}
SKILL_AMP = {"maid": 0.8, "cook": 1.25, "cleaner": 0.7, "babysitter": 1.0, "driver": 1.35}

# variables (what a person understands) and the numeric columns they become
VARIABLES = ["skill", "city", "locality", "experience", "rating", "jobs_done", "verified", "languages", "bio_len"]
COLUMNS = [f"skill_{s}" for s in SKILLS] + [f"city_{c}" for c in CITIES] + ["locality", "experience", "rating", "jobs_done", "verified", "languages", "bio_len"]
VAR_OF = {c: (c.split("_")[0] if c.startswith(("skill_", "city_")) else c) for c in COLUMNS}
LABEL = {"skill": "Skill", "city": "City", "locality": "Locality tier", "experience": "Experience (years)", "rating": "Rating",
         "jobs_done": "Jobs completed", "verified": "ID verified", "languages": "Languages spoken", "bio_len": "Bio length"}


def true_salary(skill, city, tier, exp, rating, verified):
    """The pricing rule of the simulated world (vectorised)."""
    amp = np.vectorize(SKILL_AMP.get)(skill)
    base = np.vectorize(BASE.get)(skill)
    cb = np.vectorize(CITY_BUMP.get)(city)
    tm = np.vectorize(TIER_MULT.get)(tier)
    skill, city, tier = np.asarray(skill), np.asarray(city), np.asarray(tier)
    exp, rating = np.asarray(exp, float), np.asarray(rating, float)
    smooth = base * cb * tm * (1 + 0.30 * amp * (1 - np.exp(-exp / 5))) * (1 + 0.09 * np.tanh((rating - 4.0) * 2.2)) * (1 + 0.045 * np.asarray(verified, float))
    steps = (1 + 0.12 * ((skill == "cook") & (exp >= 8))) * (1 + 0.10 * ((skill == "driver") & (exp >= 5))) \
        * (1 + 0.08 * ((skill == "babysitter") & (rating >= 4.5))) * (1 + 0.06 * ((city == "Mumbai") & (tier == 2) & np.isin(skill, ["cook", "babysitter"])))
    return smooth * steps


def typical_jobs(exp):
    return int(round(85 * exp + 15))


def make_rows(n=4000, seed=7):
    """Returns (rows: dict of arrays, y: monthly pay in rupees)."""
    r = np.random.default_rng(seed)
    skill = r.choice(SKILLS, n)
    city = r.choice(CITIES, n, p=[0.3, 0.5, 0.2])
    area = np.array([r.choice(list(AREAS[c])) for c in city])
    tier = np.array([AREA_TIER[a] for a in area])
    exp = r.integers(0, 16, n)
    rating = np.clip(r.normal(3.8 + 0.03 * exp, 0.45, n), 2.5, 5.0).round(2)
    jobs = np.maximum(0, 85 * exp * r.uniform(0.8, 1.2, n) + r.normal(15, 25, n)).round()      # ~ a copy of experience
    verified = (r.random(n) < np.clip(0.5 + 0.02 * exp, 0, 0.8)).astype(float)
    languages = r.integers(1, 5, n).astype(float)                                              # pure decoy
    bio = r.integers(20, 300, n).astype(float)                                                 # pure decoy
    y = true_salary(skill, city, tier, exp, rating, verified) * np.exp(r.normal(0, 0.03, n)) + r.normal(0, 200, n)
    rows = dict(skill=skill, city=city, area=area, locality=tier.astype(float), experience=exp.astype(float), rating=rating,
                jobs_done=jobs, verified=verified, languages=languages, bio_len=bio)
    return rows, y


def design(rows):
    """dict of arrays -> numeric matrix with COLUMNS order."""
    cols = [(np.asarray(rows["skill"]) == s).astype(float) for s in SKILLS] + [(np.asarray(rows["city"]) == c).astype(float) for c in CITIES]
    cols += [np.asarray(rows[k], float) for k in ("locality", "experience", "rating", "jobs_done", "verified", "languages", "bio_len")]
    return np.column_stack(cols)


def one_row(skill, city, experience, rating, area=None, jobs_done=None, verified=True, languages=2, bio_len=120):
    """A single worker as a row dict. Missing facts are filled with what is typical (documented in docs/ARCHITECTURE.md)."""
    skill = skill if skill in SKILLS else "maid"
    city = city if city in CITY_BUMP else "Pune"
    exp = float(max(0, min(40, experience)))
    tier = AREA_TIER.get(area, 1)
    return dict(skill=[skill], city=[city], area=[area or ""], locality=[float(tier)], experience=[exp], rating=[float(rating)],
                jobs_done=[float(typical_jobs(exp) if jobs_done is None else jobs_done)], verified=[1.0 if verified else 0.0],
                languages=[float(languages)], bio_len=[float(bio_len)])


def true_for(rows):
    return true_salary(rows["skill"], rows["city"], np.asarray(rows["locality"]).astype(int), rows["experience"], rows["rating"], rows["verified"])
