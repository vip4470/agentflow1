from datetime import datetime, timezone

from app.agent.guardrails import execute_tool_call
from app.config import Settings
from app.database import SessionLocal
from app.models import Complaint
from app.redact import pseudonym, redact_text


def test_regex_redaction_of_structured_identifiers():
    t, c = redact_text("Mail me at jane.doe@corp.in, call +91 98765 43210 or 9876543210. "
                       "Card 4111 1111 1111 1111, PAN ABCDE1234F, Aadhaar 1234 5678 9012.")
    for raw in ("jane.doe", "98765", "4111", "ABCDE", "5678 9012"):
        assert raw not in t
    assert {"EMAIL", "PHONE", "CARD", "PAN", "ID_NUMBER"} <= set(c)


def test_order_numbers_and_normal_text_are_not_destroyed():
    t, c = redact_text("Order #54313 arrived 6 days late; invoice 20241105; qty 12.")
    assert t == "Order #54313 arrived 6 days late; invoice 20241105; qty 12." and not c


def test_card_like_number_failing_luhn_is_kept():
    t, _ = redact_text("tracking 1234 5678 9012 3456")
    assert "1234 5678 9012 3456" in t


def test_pseudonym_is_stable_and_hides_the_name():
    assert pseudonym("Asha Patil") == pseudonym("  asha patil ") != pseudonym("Rohan Mehta")
    assert "Asha" not in pseudonym("Asha Patil")


def test_tool_output_is_redacted_before_the_model_sees_it(client):
    with SessionLocal() as db:
        db.add(Complaint(customer="Secret Person", category="billing", severity="critical",
                         text="Call +91 98765 43210 / mail leak@victim.org about card 4111111111111111",
                         created_at=datetime.now(timezone.utc)))
        db.commit()
    out = execute_tool_call(SessionLocal, Settings(), "rx", "fetch_complaints", {"days": 7, "limit": 50})
    assert out.ok and out.redactions >= 3
    for raw in ("Secret Person", "98765", "leak@victim.org", "4111111111111111"):
        assert raw not in out.content
    assert "Customer-" in out.content and "[EMAIL]" in out.content


def test_redaction_can_be_switched_off(client):
    out = execute_tool_call(SessionLocal, Settings(redact_pii=False), "rx2", "fetch_complaints", {"days": 30, "limit": 50})
    assert out.ok and out.redactions == 0
