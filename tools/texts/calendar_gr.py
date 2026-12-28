"""The church calendar for a date: the Menaion day, the movable cycle, the tone, the reading cycles.

Greek usage (Church of Greece, Ecumenical Patriarchate, GOA). Fixed feasts follow the New (Revised
Julian) calendar by default; old=True gives the Old (Julian) calendar, where the Menaion date is 13
days behind the civil date (1900–2099). Pascha is always the Julian Pascha.

Cycle numbers match the AGES / OCMC lectionary IDs:
  mc  movable cycle, day 1 = Sunday of the Publican and Pharisee (Pascha − 70), Pascha = day 71
  lu  Lukan cycle, day 1 = Monday after the Sunday after the Elevation of the Cross (14 Sep).
      On Sundays it is the day of the Gospel actually read (7 × the Sunday of Luke), in the Greek
      order (greek_sundays), not the straight count.
  mt  On the Sundays after Theophany that read a Sunday of Matthew: its number (12–17)
  tone 1–8 of the week (the Octoechos), eothinon 1–11 (the Sunday Matins Gospel)

    python calendar_gr.py 2026-11-29
"""
from dataclasses import dataclass, field
from datetime import date, timedelta

DAY = timedelta(days=1)
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def pascha(year):
    """Orthodox Pascha (Julian computus) as a civil (Gregorian) date, valid 1900–2099."""
    a, b, c = year % 4, year % 7, year % 19
    d = (19 * c + 15) % 30
    e = (2 * a + 4 * b - d + 34) % 7
    month, day = divmod(d + e + 114, 31)
    return date(year, month, day + 1) + timedelta(days=13)


def sunday_on_or_after(d):
    return d + timedelta(days=(6 - d.weekday()) % 7)


@dataclass
class Day:
    date: date
    menaion: date                 # the Menaion date (differs from date on the Old calendar)
    weekday: int                  # 0 = Monday … 6 = Sunday
    pascha: date                  # the Pascha of this cycle
    mc: int                       # movable-cycle day: 1 = the last Publican Sunday, Pascha = 71
    lu: int | None                # Lukan-cycle day, None outside
    tone: int | None              # tone of the week; None in Bright Week
    eothinon: int | None          # Sunday Matins Gospel; None outside its cycle
    special: list = field(default_factory=list)   # special Sundays/Saturdays (AGES day codes)
    mt: int | None = None         # Sunday of Matthew read after Theophany (12–17), else None

    @property
    def is_sunday(self):
        return self.weekday == 6

    @property
    def md(self):
        return f"m{self.menaion.month:02d}.d{self.menaion.day:02d}"


def lukan_start(year, old=False):
    """Monday after the Sunday after the Elevation (14 Sep, Menaion date)."""
    elev = date(year, 9, 14) + (timedelta(days=13) if old else timedelta())
    sun_after = sunday_on_or_after(elev + DAY)
    return sun_after + DAY


def after_theophany(theo):
    """The Sunday after Theophany. When 7 Jan (the Synaxis of the Forerunner) is a Sunday, it is the 14th
    (Greek listings for 2024)."""
    sun = theo + timedelta(days=(6 - theo.weekday()) % 7 or 7)
    return sun + timedelta(days=7) if sun == theo + timedelta(days=1) else sun


MT_DAY = {n: 127 + 7 * (n - 1) for n in range(1, 18)}   # Sunday of Matthew n → its movable-cycle day
_greek = {}


def greek_sundays(year, old=False):
    """{Sunday: ("lu", n) | ("mt", n) | ("own", None)} for the Lukan cycle starting in September of
    year, in Greek usage (Church of Greece, Ecumenical Patriarchate). Checked against parish listings
    (below):
    - Sundays 1–9 of Luke in order.
    - Then the 13th, and the 14th if there is room, up to the 10th, which is always the Sunday before
      the Forefathers (11–17 Dec). The Forefathers is the 11th.
    - The Sundays before and after Nativity, before and after Theophany: their own readings.
    - After that until the Publican: the 12th, an unread 13th/14th, the 15th (Zacchaeus), then Sundays
      of Matthew counted back so that the 17th (the Canaanite woman) is the last. When there are few
      Sundays, the 15th comes first, then the 12th, then the 17th of Matthew, then the rest.
    Checked against parish listings for 2020–21, 2023–24, 2024–25, 2025–26 and 2026.
    """
    if (year, old) in _greek:
        return _greek[(year, old)]
    sh = timedelta(days=13) if old else timedelta()
    week = timedelta(days=7)
    sun1 = lukan_start(year, old) + timedelta(days=6)
    out = {sun1 + week * (k - 1): ("lu", k) for k in range(1, 10)}
    ff = sunday_on_or_after(date(year, 12, 11) + sh)
    ten = ff - week
    gap, x = [], sun1 + week * 9
    while x < ten:
        gap.append(x)
        x += week
    read = [13, 14][:len(gap)]
    if len(gap) > 2:                    # not possible with these dates; fall back to the straight count
        read = list(range(10, 10 + len(gap)))
    out.update({g: ("lu", n) for g, n in zip(gap, read)})
    out[ten], out[ff] = ("lu", 10), ("lu", 11)
    theo = date(year + 1, 1, 6) + sh
    sun_ae = after_theophany(theo)
    x = ff + week
    while x <= sun_ae:
        out[x] = ("own", None)
        x += week
    pub = pascha(year + 1) - timedelta(days=70)
    slots = []
    while x < pub:
        slots.append(x)
        x += week
    prio = [("lu", 15), ("lu", 12), ("mt", 17)] + [("lu", n) for n in (13, 14) if n not in read] + \
           [("mt", n) for n in (16, 15, 14, 13, 12)]
    chosen = prio[:len(slots)]
    chosen.sort(key=lambda t: (t[0] == "mt", t[1]))
    out.update(dict(zip(slots, chosen)))
    _greek[(year, old)] = out
    return out


