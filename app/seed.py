"""Sample marketplace data that looks like a real, lived-in platform.

Realistic names / phones / emails, ratings that are the AVERAGE of real review rows, jobs_done = completed
bookings, mixed verification, a few unavailable workers. Seeded accounts get random unusable passwords
(nobody can log in as them). Two optional login accounts are created only if DEMO_PASSWORD is set.
Runs once: only when the workers table is empty and SEED_DEMO=1.
"""
import os
import random
import secrets
import zlib
from datetime import date, datetime, timedelta
from sqlalchemy import select, func
from werkzeug.security import generate_password_hash
from .extensions import db
from .models import User, WorkerProfile, Booking, Payment, Review, Requirement
from .ml import AREAS, SKILLS, models, coords

FEMALE = ["Sunita", "Meena", "Kavita", "Rekha", "Lata", "Anita", "Savita", "Shobha", "Pooja", "Geeta", "Radha", "Seema",
          "Asha", "Usha", "Jyoti", "Manisha", "Sangita", "Vaishali", "Archana", "Sharda", "Kalpana", "Rani", "Nisha", "Sarika"]
MALE = ["Ramesh", "Suresh", "Mahesh", "Dinesh", "Ganesh", "Prakash", "Sanjay", "Vijay", "Anil", "Ravi", "Deepak", "Santosh",
        "Nitin", "Sachin", "Rajesh", "Amit", "Vikas", "Pravin"]
LAST = ["Patil", "Jadhav", "Shinde", "More", "Pawar", "Kale", "Gaikwad", "Sawant", "Yadav", "Kamble", "Chavan", "Mane",
        "Bhosale", "Salunkhe", "Kulkarni", "Gaware", "Thorat", "Dhumal", "Waghmare", "Nikam", "Lokhande", "Shelar"]
C_FIRST = ["Aarav", "Neha", "Rohan", "Priya", "Kunal", "Sneha", "Ankita", "Siddharth", "Mrunal", "Tanvi", "Omkar", "Isha",
           "Akash", "Pallavi", "Varun", "Shruti", "Harsh", "Divya"]
C_LAST = ["Deshmukh", "Kulkarni", "Joshi", "Mehta", "Iyer", "Gokhale", "Bapat", "Phadke", "Shah", "Naik", "Rao", "Menon", "Desai"]

BIO = {
    "maid": ["Daily sweeping, mopping, dishes and utensils. Punctual and honest, works quietly.",
             "Full household help for 2BHK/3BHK flats. Careful with fragile things.",
             "Cleaning, laundry and basic kitchen help. Has worked in the same society for years."],
    "cook": ["Home-style Maharashtrian and North Indian food, keeps the kitchen very clean.",
             "Makes fresh rotis, bhaji, dal-rice and festival specials. Can cook for 4 to 8 people.",
             "Veg and non-veg, tiffin packing for office-goers. Follows your recipes and spice level."],
    "cleaner": ["Deep cleaning of bathrooms, kitchen and balconies. Brings own scrubs on request.",
                "Weekly and monthly deep-clean visits. Good with tiles, glass and stainless steel."],
    "babysitter": ["Looks after toddlers and school kids, first-aid trained. Calm and patient.",
                   "Experienced with infants, feeding and nap routines. Plays and helps with homework."],
    "driver": ["Safe city driver with a clean licence. Knows all the shortcuts and parking spots.",
               "Calm, punctual, handles manual and automatic cars. Available for school and office runs."],
}
REVIEW = {
    "maid": ["Very reliable, never misses a day.", "Clean work and polite with the kids.", "Honest and hardworking. Recommended.",
             "Comes on time and finishes everything properly.", "Good work, but sometimes leaves early.", "Very neat with the kitchen."],
    "cook": ["Food is tasty and the kitchen stays spotless.", "Understands our spice level perfectly.", "Rotis are always soft, great for the family.",
             "Good cook, a bit slow on busy mornings.", "Made wonderful food for our guests.", "Punctual and hygienic."],
    "cleaner": ["Bathrooms look brand new.", "Thorough deep cleaning, worth the money.", "Careful with the glass and tiles.",
                "Good job overall, needed one touch-up.", "Quick and efficient."],
    "babysitter": ["Our son adores her. Very caring.", "Patient and watchful, we feel relaxed at work.", "Great with feeding and nap time.",
                   "Reliable and kind. Kids look forward to her.", "Good, though a little strict at times."],
    "driver": ["Safe driver, always on time.", "Knows the city very well, smooth driving.", "Polite and careful with the car.",
               "Very punctual for school pickups.", "Good driver, flexible with timings."],
}
LANGS = ["Marathi", "Hindi, Marathi", "Hindi, Marathi, English", "Marathi, Kannada", "Hindi", "Hindi, English"]
HEADCOUNT = {"Pune": 44, "Mumbai": 26, "Sangli": 14}
CUSTOMERS = {"Pune": 14, "Mumbai": 8, "Sangli": 5}


