"""Offline content-aware grouping.

Every file's text is read on this machine and scored against small keyword profiles
describing what a document is for (invoice, contract, résumé, recipe, ...). There are
no downloads, API calls, or machine-learning models. Files with no readable text fall
back to their format, and the reason is always reported to the UI.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .extractors import extract_text
from .filekinds import BROAD_TYPE_ORDER, UNREADABLE_TYPES, broad_file_type, file_extension

MIN_CONTENT_SCORE = 4.0
_HIT_CAP = 4  # repeated words add less and less, up to 2x the base weight


@dataclass(frozen=True)
class CategoryRule:
    name: str
    terms: dict[str, float]


@dataclass(frozen=True)
class ContentDecision:
    group: str
    reason: str
    matched_terms: tuple[str, ...] = ()
    score: float = 0.0
    used_fallback: bool = False
    readable_chars: int = 0


_INVOICES: dict[str, float] = {
    "invoice": 4.0, "tax invoice": 5.0, "sales invoice": 5.0, "invoice number": 3.5,
    "invoice date": 3.0, "invoice no": 3.5, "receipt": 4.0, "sales receipt": 5.0,
    "cash receipt": 4.5, "official receipt": 4.5, "bill to": 4.0, "sold to": 3.5,
    "ship to": 2.5, "remit to": 4.0, "amount due": 4.0, "balance due": 4.0,
    "total due": 3.5, "payment due": 3.5, "due date": 2.0, "subtotal": 2.5,
    "sub-total": 2.5, "purchase order": 3.0, "payment terms": 3.0, "unit price": 2.5,
    "qty": 2.0, "quantity": 1.0, "line item": 2.5, "order number": 2.5,
    "order no": 2.0, "cashier": 2.0, "change due": 3.0, "thank you for shopping": 3.0,
    "discount": 0.75, "vat": 0.75, "tax": 0.5, "total": 0.5, "amount": 0.5,
    "paid": 1.0, "payment": 1.0,
}

_CONTRACTS: dict[str, float] = {
    "agreement": 3.0, "contract": 3.0, "this agreement": 4.0, "this contract": 4.0,
    "terms and conditions": 4.0, "terms of service": 3.5, "governing law": 4.0,
    "hereby": 3.0, "indemnify": 4.0, "indemnification": 4.0, "liability": 1.5,
    "limitation of liability": 4.5, "non-disclosure": 4.0, "nondisclosure": 4.0,
    "confidentiality": 3.0, "lease agreement": 5.0, "rental agreement": 5.0,
    "tenancy": 3.0, "jurisdiction": 3.0, "clause": 2.0, "witness": 1.5,
    "in witness whereof": 5.0, "breach": 2.0, "termination": 2.0, "landlord": 3.0,
    "tenant": 3.0, "lessee": 3.0, "lessor": 3.0, "parties": 2.0, "party": 0.75,
    "signature": 1.5, "signed": 1.0, "effective date": 2.0, "power of attorney": 5.0,
    "last will and testament": 5.0, "affidavit": 4.0, "herein": 2.5, "hereunder": 3.0,
    "force majeure": 4.0, "arbitration": 2.5, "warranty": 1.0,
    "representations and warranties": 5.0, "employment agreement": 5.0,
    "independent contractor": 4.0, "service agreement": 4.5,
}

_BANKING: dict[str, float] = {
    "bank statement": 5.0, "account statement": 4.0, "statement period": 4.0,
    "account number": 2.5, "account no": 2.0, "routing number": 3.5,
    "routing no": 3.0, "iban": 4.0, "swift code": 4.0, "sort code": 4.0,
    "opening balance": 4.0, "closing balance": 4.0, "available balance": 3.0,
    "ledger balance": 4.0, "deposit": 2.0, "withdrawal": 2.5, "withdrawals": 2.5,
    "atm": 2.0, "loan": 1.5, "mortgage": 2.5, "interest rate": 2.0,
    "credit card": 2.0, "minimum payment": 3.0, "transaction history": 4.0,
    "wire transfer": 3.0, "beneficiary": 2.5, "savings account": 3.0,
    "checking account": 3.0, "current account": 2.5, "routing": 1.5,
    "balance": 0.75, "transaction": 1.0, "transactions": 1.0, "debit": 1.0,
    "credit": 1.0, "bank": 1.0, "investment": 1.5, "portfolio": 1.5,
    "dividend": 2.5, "dividends": 2.5, "brokerage": 3.0, "mutual fund": 3.0,
    "statement of account": 4.0,
}

_TAX_PAYROLL: dict[str, float] = {
    "tax return": 5.0, "form w-2": 5.0, "w-2": 4.0, "form 1099": 5.0, "1099": 3.5,
    "withholding": 3.5, "taxable income": 4.0, "adjusted gross income": 5.0,
    "payroll": 3.5, "payslip": 4.5, "pay slip": 4.5, "pay stub": 4.5,
    "gross pay": 4.0, "net pay": 4.0, "deductions": 2.0,
    "employer identification number": 5.0, "social security": 1.5, "tax year": 3.0,
    "filing status": 4.0, "standard deduction": 4.0, "irs": 3.0,
    "earnings statement": 4.5, "year to date": 2.0, "ytd": 2.0, "income tax": 3.5,
    "taxable": 1.5, "tax": 0.5, "employee": 0.75, "employer": 0.75, "salary": 1.5,
    "wages": 1.5, "benefits": 0.75,
}

_RESUMES: dict[str, float] = {
    "resume": 3.0, "résumé": 3.0, "curriculum vitae": 5.0, "cv": 2.0,
    "work experience": 3.0, "professional experience": 3.0, "employment history": 3.5,
    "work history": 3.5, "cover letter": 4.5, "career objective": 4.5,
    "professional summary": 3.5, "references available": 3.5, "linkedin": 2.0,
    "skills": 1.0, "education": 1.0, "certifications": 1.5, "achievements": 1.0,
    "core competencies": 3.5, "personal statement": 3.0, "job application": 3.5,
    "applicant": 1.5, "hiring manager": 3.5, "years of experience": 2.5,
    "bachelor": 1.5,
}

_MEDICAL: dict[str, float] = {
    "patient": 2.5, "patients": 2.5, "diagnosis": 4.0, "prescription": 4.0,
    "prescribed": 3.0, "dosage": 3.0, "physician": 3.5, "clinic": 2.5,
    "hospital": 2.0, "lab results": 4.0, "laboratory results": 4.0,
    "medical history": 4.0, "symptoms": 2.5, "treatment": 2.0, "medication": 2.5,
    "medications": 2.5, "blood pressure": 3.0, "heart rate": 2.0,
    "prescription number": 4.0, "rx": 1.5, "pharmacy": 2.5, "diagnosis code": 4.0,
    "follow-up appointment": 3.5, "physical examination": 3.5, "immunization": 3.0,
    "vaccination": 3.0, "allergies": 2.5, "medical certificate": 4.0,
    "discharge summary": 4.0, "health insurance": 2.5, "provider": 1.0,
    "specimen": 2.5, "test results": 2.0, "temperature": 0.5,
}

_SCHOOL: dict[str, float] = {
    "abstract": 1.5, "methodology": 3.0, "bibliography": 3.5, "citations": 3.0,
    "hypothesis": 3.5, "literature review": 4.0, "thesis": 4.0, "dissertation": 5.0,
    "coursework": 3.0, "assignment": 2.5, "syllabus": 4.0, "lecture": 2.5,
    "semester": 2.5, "student": 1.5, "professor": 2.5, "research paper": 4.0,
    "research question": 3.0, "conclusion": 1.0, "findings": 1.0, "references": 1.5,
    "appendix": 1.5, "university": 1.5, "school": 1.5, "exam": 2.5,
    "examination": 2.5, "quiz": 2.5, "grade": 1.5, "rubric": 3.5,
    "learning objectives": 3.5, "lesson plan": 4.0, "module": 1.0,
    "instructor": 2.5, "academic": 1.5, "research": 1.0, "study": 1.0,
    "introduction": 0.5, "data analysis": 1.5, "results": 0.75, "discussion": 0.5,
}

_MEETINGS: dict[str, float] = {
    "meeting minutes": 6.0, "meeting notes": 5.0, "minutes of the meeting": 6.0,
    "agenda": 2.5, "agenda item": 2.5, "attendees": 3.0, "attendee": 2.0,
    "action items": 3.5, "action item": 3.0, "discussion": 1.5,
    "next steps": 2.5, "follow-up": 1.5, "follow up": 1.5, "quorum": 4.0,
    "called to order": 4.0, "adjourned": 4.0, "apologies": 2.5, "absent": 2.0,
    "standup": 3.5, "stand-up": 3.5, "decisions": 2.0, "meeting": 0.75,
    "wrap-up": 2.0, "minutes": 1.0, "facilitator": 2.0, "conference call": 2.5,
    "retrospective": 3.0, "brainstorming": 2.0,
}

_REPORTS: dict[str, float] = {
    "report": 2.5, "reports": 1.5, "proposal": 3.0, "executive summary": 4.0,
    "findings": 2.0, "recommendations": 2.0, "recommendation": 1.5,
    "prepared by": 3.0, "prepared for": 2.5, "quarterly": 2.0, "annual report": 4.0,
    "table of contents": 1.5, "scope of work": 2.5, "background": 1.0,
    "budget": 1.5, "timeline": 1.5, "kpi": 3.0, "key performance": 3.0,
    "analysis": 1.0, "assessment": 1.5, "summary": 1.0, "methodology": 1.5,
    "conclusion": 1.0, "appendix": 1.5, "stakeholders": 2.0,
    "business plan": 4.0, "feasibility study": 4.0, "market analysis": 3.5,
    "financial statements": 2.5, "statement of financial position": 4.0,
    "income statement": 3.5, "balance sheet": 3.0, "cash flow": 3.0,
    "revenue": 1.0, "expenses": 1.0, "overview": 0.75, "introduction": 0.5,
    "objectives": 0.75, "objective": 0.5,
}

_PROJECTS: dict[str, float] = {
    "project plan": 5.0, "project charter": 5.0, "project schedule": 4.0,
    "project status": 4.0, "project timeline": 4.0, "work breakdown": 5.0,
    "milestones": 3.5, "milestone": 3.0, "roadmap": 3.5, "sprint": 3.0,
    "backlog": 2.5, "gantt": 4.5, "kickoff": 3.0, "deliverables": 2.5,
    "deliverable": 2.0, "dependencies": 2.0, "task": 1.0, "tasks": 1.0,
    "deadline": 1.5, "workstream": 3.5, "phase": 1.5, "phases": 1.5,
    "owner": 0.75, "risk register": 4.5, "action plan": 3.5,
    "implementation plan": 4.0, "project": 0.5, "project manager": 2.5,
    "sprint planning": 4.0, "user stories": 2.5, "story points": 3.5,
    "critical path": 4.0, "resource allocation": 3.0, "status update": 2.5,
    "percent complete": 3.0, "% complete": 3.0, "start date": 1.5,
    "end date": 1.5, "priority": 0.5,
}

_TRAVEL: dict[str, float] = {
    "boarding pass": 5.0, "itinerary": 4.0, "booking confirmation": 4.5,
    "flight": 2.0, "flights": 2.0, "passenger": 2.5, "pnr": 4.0, "check-in": 3.0,
    "check-out": 2.0, "hotel": 2.0, "reservation": 2.5, "airline": 3.0,
    "departure": 2.0, "arrival": 1.5, "gate": 1.0, "seat": 1.0, "baggage": 2.0,
    "train ticket": 5.0, "bus ticket": 4.5, "air ticket": 4.5, "round trip": 3.0,
    "one way": 2.0, "boarding time": 4.0, "terminal": 1.5, "airport": 2.0,
    "visa": 2.0, "passport": 2.5, "travel": 1.5, "trip": 1.0, "tour": 1.5,
    "excursion": 2.0, "lodging": 2.5, "room type": 2.5, "confirmation number": 2.0,
    "booking": 1.5, "travel agency": 3.0, "depart": 1.0, "return date": 2.0,
}

_RECIPES: dict[str, float] = {
    "recipe": 4.0, "ingredients": 4.0, "instructions": 2.0, "preheat": 3.0,
    "bake": 1.5, "tablespoon": 2.5, "tablespoons": 2.5, "teaspoon": 2.5,
    "teaspoons": 2.5, "servings": 3.0, "cook": 1.0, "stir": 1.5, "oven": 1.5,
    "skillet": 2.0, "saucepan": 2.0, "simmer": 2.5, "boil": 1.5, "whisk": 2.5,
    "dough": 2.5, "garlic": 1.0, "onion": 1.0, "flour": 1.0, "butter": 1.0,
    "sugar": 0.75, "salt": 0.75, "pepper": 0.5, "olive oil": 1.5,
    "cook time": 3.0, "prep time": 3.0, "total time": 1.5, "yield": 1.0,
    "menu": 1.5, "restaurant": 2.0, "appetizer": 2.0, "dessert": 2.0,
    "cuisine": 2.0, "marinate": 2.5, "grill": 1.5, "baking": 1.5, "cups": 1.0,
    "degrees": 1.0,
}

_GUIDES: dict[str, float] = {
    "user manual": 5.0, "owner's manual": 5.0, "owners manual": 5.0,
    "product manual": 5.0, "operating manual": 5.0, "quick start": 4.0,
    "quick start guide": 5.0, "installation guide": 4.5, "troubleshooting": 3.5,
    "warranty": 2.5, "safety instructions": 4.5, "operating instructions": 4.5,
    "setup guide": 4.0, "specifications": 1.5, "caution": 2.0, "warning": 1.5,
    "step by step": 2.5, "how to use": 3.0, "manual": 2.0, "guide": 1.0,
    "installation": 2.0, "install": 1.0, "safety": 2.0, "instructions for use": 4.5,
    "user guide": 4.5, "reference guide": 3.0, "maintenance": 1.5,
    "troubleshoot": 3.0, "package contents": 3.0, "technical support": 2.0,
    "firmware": 1.5, "assembly": 1.5, "assembly instructions": 4.5,
    "do not": 0.5, "keep away from": 2.0, "read all instructions": 3.5,
    "important safeguards": 4.0,
}

_NOTES: dict[str, float] = {
    "to-do": 3.5, "todo": 2.5, "to do list": 4.0, "shopping list": 4.5,
    "grocery list": 4.5, "reminder": 2.5, "diary": 4.0, "journal": 2.5,
    "dear diary": 5.0, "don't forget": 4.0, "birthday": 2.0, "anniversary": 2.0,
    "personal note": 3.5, "my notes": 2.5, "wishlist": 3.0, "wish list": 3.0,
    "packing list": 3.0, "bucket list": 3.5, "appointment": 1.0, "goal": 1.0,
    "goals": 1.0, "habit": 2.0, "gratitude": 3.0, "mood": 2.0, "today i": 2.0,
    "note to self": 4.0, "remember to": 3.0, "pick up": 1.0, "errands": 2.5,
    "ideas": 1.0, "thoughts": 1.0,
}

_EMAIL: dict[str, float] = {
    "unsubscribe": 3.5, "forwarded message": 4.5, "original message": 3.0,
    "reply-to": 3.0, "sent from my": 2.5, "email": 1.0, "subject": 0.75,
    "inbox": 2.0, "best regards": 1.5, "kind regards": 1.5, "warm regards": 1.5,
    "this email": 2.0, "email address": 1.0, "mailing list": 2.5,
    "newsletter": 2.5, "manage preferences": 2.0, "view in browser": 2.0,
    "you are receiving this": 3.0, "dear subscriber": 3.0, "auto-generated": 2.0,
    "do not reply": 2.5, "cc": 0.5, "bcc": 1.5, "attachments": 1.0,
    "attachment": 1.0, "thread": 0.5, "greetings": 1.0,
}

_EBOOKS: dict[str, float] = {
    "chapter": 1.5, "chapter one": 2.5, "chapter two": 2.5, "chapter three": 2.5,
    "chapter 1": 2.5, "chapter 2": 2.5, "chapter 3": 2.5, "prologue": 4.0,
    "epilogue": 4.0, "isbn": 4.0, "publisher": 2.5, "author": 1.5,
    "copyright": 2.0, "all rights reserved": 2.5, "foreword": 3.5,
    "preface": 3.0, "novel": 2.5, "fiction": 2.0, "reader": 1.0, "story": 1.0,
    "published": 1.5, "first edition": 2.5, "acknowledgments": 2.5,
    "acknowledgements": 2.5, "table of contents": 0.75, "part one": 2.0,
    "part two": 1.5, "to be continued": 2.5, "this book": 2.0, "ebook": 3.5,
    "e-book": 3.5, "short story": 3.0, "poems": 2.5, "poetry": 2.5, "tale": 2.0,
    "characters": 0.75, "plot": 1.0,
}

CATEGORY_RULES: tuple[CategoryRule, ...] = (
    CategoryRule("Invoices & Receipts", _INVOICES),
    CategoryRule("Contracts & Legal", _CONTRACTS),
    CategoryRule("Banking & Finance", _BANKING),
    CategoryRule("Tax & Payroll", _TAX_PAYROLL),
    CategoryRule("Resumes & Careers", _RESUMES),
    CategoryRule("Medical & Health", _MEDICAL),
    CategoryRule("School & Research", _SCHOOL),
    CategoryRule("Meeting Notes & Minutes", _MEETINGS),
    CategoryRule("Reports & Proposals", _REPORTS),
    CategoryRule("Projects & Plans", _PROJECTS),
    CategoryRule("Travel & Tickets", _TRAVEL),
    CategoryRule("Recipes & Food", _RECIPES),
    CategoryRule("Guides & Manuals", _GUIDES),
    CategoryRule("Notes & Personal", _NOTES),
    CategoryRule("Email & Messages", _EMAIL),
    CategoryRule("Ebooks & Reading", _EBOOKS),
)

_FALLBACK_GROUPS: tuple[str, ...] = (
    "Documents", "Spreadsheets", "Presentations", "Data & Tables", "Images", "Audio",
    "Video", "Code & Technical", "Archives & Backups", "Fonts",
    "Programs & Installers", "Other Files",
)
_FALLBACK_OVERRIDES = {"eml": "Email & Messages", "msg": "Email & Messages", "mbox": "Email & Messages"}
CONTENT_GROUP_ORDER: tuple[str, ...] = tuple(rule.name for rule in CATEGORY_RULES) + _FALLBACK_GROUPS
assert set(BROAD_TYPE_ORDER) - set(CONTENT_GROUP_ORDER) == set()


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text)


def _term_pattern(term: str) -> re.Pattern[str]:
    pieces = [re.escape(piece) for piece in _normalize(term).split(" ")]
    return re.compile(r"(?<!\w)" + r"\s+".join(pieces) + r"(?!\w)")


_COMPILED_RULES: tuple[tuple[CategoryRule, tuple[tuple[str, float, re.Pattern[str]], ...]], ...] = tuple(
    (
        rule,
        tuple((term, weight, _term_pattern(term)) for term, weight in rule.terms.items()),
    )
    for rule in CATEGORY_RULES
)


def classify_text(text: str, filename_hint: str = "") -> tuple[str | None, tuple[str, ...], float]:
    """Return (category or None, strongest matched terms, winning score)."""
    body = _normalize(text[:200_000])
    hint = _normalize(filename_hint)
    best_name: str | None = None
    best_score = 0.0
    best_hits: list[tuple[float, str]] = []

    if not body:
        return None, (), 0.0

    for rule, patterns in _COMPILED_RULES:
        score = 0.0
        hits: list[tuple[float, str]] = []
        for term, weight, pattern in patterns:
            count = len(pattern.findall(body))
            in_name = bool(hint and pattern.search(hint))
            if not count and not in_name:
                continue
            contribution = 0.0
            if count:
                contribution += weight * (1.0 + 0.25 * min(count - 1, _HIT_CAP))
            if in_name and count:
                contribution += 0.5 * weight
            if contribution:
                score += contribution
                hits.append((contribution, term))
        if score > best_score + 1e-9 or (
            abs(score - best_score) <= 1e-9 and len(hits) > len(best_hits) and score >= MIN_CONTENT_SCORE
        ):
            best_name, best_score, best_hits = rule.name, score, hits

    if best_name is None or best_score < MIN_CONTENT_SCORE:
        return None, (), 0.0
    best_hits.sort(key=lambda item: (-item[0], item[1]))
    return best_name, tuple(term for _, term in best_hits), best_score


def _fallback_group(path: Path, broad_type: str) -> str:
    ext = file_extension(path)
    return _FALLBACK_OVERRIDES.get(ext, broad_type)


def classify_file(path: Path) -> ContentDecision:
    broad = broad_file_type(path)
    fallback = _fallback_group(path, broad)
    ext = file_extension(path)

    if broad in UNREADABLE_TYPES:
        if broad == "Code & Technical":
            return ContentDecision(fallback, "Code file (grouped by format)", used_fallback=True)
        return ContentDecision(fallback, f"No readable text (grouped as {fallback})", used_fallback=True)

    text = extract_text(path)
    if not text:
        if ext in _FALLBACK_OVERRIDES:
            return ContentDecision(fallback, "Email headers only (grouped by format)", used_fallback=True)
        return ContentDecision(fallback, f"No readable text (grouped as {fallback})", used_fallback=True)

    group, terms, score = classify_text(text, path.stem)
    if group is None:
        return ContentDecision(
            fallback,
            f"Unclear topic (grouped as {fallback})",
            used_fallback=True,
            readable_chars=len(text),
        )
    shown = ", ".join(terms[:3])
    return ContentDecision(
        group=group,
        reason=f"Content: {shown}",
        matched_terms=terms,
        score=score,
        used_fallback=False,
        readable_chars=len(text),
    )