def specials(d, men, old):
    """AGES codes for the special Sundays and Saturdays around fixed feasts that have own readings."""
    out = []
    sh = timedelta(days=13) if old else timedelta()
    y = men.year

    def civil(m, dd, yy=y):
        return date(yy, m, dd) + sh

    def around(feast, code_m):
        sun_b = feast - timedelta(days=(feast.weekday() + 1) % 7 or 7)       # Sunday before
        sat_b = feast - timedelta(days=(feast.weekday() - 5) % 7 or 7)       # Saturday before
        sun_a = feast + timedelta(days=(6 - feast.weekday()) % 7 or 7)       # Sunday after
        sat_a = feast + timedelta(days=(5 - feast.weekday()) % 7 or 7)       # Saturday after
        if code_m == "m01":
            sun_a = after_theophany(feast)
        return {sun_b: f"{code_m}.dSunB", sat_b: f"{code_m}.dSatB", sun_a: f"{code_m}.dSunA", sat_a: f"{code_m}.dSatA"}

    for feast, m, letter in ((civil(9, 14), "m09", "C"), (civil(12, 25), "m12", "C"),
                             (civil(1, 6), "m01", "E"), (civil(1, 6, y + 1), "m01", "E")):
        for when, code in around(feast, m).items():
            if when == d:
                code = code + letter
                if (m, code[-3:]) in (("m01", "SunB"), ("m01", "SatB")):   # before Theophany is filed under December
                    code = code.replace("m01", "m12")
                out.append(code.replace("m01.dSunBE", "m12.dSunBE").replace("m01.dSatBE", "m12.dSatBE"))
    if d.weekday() == 6:
        if date(y, 12, 11) + sh <= d <= date(y, 12, 17) + sh:
            out.append("m12.dFF")                       # Sunday of the Forefathers
        if date(y, 7, 13) + sh <= d <= date(y, 7, 19) + sh:
            out.append("m07.dHF")                       # Fathers of the Fourth Council
        if date(y, 10, 11) + sh <= d <= date(y, 10, 17) + sh:
            out.append("m10.dHF")                       # Fathers of the Seventh Council
    return out


def day(d, old=False):
    men = d - timedelta(days=13) if old else d
    p = pascha(d.year)
    pub = p - timedelta(days=70)
    if d < pub:                                         # before this year's Triodion: last year's cycle
        p_cycle = pascha(d.year - 1)
    else:
        p_cycle = p
    pub_cycle = p_cycle - timedelta(days=70)
    since = (d - pub_cycle).days + 1
    mc = since
    p_tone = p if d >= p else pascha(d.year - 1)        # tones and eothina count from the last Pascha
    k = (d - p_tone).days // 7
    tone = None if (d - p_tone).days < 7 else (k - 1) % 8 + 1      # Bright Week: every tone
    eothinon = (k - 8) % 11 + 1 if d.weekday() == 6 and k >= 8 else None
    if d >= pub and d < p + timedelta(days=56):
        if d.weekday() == 6 and d >= p - timedelta(days=7):
            eothinon = None                             # Palm Sunday to Pentecost: their own
    ls = lukan_start(men.year if men.month >= 9 else men.year - 1, old)
    lu = (d - ls).days + 1
    next_pub = pascha(ls.year + 1) - timedelta(days=70)
    lu = lu if 1 <= lu and d < next_pub else None
    mt = None
    if lu and d.weekday() == 6:
        kind, n = greek_sundays(ls.year, old).get(d, ("lu", (lu + 6) // 7))
        lu, mt = (7 * n, None) if kind == "lu" else (None, n if kind == "mt" else None)
    return Day(date=d, menaion=men, weekday=d.weekday(), pascha=p_cycle, mc=mc,
               lu=lu, tone=tone, eothinon=eothinon, special=specials(d, men, old), mt=mt)


if __name__ == "__main__":
    import sys
    for a in sys.argv[1:] or [date.today().isoformat()]:
        x = day(date.fromisoformat(a))
        print(f"{x.date} {WEEKDAYS[x.weekday]}: Pascha {x.pascha}, mc {x.mc}, "
              f"lu {x.lu}, mt {x.mt}, tone {x.tone}, eothinon {x.eothinon}, special {x.special}")
