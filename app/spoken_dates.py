"""Turn a spoken date of birth into a date, in code.

"Pandrah August, unnees sau nabbe" is 15 August 1990. Small LLMs get number words like these
wrong, and a wrong year fails identity checks for the real borrower, so the agent parses the
borrower's own words here first and uses the LLM's reading only when this returns None.

Handles digits (15-08-1990, 15/8/90), English ("Third July, 1998", "March 2nd, 1994",
"nineteen ninety four"), Hinglish in Latin script and Hindi in Devanagari, including
Devanagari digits.
"""
import re
from datetime import date
from difflib import get_close_matches

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "जनवरी": 1, "फरवरी": 2, "फ़रवरी": 2, "मार्च": 3, "अप्रैल": 4, "मई": 5, "जून": 6, "जुलाई": 7,
    "अगस्त": 8, "सितंबर": 9, "सितम्बर": 9, "अक्टूबर": 10, "नवंबर": 11, "नवम्बर": 11,
    "दिसंबर": 12, "दिसम्बर": 12,
}
for _name, _n in list(MONTHS.items()):
    if _name.isascii():
        MONTHS[_name[:3]] = _n
MONTHS["sept"] = 9

EN_UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
            "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
            "nineteen"]
EN_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
           "eighty": 80, "ninety": 90}
EN_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6,
               "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12,
               "thirteenth": 13, "fourteenth": 14, "fifteenth": 15, "sixteenth": 16,
               "seventeenth": 17, "eighteenth": 18, "nineteenth": 19, "twentieth": 20,
               "thirtieth": 30}

# Hindi numbers 1-99 in common Latin spellings, then Devanagari.
HI_LATIN = """ek do teen char paanch chhah saat aath nau das gyarah barah terah chaudah pandrah solah
satrah atharah unnees bees ikkees baees teyees chaubees pachchees chhabbees sattaees atthaees untees
tees ikattees battees taintees chauntees paintees chhattees saintees adtees untaalees chaalees
iktaalees bayaalees taintaalees chauvaalees paintaalees chhiyaalees saintaalees adtaalees unchaas
pachaas ikyaavan baavan tirpan chauvan pachpan chhappan sattaavan atthaavan unsath saath iksath
baasath tirsath chausath painsath chhiyaasath sadsath adsath unhattar sattar ikhattar bahattar
tihattar chauhattar pachhattar chhihattar sathattar athhattar unyaasi assi ikyaasi bayaasi tiraasi
chauraasi pachaasi chhiyaasi sattaasi atthaasi navaasi nabbe ikyaanve baanve tiraanve chauraanve
pachaanve chhiyaanve sattaanve atthaanve ninyaanve""".split()
HI_DEVA = """एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस
बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस
पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस
सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ इकसठ
बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर
छिहत्तर सतहत्तर अठहत्तर उन्यासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी
नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे""".split()
HI_NUM = {w: i + 1 for i, w in enumerate(HI_LATIN)} | {w: i + 1 for i, w in enumerate(HI_DEVA)}
HI_NUM |= {"पांच": 5, "छः": 6, "chhe": 6, "che": 6, "unnis": 19, "unees": 19, "unis": 19,
           "pandra": 15, "athara": 18, "atharah": 18}
HUNDRED = {"sau", "सौ", "hundred"}
THOUSAND = {"hazaar", "hazar", "हज़ार", "हजार", "thousand"}
FILLER = {"and", "of", "the", "aur", "को", "and", "saal", "sun", "san", "सन"}

DEVA_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _tokens(text: str) -> list[str]:
    text = text.translate(DEVA_DIGITS).lower()
    text = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", text)
    return [t for t in re.split(r"[^\w\u0900-\u097f]+", text) if t and t not in FILLER]


def _word_num(tok: str) -> int | None:
    if tok.isdigit():
        return int(tok)
    if tok in EN_ORDINALS:
        return EN_ORDINALS[tok]
    if tok in EN_UNITS:
        return EN_UNITS.index(tok)
    if tok in EN_TENS:
        return EN_TENS[tok]
    if tok in HI_NUM:
        return HI_NUM[tok]
    if tok.isascii() and len(tok) >= 4:
        # spelling variants (athasi ~ atthaasi); same first letter so 'achha' is not 'chhah'
        close = get_close_matches(tok, [w for w in HI_LATIN if w[0] == tok[0]], n=1, cutoff=0.8)
        if close:
            return HI_NUM[close[0]]
    return None


def _month(tok: str) -> int | None:
    if tok in MONTHS:
        return MONTHS[tok]
    if tok.isascii() and len(tok) >= 4:
        close = get_close_matches(tok, [m for m in MONTHS if m.isascii() and len(m) > 3], n=1, cutoff=0.85)
        if close:
            return MONTHS[close[0]]
    return None


def _numbers(tokens: list[str]) -> list[int]:
    """Group number words into numbers: 'nineteen ninety four' -> 19, 94;
    'unnees sau nabbe' -> 1990; 'two thousand one' -> 2001."""
    out: list[int] = []
    i = 0
    while i < len(tokens):
        n = _word_num(tokens[i])
        if n is None:
            i += 1
            continue
        i += 1
        if i < len(tokens) and tokens[i] in HUNDRED:          # unnees sau nabbe
            i += 1
            rest = _word_num(tokens[i]) if i < len(tokens) else None
            if rest is not None and rest < 100:
                i += 1
            out.append(n * 100 + (rest or 0))
            continue
        if i < len(tokens) and tokens[i] in THOUSAND:         # two thousand one
            i += 1
            rest = _word_num(tokens[i]) if i < len(tokens) else None
            if rest is not None and rest < 100:
                i += 1
            out.append(n * 1000 + (rest or 0))
            continue
        if n in EN_TENS.values() and i < len(tokens):          # ninety four
            unit = _word_num(tokens[i])
            if unit is not None and 0 < unit < 10 and tokens[i] in EN_UNITS:
                out.append(n + unit)
                i += 1
                continue
        out.append(n)
    return out


