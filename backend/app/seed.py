"""Seed demo complaints so the agent has something to analyse."""
import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from .models import Complaint, Schedule

TEMPLATES = {
    "delivery": [
        ("critical", "Order #{n} never arrived after 3 weeks and support is not responding."),
        ("critical", "Order #{n} lost. Call me on {phone} or write to {email}, this is urgent."),
        ("major", "Delivery was 6 days late and the package was damaged."),
        ("minor", "Courier left the parcel with a neighbour without notice."),
    ],
    "billing": [
        ("critical", "I was charged twice for order #{n}; need an urgent refund."),
        ("major", "Card {card} was billed twice, my PAN is {pan}. Please fix."),
        ("major", "Invoice shows wrong tax amount."),
        ("minor", "Receipt email arrived without my company name."),
    ],
    "product quality": [
        ("critical", "Device from order #{n} overheated and smelled of burning."),
        ("major", "Item stopped working after two days."),
        ("minor", "Packaging was scratched but the product works."),
    ],
    "support": [
        ("major", "Waited 40 minutes on hold and the call dropped."),
        ("minor", "Chat agent gave me a generic answer."),
    ],
    "website": [
        ("major", "Checkout page crashes on mobile Safari."),
        ("minor", "Search results ignore my filters."),
    ],
}
WEIGHTS = {"delivery": 7, "billing": 4, "product quality": 4, "support": 3, "website": 2}
NAMES = ["Asha Patil", "Rohan Mehta", "Priya Nair", "Karan Shah", "Neha Joshi", "Vikram Rao",
         "Sneha Kulkarni", "Amit Desai", "Pooja Iyer", "Rahul Verma", "Meera Pillai", "Sanjay Gupta"]


def seed_if_empty(session_factory, force: bool = False) -> int:
    with session_factory() as db:
        if not force and db.scalar(select(func.count()).select_from(Complaint)):
            return 0
        rng = random.Random(42)  # deterministic demo data
        now = datetime.now(timezone.utc)
        cats = list(WEIGHTS)
        rows = []
        for i in range(60):
            cat = rng.choices(cats, weights=[WEIGHTS[c] for c in cats])[0]
            sev, text = rng.choice(TEMPLATES[cat])
            rows.append(Complaint(
                customer=rng.choice(NAMES), category=cat, severity=sev,
                text=text.format(n=rng.randint(10000, 99999), phone=f"+91 9{rng.randint(100000000, 999999999)}",
                                 email=f"user{rng.randint(10, 99)}@example.org", card="4111 1111 1111 1111", pan="ABCDE1234F"),
                created_at=now - timedelta(hours=rng.randint(1, 24 * 20)),
            ))
        db.add_all(rows)
        db.commit()
        return len(rows)


def seed_default_schedule(session_factory) -> None:
    """One demo schedule so the 'runs on its own' behaviour is visible right after first start."""
    from datetime import datetime, timezone

    with session_factory() as db:
        if db.scalar(select(func.count()).select_from(Schedule)):
            return
        db.add(Schedule(
            name="Daily complaint digest",
            task="Find the most critical customer complaints from the last 24 hours and prepare a report",
            interval_minutes=1440, enabled=True, next_run_at=datetime.now(timezone.utc)))
        db.commit()
