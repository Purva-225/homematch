import random
from datetime import date, timedelta, datetime
from sqlalchemy import select, func
from werkzeug.security import generate_password_hash
from .extensions import db
from .models import User, WorkerProfile, Booking, Payment, Review
from .ml import AREAS, SKILLS, models, coords
from . import services as sv

FIRST_F = ["Sunita", "Meena", "Kavita", "Rekha", "Lata", "Anita", "Savita", "Shobha", "Pooja", "Geeta", "Radha", "Seema", "Asha", "Usha", "Jyoti", "Manisha"]
FIRST_M = ["Ramesh", "Suresh", "Mahesh", "Dinesh", "Ganesh", "Prakash", "Sanjay", "Vijay", "Anil", "Ravi", "Deepak", "Santosh"]
LAST = ["Patil", "Jadhav", "Shinde", "More", "Pawar", "Kale", "Gaikwad", "Sawant", "Yadav", "Kamble", "Chavan", "Mane"]
BIO = {"maid": "Sweeping, mopping, dishes and daily cleaning. Punctual and honest.", "cook": "Home-style Maharashtrian and North Indian food, hygienic kitchen habits.",
       "cleaner": "Deep cleaning of bathrooms, kitchens and balconies.", "babysitter": "Caring for toddlers and school kids, first-aid trained.",
       "driver": "Safe city driver with a clean licence, knows all shortcuts."}


def seed(app):
    cfg = app.config
    if not db.session.scalar(select(User.id).where(User.role == "admin")):
        db.session.add(User(role="admin", name="HomeMatch Admin", email=cfg["ADMIN_EMAIL"],
                            password_hash=generate_password_hash(cfg["ADMIN_PASSWORD"])))
        db.session.commit()
    if not cfg["SEED_DEMO"] or db.session.scalar(select(func.count()).select_from(WorkerProfile)):
        return
    r, m = random.Random(11), models()
    pw = generate_password_hash("demo123")
    n = 0
    for city, areas in AREAS.items():
        for _ in range({"Pune": 28, "Mumbai": 18, "Sangli": 10}[city]):
            sk = r.choice(SKILLS)
            fem = sk != "driver"
            name = f"{r.choice(FIRST_F if fem else FIRST_M)} {r.choice(LAST)}"
            area = r.choice(list(areas))
            lat, lng = coords(city, area)
            exp = r.randint(0, 14)
            rating = round(r.uniform(3.4, 4.9), 1)
            fair = m.fair_salary(sk, exp, rating, city)
            n += 1
            u = User(role="worker", name=name, email=f"worker{n}@demo.in", phone=f"98{r.randint(10000000, 99999999)}", password_hash=pw,
                     city=city, area=area, lat=lat + r.uniform(-.01, .01), lng=lng + r.uniform(-.01, .01))
            db.session.add(u)
            db.session.flush()
            db.session.add(WorkerProfile(user_id=u.id, skill=sk, experience=exp, rating=rating, jobs_done=r.randint(0, 40),
                                         expected_salary=int(round(fair * r.uniform(.92, 1.1) / 100) * 100),
                                         shift=r.choice(["morning", "evening", "fullday", "fullday"]), bio=BIO[sk],
                                         verified=r.choice(["verified", "verified", "none", "pending"]),
                                         languages=r.choice(["Hindi, Marathi", "Marathi", "Hindi, English", "Hindi, Marathi, Kannada"])))
    for i in range(1, 13):
        city = "Pune" if i <= 8 else "Mumbai" if i <= 10 else "Sangli"
        area = r.choice(list(AREAS[city]))
        lat, lng = coords(city, area)
        db.session.add(User(role="customer", name=f"{r.choice(['Aarav', 'Neha', 'Rohan', 'Priya', 'Kunal', 'Sneha'])} {r.choice(['Deshmukh', 'Kulkarni', 'Joshi', 'Mehta', 'Iyer'])}",
                            email=f"customer{i}@demo.in", phone=f"97{r.randint(10000000, 99999999)}", password_hash=pw,
                            city=city, area=area, lat=lat, lng=lng))
    db.session.commit()
    # demo history so every dashboard has data
    cust = db.session.scalars(select(User).where(User.role == "customer").limit(6)).all()
    workers = db.session.scalars(select(User).where(User.role == "worker", User.city == "Pune").limit(14)).all()
    for i, c in enumerate(cust):
        w = workers[i]
        p = w.profile
        b = Booking(customer_id=c.id, worker_id=w.id, skill=p.skill, shift=p.shift if p.shift != "fullday" else "morning",
                    offered_salary=p.expected_salary, final_salary=p.expected_salary, status="completed",
                    start_date=date.today() - timedelta(days=40), created_at=datetime.utcnow() - timedelta(days=45))
        db.session.add(b)
        db.session.flush()
        db.session.add(Payment(booking_id=b.id, amount=b.final_salary, fee=round(b.final_salary * .02), status="released"))
        db.session.add(Review(booking_id=b.id, worker_id=w.id, customer_id=c.id, stars=r.randint(4, 5), text=r.choice(["Very reliable, always on time.", "Clean work and polite.", "Highly recommend!"])))
    db.session.commit()