def _year(parts: list[int]) -> int | None:
    if not parts:
        return None
    if len(parts) >= 2 and parts[0] in (19, 20) and parts[1] < 100:   # nineteen ninety four
        return parts[0] * 100 + parts[1]
    y = parts[0]
    if 1900 <= y <= 2099:
        return y
    if y < 100:                                                        # '98 -> 1998
        return 1900 + y if y > 30 else 2000 + y
    return None


def parse_spoken_date(text: str) -> date | None:
    t = text.translate(DEVA_DIGITS)
    m = re.search(r"\b(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{2}|\d{4})\b", t)   # 15-08-1990, day first
    if m:
        d, mo, y = (int(x) for x in m.groups())
        y = _year([y])
        try:
            return date(y, mo, d) if y else None
        except ValueError:
            return None

    tokens = _tokens(text)
    month_at = next((i for i, tok in enumerate(tokens) if _month(tok)), None)
    if month_at is None:
        return None
    month = _month(tokens[month_at])
    before, after = _numbers(tokens[:month_at]), _numbers(tokens[month_at + 1:])
    if before:                         # 15 August 1990 / pandrah August unnees sau nabbe
        day, year = before[-1], _year(after)
    elif after:                        # August 15, 1990 / March 2nd 1994
        day, year = after[0], _year(after[1:])
    else:
        return None
    if not year or not 1 <= day <= 31:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


# ---- callback times -----------------------------------------------------------------------
PART_OF_DAY = {  # word -> (default am/pm, add 12 when hour < 12)
    "subah": False, "savere": False, "morning": False, "सुबह": False,
    "dopahar": True, "dopehar": True, "afternoon": True, "दोपहर": True,
    "shaam": True, "sham": True, "evening": True, "शाम": True,
    "raat": True, "night": True, "रात": True,
}
DAY_WORDS = {"aaj": 0, "today": 0, "आज": 0, "abhi": 0, "kal": 1, "tomorrow": 1, "कल": 1,
             "parso": 2, "parson": 2, "परसों": 2}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
HALF = {"saade": 30, "sadhe": 30, "साढ़े": 30, "साढे": 30}
QUARTER = {"sava": 15, "savaa": 15, "सवा": 15}


def parse_spoken_time(text: str, now: "datetime") -> "datetime | None":
    """'Kal subah 11 baje' -> tomorrow 11:00; 'shaam saade saat' -> today 19:30; '7:30 pm';
    'रात 9 बजे' -> 21:00. A bare hour with no am/pm word is read inside the 08:00-19:00 window
    ('6 baje' -> 18:00). Returns None when no clock time is said."""
    from datetime import datetime, timedelta  # noqa: F401  (kept local: dates module stays light)

    t = text.translate(DEVA_DIGITS).lower()
    tokens = [x for x in re.split(r"[^\w\u0900-\u097f:]+", t) if x]
    hour = minute = None
    pm = None
    m = re.search(r"\b(\d{1,2})(?::|\.)(\d{2})\s*(am|pm|a\.m|p\.m)?", t) or re.search(r"\b(\d{1,2})\s*(am|pm)\b", t)
    if m:
        hour = int(m.group(1))
        if m.re.groups == 3:
            minute = int(m.group(2))
            ap = m.group(3)
        else:
            minute, ap = 0, m.group(2)
        if ap:
            pm = ap.startswith("p")
    else:
        baje = [i for i, tok in enumerate(tokens) if tok in ("baje", "बजे", "oclock")]
        order = [i - 1 for i in baje if i > 0] + list(range(len(tokens)))   # the word before 'baje' first
        for i in order:
            tok = tokens[i]
            n = _word_num(tok) if tok not in HALF and tok not in QUARTER else None
            if n is not None and 1 <= n <= 12:
                nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
                prev = tokens[i - 1] if i else ""
                if nxt in ("baje", "बजे", "o", "oclock") or prev in HALF or prev in QUARTER or \
                        any(p in tokens for p in PART_OF_DAY):
                    hour, minute = n, HALF.get(prev, QUARTER.get(prev, 0))
                    break
    if hour is None or hour > 23:
        return None
    part = next((PART_OF_DAY[p] for p in tokens if p in PART_OF_DAY), None)
    if pm is None and part is not None:
        pm = part
    if pm is True and hour < 12:
        hour += 12
    elif pm is None and hour < 8:          # bare '6 baje' in a calling context means 6 pm
        hour += 12

    day = next((DAY_WORDS[x] for x in tokens if x in DAY_WORDS), None)
    base = now.date()
    if day is not None:
        base = base + timedelta(days=day)
    else:
        wd = next((WEEKDAYS.index(x) for x in tokens if x in WEEKDAYS), None)
        if wd is not None:
            base = base + timedelta(days=(wd - base.weekday()) % 7 or 7)
    at = datetime(base.year, base.month, base.day, hour, minute or 0, tzinfo=now.tzinfo)
    if day is None and at <= now:          # a time already gone today means tomorrow
        at += timedelta(days=1)
    return at
