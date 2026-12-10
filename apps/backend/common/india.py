"""India-specific identifiers: GST state codes, GSTIN, FSSAI licence, PIN code.

Build plan §7 edge case S8: a GSTIN must match the official pattern, and its first two
digits are the state code of the place it is registered in. We check the pattern and
the state; we don't verify the checksum digit or call the GST portal.
"""

from __future__ import annotations

import re

# GST state / union territory codes (the first two digits of a GSTIN).
STATE_CODES: dict[str, str] = {
    "01": "Jammu and Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman and Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
}
STATE_CHOICES = [(code, f"{code} - {name}") for code, name in STATE_CODES.items()]

GSTIN_PATTERN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
FSSAI_PATTERN = re.compile(r"^\d{14}$")
PINCODE_PATTERN = re.compile(r"^[1-9]\d{5}$")
HSN_SAC_PATTERN = re.compile(r"^\d{4,8}$")


def normalize_gstin(value: str) -> str:
    return (value or "").strip().upper()


def gstin_errors(gstin: str, state_code: str) -> list[str]:
    """Why ``gstin`` is not acceptable for ``state_code`` (empty list = fine)."""
    if not GSTIN_PATTERN.match(gstin):
        return ["Enter a valid 15-character GSTIN, e.g. 23ABCDE1234F1Z5."]
    if state_code and gstin[:2] != state_code:
        name = STATE_CODES.get(state_code, state_code)
        return [f"A GSTIN for {name} starts with {state_code}; this one starts with {gstin[:2]}."]
    return []
