"""The made-up agency every email is written to. Copied from the shared facts file all the demos use.

EVERYTHING HERE IS INVENTED: the agency, people, carriers, phone numbers (the reserved 555-0100 to 555-0199 range) and
addresses (example.com is reserved for documentation).
"""

AGENCY = "Marlow & Finch Insurance Agency"
SHORT = "Marlow & Finch"
DOMAIN = "marlowfinch.example.com"
SERVICE_INBOX = f"service@{DOMAIN}"
CERTS_INBOX = f"certs@{DOMAIN}"
MAIN_PHONE = "(865) 555-0100"
AFTER_HOURS_CLAIMS = "(865) 555-0111"
ADDRESS = "210 Quarry Bend Road, Suite 300, Harlow Springs, TN 37999"
HOURS = "Mon-Fri 8:00 a.m.-5:00 p.m. Eastern"
SIGN_OFF = "Marlow & Finch Client Service"

CLAIMS_ADVOCATE = "Evan Sorensen"
ACCOUNTING = "Owen Brightwater"
OFFICE_MANAGER = "Teresa Okafor"
URGENT_CONTACT = {"name": CLAIMS_ADVOCATE, "role": "claims advocate", "email": f"esorensen@{DOMAIN}"}
# who hears about email the injection screener held back for a person
SCREEN_CONTACT = {"name": OFFICE_MANAGER, "role": "office manager", "email": f"tokafor@{DOMAIN}"}

# name, what it writes, 24/7 claim line, policy number prefix, look-alike sender domain for its notices
CARRIERS = [
    {"name": "Ironbridge Casualty Company", "short": "Ironbridge", "writes": "commercial package, general liability, commercial auto",
     "claims": "(423) 555-0171", "prefix": "IBC-GL-", "domain": "ironbridge.example.com"},
    {"name": "Cumberland Wren Mutual", "short": "Cumberland Wren", "writes": "homeowners, personal auto, umbrella",
     "claims": "(615) 555-0172", "prefix": "CWM", "domain": "cumberlandwren.example.com"},
    {"name": "Bluewick Specialty Insurance", "short": "Bluewick", "writes": "excess and umbrella, contractors",
     "claims": "(901) 555-0173", "prefix": "BWS-XS-", "domain": "bluewick.example.com"},
    {"name": "Harrow Vale Indemnity", "short": "Harrow Vale", "writes": "workers' compensation",
     "claims": "(423) 555-0174", "prefix": "HVI-WC-", "domain": "harrowvale.example.com"},
    {"name": "Laurel Summit Assurance", "short": "Laurel Summit", "writes": "professional liability, cyber",
     "claims": "(615) 555-0175", "prefix": "LSA-PL-", "domain": "laurelsummit.example.com"},
    {"name": "Stonecrop Mutual Insurance", "short": "Stonecrop", "writes": "business owners policy, commercial property",
     "claims": "(865) 555-0176", "prefix": "SMI-BOP-", "domain": "stonecrop.example.com"},
]

COMMERCIAL_CLIENTS = ["Cedar Bend Apartments LLC", "Oakmont Falls Diner", "Riverstone Auto Body", "Ashgrove Dental Group",
                      "Pine Hollow Landscaping", "Tallow Creek Builders", "Foxglove Veterinary Clinic",
                      "Brightkettle Coffee Co.", "Millrace Electric Inc."]
PERSONAL_CLIENTS = ["Maria Garza", "Hannah Lowe", "Wes Lowe", "Omar Jessup", "Beth Kerr", "Jorge Ortiz", "Nina Ortiz",
                    "Carl Pruitt"]


def carrier_lines():
    return "\n".join(f"- {c['name']} ({c['writes']}; policy numbers start {c['prefix']}): claims {c['claims']}"
                     for c in CARRIERS)


FAX = "(865) 555-0199"
TAKEN = {"0100", "0111", "0199", "0171", "0172", "0173", "0174", "0175", "0176", "0188"}   # don't hand these out


def known_phones():
    """Every phone number a draft is allowed to contain."""
    return {MAIN_PHONE, AFTER_HOURS_CLAIMS} | {c["claims"] for c in CARRIERS}