SOCIETY = ["Skyline Heights", "Green Park Residency", "Lake View Society", "Sunrise Apartments", "Orchid Towers", "Maple Court"]
LIMIT_KEYS = ["dust", "chemicals", "smoke", "heavy", "standing", "stairs", "pets"]


def _society(r, area):
    """Each area has a few apartment names; the same name is reused so neighbours really share a building."""
    i = sorted(SOCIETY, key=lambda x: zlib.crc32(f'{area}{x}'.encode()) % 97)[:3]
    return r.choice(i)


def _phone(r):
    return str(r.choice([7, 8, 9, 9, 9])) + "".join(str(r.randint(0, 9)) for _ in range(9))


def seed(app):
    cfg = app.config
    if not db.session.scalar(select(User.id).where(User.role == "admin")):
        db.session.add(User(role="admin", name="HomeMatch Admin", email=cfg["ADMIN_EMAIL"],
                            password_hash=generate_password_hash(cfg["ADMIN_PASSWORD"])))
        db.session.commit()
    if not cfg["SEED_DEMO"] or db.session.scalar(select(func.count()).select_from(WorkerProfile)):
        return

    r, m = random.Random(21), models()
    used = set()

    def email(first, last):
        base = f"{first}.{last}".lower()
        e, n = f"{base}@gmail.com", 1
        while e in used:
            n += 1
            e = f"{base}{r.choice(['', '9', '07', '85'])}{n}@gmail.com"
        used.add(e)
        return e

    def locked():
        return generate_password_hash(secrets.token_urlsafe(24))   # nobody can log in as a sample user

    # ---- customers
    customers = {c: [] for c in AREAS}
    for city, n in CUSTOMERS.items():
        for _ in range(n):
            first, last = r.choice(C_FIRST), r.choice(C_LAST)
            area = r.choice(list(AREAS[city]))
            lat, lng = coords(city, area)
            u = User(role="customer", name=f"{first} {last}", email=email(first, last), phone=_phone(r), password_hash=locked(),
                     city=city, area=area, lat=lat, lng=lng, society=_society(r, area) if r.random() < .8 else "",
                     created_at=datetime.utcnow() - timedelta(days=r.randint(30, 400)))
            db.session.add(u)
            customers[city].append(u)

    # ---- workers
    workers = []
    for city, n in HEADCOUNT.items():
        for i in range(n):
            sk = r.choices(SKILLS, [30, 24, 14, 14, 18])[0]
            fem = sk != "driver" or r.random() < .05
            first = r.choice(FEMALE if fem else MALE)
            last = r.choice(LAST)
            area = r.choice(list(AREAS[city]))
            lat, lng = coords(city, area)
            exp = min(25, max(0, int(r.gauss(6, 4))))
            fair = m.fair_salary(sk, exp, r.uniform(3.8, 4.8), city, area=area)
            u = User(role="worker", name=f"{first} {last}", email=email(first, last), phone=_phone(r), password_hash=locked(),
                     city=city, area=area, lat=lat + r.uniform(-.012, .012), lng=lng + r.uniform(-.012, .012),
                     society=_society(r, area) if r.random() < .6 else "", address=f"{r.randint(2, 90)}, {area}, {city}",
                     dob=date.today() - timedelta(days=365 * (20 + min(exp, 30)) + r.randint(0, 900)),
                     created_at=datetime.utcnow() - timedelta(days=r.randint(20, 500)))
            db.session.add(u)
            db.session.flush()
            db.session.add(WorkerProfile(
                user_id=u.id, skill=sk, experience=exp, rating=0.0, jobs_done=0,
                expected_salary=int(round(fair * r.uniform(.92, 1.1) / 100) * 100),
                shift=r.choices(["morning", "evening", "fullday"], [40, 20, 40])[0], bio=r.choice(BIO[sk]),
                verified=r.choices(["verified", "none", "pending"], [64, 30, 6])[0],
                available=r.random() < .9, languages=r.choice(LANGS),
                job_type=r.choices(["full", "part", "livein"], [45, 45, 10])[0], max_km=r.choice([3, 5, 8, 10, 15, 20]),
                work_areas=",".join(dict.fromkeys(r.sample(list(AREAS[city]), r.randint(1, min(3, len(AREAS[city])))) + [area])) if r.random() < .5 else "",
                limits=",".join(r.sample(LIMIT_KEYS, r.randint(1, 2))) if r.random() < .25 else "",
                houses_in_society=r.randint(1, 4) if u.society else 0, max_houses_day=r.choice([4, 5, 6, 8]), open_to_more=r.random() < .8,
                docs="aadhaar,photo" + (",address" if r.random() < .6 else ""), resume_public=r.random() < .3))
            workers.append(u)
    db.session.commit()

    # ---- booking history -> reviews -> real averages
    for w in workers:
        p = w.profile
        pool = customers[w.city]
        n = min(len(pool), max(0, int(r.gauss(min(p.experience, 10) / 3, 1.6))))
        if r.random() < .12:
            n = 0                                              # some workers are simply new
        if n == 0:
            continue
        stars_given = []
        for c in r.sample(pool, n):
            start = date.today() - timedelta(days=r.randint(35, 330))
            shift = p.shift if p.shift != "fullday" else r.choice(["morning", "evening", "fullday"])
            sal = int(round(p.expected_salary * r.uniform(.93, 1.04) / 100) * 100)
            b = Booking(customer_id=c.id, worker_id=w.id, skill=p.skill, shift=shift, start_date=start, offered_salary=sal,
                        final_salary=sal, status="completed", created_at=datetime.combine(start, datetime.min.time()) - timedelta(days=3))
            db.session.add(b)
            db.session.flush()
            done_at = datetime.combine(start, datetime.min.time()) + timedelta(days=30)
            db.session.add(Payment(booking_id=b.id, amount=sal, fee=round(sal * cfg["PLATFORM_FEE"]), status="released",
                                   created_at=b.created_at, settled_at=done_at))
            st = r.choices([5, 4, 3], [58, 32, 10])[0]
            stars_given.append(st)
            db.session.add(Review(booking_id=b.id, worker_id=w.id, customer_id=c.id, stars=st,
                                  text=r.choice(REVIEW[p.skill]) if r.random() < .85 else "", created_at=done_at))
        p.jobs_done = n
        p.rating = round(sum(stars_given) / len(stars_given), 2)
    db.session.commit()

    # ---- a few families already looking for help in their own apartment
    for city, pool in customers.items():
        for c in [c for c in pool if c.society][:4]:
            db.session.add(Requirement(customer_id=c.id, skill=r.choice(["maid", "cook", "maid"]), hire_type=r.choice(["full", "half"]), hours=r.choice([4, 6, 8]),
                                       city=city, area=c.area, society=c.society, budget_min=5000, budget_max=11000))
    db.session.commit()

    # ---- optional login accounts for you (only if DEMO_PASSWORD is set in .env)
    pw = os.getenv("DEMO_PASSWORD")
    if pw:
        hp = generate_password_hash(pw)
        lat, lng = coords("Pune", "Kothrud")
        db.session.add(User(role="customer", name="Demo Customer", email="demo.customer@homematch.in", phone=_phone(r),
                            password_hash=hp, city="Pune", area="Kothrud", lat=lat, lng=lng, society="Skyline Heights"))
        wu = User(role="worker", name="Demo Worker", email="demo.worker@homematch.in", phone=_phone(r), password_hash=hp,
                  city="Pune", area="Kothrud", lat=lat, lng=lng, society="Skyline Heights", address="12, Kothrud, Pune",
                  dob=date.today() - timedelta(days=365 * 34))
        db.session.add(wu)
        db.session.flush()
        db.session.add(WorkerProfile(user_id=wu.id, skill="cook", experience=5, expected_salary=m.fair_salary("cook", 5, 4.2, "Pune"),
                                     shift="fullday", bio=BIO["cook"][0], verified="verified", languages="Hindi, Marathi"))
        db.session.commit()
