"""Checked Perth and WA help for health and trouble at home.

Every number and link here was checked on the service's own site on 29 Dec 2026
(healthdirect, HealthyWA, WA Government Crisis Care, 1800RESPECT, WA Mental Health
Commission). Sexual harm lines checked 30 Dec 2026 (KEMH SARC, Magenta, SAMSN via Blue Knot, Blue Knot,
Safe Support Foundation). The AI never makes up places or numbers: it only points to this card.
"""
import re

NAME = "localhelp"
TITLE = "Perth and WA help"
DESCRIPTION = "Checked Perth/WA numbers and links for doctors, hospitals, mental health crisis and trouble at home."

EMERGENCY = {"name": "Emergency: police, fire, ambulance", "number": "000",
             "note": "If someone is hurt or in danger right now"}

HEALTH = re.compile(
    r"hospital|doctor|\bgps?\b|medical|\bsick\b|unwell|injur|urgent care|emergency department|\bnurse|fever|"
    r"clinic|ambulance|chest pain|broken (arm|leg|bone)|bleeding", re.I)
HOME = re.compile(
    r"(bad|tough|hard|rough|trouble|problems?|scary|scared|afraid|wrong|fighting|yelling)\b.{0,25}\bat home|"
    r"(don'?t|do not|never) feel safe|unsafe|not safe|domestic|family violence|abus|hits? me|hurt(s|ing)? me|"
    r"homeless|nowhere to (live|stay|sleep|go)|kicked (me )?out|evict|scared (at|of going) home|"
    r"fight(s|ing)? at home|violen", re.I)
SEXUAL = re.compile(
    r"sexual(ly)? (assault|abuse|harass|violence|harm)|\brap(e|ed)\b|molest|groom(ed|ing) me\b|stealth(ing|ed)|"
    r"consent (was )?(broken|ignored)|didn'?t consent|forced me|assaulted|white rose|safe support", re.I)
MIND = re.compile(r"mental health (crisis|emergency)|psych(iatric|osis)|breakdown|mental health help", re.I)

HEALTH_LINES = [
    EMERGENCY,
    {"name": "healthdirect nurse line", "number": "1800 022 222",
     "note": "Free health advice from a registered nurse, 24/7"},
    {"name": "GP urgent care clinics in WA", "url": "https://www.healthdirect.gov.au/urgent-care",
     "note": "For urgent but not life-threatening care"},
    {"name": "Perth emergency departments", "url": "https://www.healthywa.wa.gov.au/Articles/A_E/Emergency-and-crisis-services",
     "note": "HealthyWA list of Perth hospitals with 24-hour emergency"},
]
HOME_LINES = [
    EMERGENCY,
    {"name": "Crisis Care (WA)", "number": "1800 199 008",
     "note": "Free call for family violence, homelessness or a crisis at home"},
    {"name": "1800RESPECT", "number": "1800 737 732",
     "note": "Domestic, family or sexual violence support, 24/7"},
    {"name": "Kids Helpline", "number": "1800 55 1800", "note": "Ages 5 to 25, 24/7"},
]
MIND_LINES = [
    EMERGENCY,
    {"name": "Mental Health Emergency Response Line", "number": "1300 555 788",
     "note": "Perth metro mental health crisis, 24/7"},
    {"name": "MHERL Peel", "number": "1800 676 822", "note": "Peel area mental health crisis, 24/7"},
    {"name": "Lifeline", "number": "13 11 14", "note": "Talk to someone any time, 24/7"},
]


SEXUAL_LINES = [
    EMERGENCY,
    {"name": "SARC 24-hour crisis line (Perth and Peel)", "number": "(08) 6458 1828",
     "note": "Free medical, forensic and counselling help for ages 13+. Not connected to police: you choose."},
    {"name": "SARC free call from landlines", "number": "1800 199 888", "note": "Country WA and landlines"},
    {"name": "1800RESPECT", "number": "1800 737 732", "note": "Sexual, domestic or family violence support, 24/7"},
    {"name": "Safe Support Foundation", "url": "https://safesupportfoundation.org",
     "note": "Free, discreet white rose web app with quick exit, incl. support for sex workers"},
    {"name": "Magenta (WA sex worker peer support)", "number": "(08) 9328 1387",
     "note": "Northbridge, Mon to Fri 9:30am to 5pm"},
    {"name": "SAMSN (Survivors and Mates)", "number": "1800 472 676",
     "note": "Peer support for male survivors of child sexual abuse, weekdays"},
    {"name": "Blue Knot Helpline", "number": "1300 657 380",
     "note": "Adult survivors of childhood trauma, 9am to 5pm eastern time, 7 days"},
]


def match(question):
    if SEXUAL.search(question):
        return {"title": "You are not alone, and the choice stays with you:", "lines": SEXUAL_LINES}
    if HOME.search(question):
        return {"title": "You deserve to be safe. Free, confidential help:", "lines": HOME_LINES}
    if MIND.search(question):
        return {"title": "Help is there right now, any time:", "lines": MIND_LINES}
    if HEALTH.search(question):
        return {"title": "Getting care in Perth and WA:", "lines": HEALTH_LINES}
    return None


def run(question, terms):
    return match(question)
