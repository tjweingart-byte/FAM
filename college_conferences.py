"""Every Division I college side, by its conference (the owner, 12.14.26:
"It doesn't seem like we have every college sports team within the app right
now. For all college sports, it should be broken down by conference when you
are looking through any sport. For example, San Diego State is not in the
app right now").

`power_conferences` holds only the SEC, Big Ten, Big 12 and ACC, because it
decides which college games Explore's Sports rail offers to anybody - it
stays the gate. This module is the **directory**: what the picker lists
under College Football and College Basketball, grouped by conference, and
what the team search finds and filters by. The power four's schools are read
from `power_conferences`, never copied, so the two cannot disagree.

Membership is the 2026-27 season's (after the July 1, 2026 moves: the Pac-12
rebuilt, the WAC renamed the UAC, the MAAC the Metro Conference). Football
and basketball differ - Notre Dame is an FBS independent in football and in
the ACC for basketball, Gonzaga plays no football, Northern Illinois plays
football in the Mountain West and basketball in the Horizon - so each sport
has its own table. Women's basketball uses the basketball table. Division I
football is FBS and FCS. Update the tables when a conference changes.

No network, no model: read in memory only.
"""
from __future__ import annotations

import functools
import re
import unicodedata

import power_conferences as _power

#: school as shown -> (nickname, other names the school goes by). The power
#: four's schools are added from `power_conferences` below.
_SCHOOLS: dict = {}


def _s(school: str, nickname: str, *aliases: str) -> str:
    _SCHOOLS[school] = (nickname, aliases)
    return school


# --- the schools outside the power four ------------------------------------
# Big East
BUTLER = _s("Butler", "Bulldogs")
_s("UConn", "Huskies", "Connecticut")
_s("Creighton", "Bluejays")
_s("DePaul", "Blue Demons")
GEORGETOWN = _s("Georgetown", "Hoyas")
_s("Marquette", "Golden Eagles")
_s("Providence", "Friars")
_s("St. John's", "Red Storm", "St Johns", "Saint John's", "St. John's (NY)")
_s("Seton Hall", "Pirates")
VILLANOVA = _s("Villanova", "Wildcats")
_s("Xavier", "Musketeers")
# Pac-12
_s("Boise State", "Broncos")
_s("Colorado State", "Rams")
_s("Fresno State", "Bulldogs")
_s("Gonzaga", "Bulldogs")
_s("Oregon State", "Beavers")
_s("San Diego State", "Aztecs", "SDSU")
_s("Texas State", "Bobcats")
_s("Utah State", "Aggies")
_s("Washington State", "Cougars", "Wazzu")
# Mountain West
_s("Air Force", "Falcons")
_s("Grand Canyon", "Antelopes", "GCU", "Grand Canyon Lopes")
_s("Hawaii", "Rainbow Warriors", "Hawai'i", "Hawaii Warriors")
_s("Nevada", "Wolf Pack")
_s("New Mexico", "Lobos")
_s("San Jose State", "Spartans", "San José State", "SJSU")
_s("UNLV", "Rebels", "Nevada-Las Vegas")
_s("UTEP", "Miners", "Texas-El Paso")
_s("Wyoming", "Cowboys")
UC_DAVIS = _s("UC Davis", "Aggies", "California-Davis")
NIU = _s("Northern Illinois", "Huskies", "NIU")
NDSU = _s("North Dakota State", "Bison", "NDSU")
# American
ARMY = _s("Army", "Black Knights", "Army West Point")
_s("Charlotte", "49ers")
_s("East Carolina", "Pirates", "ECU")
_s("Florida Atlantic", "Owls", "FAU")
_s("Memphis", "Tigers")
NAVY = _s("Navy", "Midshipmen")
_s("North Texas", "Mean Green")
_s("Rice", "Owls")
_s("South Florida", "Bulls", "USF")
_s("Temple", "Owls")
_s("Tulane", "Green Wave")
_s("Tulsa", "Golden Hurricane")
_s("UAB", "Blazers")
_s("UTSA", "Roadrunners", "UT San Antonio", "Texas-San Antonio")
_s("Wichita State", "Shockers")
# Conference USA
_s("Delaware", "Blue Hens")
_s("FIU", "Panthers", "Florida International")
_s("Jacksonville State", "Gamecocks")
_s("Kennesaw State", "Owls")
_s("Liberty", "Flames")
_s("Middle Tennessee", "Blue Raiders", "MTSU", "Middle Tennessee State")
_s("Missouri State", "Bears")
_s("New Mexico State", "Aggies")
_s("Sam Houston", "Bearkats", "Sam Houston State")
_s("Western Kentucky", "Hilltoppers", "WKU")
# Sun Belt
_s("App State", "Mountaineers", "Appalachian State")
_s("Arkansas State", "Red Wolves")
_s("Coastal Carolina", "Chanticleers")
_s("Georgia Southern", "Eagles")
_s("Georgia State", "Panthers")
_s("James Madison", "Dukes", "JMU")
_s("Louisiana", "Ragin' Cajuns", "Louisiana-Lafayette", "UL Lafayette")
_s("Louisiana Tech", "Bulldogs")
_s("Marshall", "Thundering Herd")
_s("Old Dominion", "Monarchs")
_s("South Alabama", "Jaguars")
_s("Southern Miss", "Golden Eagles", "Southern Mississippi")
_s("Troy", "Trojans")
_s("UL Monroe", "Warhawks", "Louisiana-Monroe", "ULM")
# MAC
_s("Akron", "Zips")
_s("Ball State", "Cardinals")
_s("Bowling Green", "Falcons")
_s("Buffalo", "Bulls")
_s("Central Michigan", "Chippewas")
_s("Eastern Michigan", "Eagles")
_s("Kent State", "Golden Flashes")
_s("Miami (OH)", "RedHawks", "Miami Ohio", "Miami (Ohio)", "Miami OH")
_s("Ohio", "Bobcats")
_s("Toledo", "Rockets")
_s("Western Michigan", "Broncos")
_s("UMass", "Minutemen", "Massachusetts")
SAC_STATE = _s("Sacramento State", "Hornets", "Sacramento St", "Sac State")
# Atlantic 10
DAVIDSON = _s("Davidson", "Wildcats")
DAYTON = _s("Dayton", "Flyers")
DUQUESNE = _s("Duquesne", "Dukes")
FORDHAM = _s("Fordham", "Rams")
_s("George Mason", "Patriots")
_s("George Washington", "Revolutionaries", "GW")
_s("La Salle", "Explorers")
_s("Loyola Chicago", "Ramblers", "Loyola (IL)", "Loyola-Chicago")
RHODE_ISLAND = _s("Rhode Island", "Rams", "URI")
_s("Richmond", "Spiders")
_s("St. Bonaventure", "Bonnies", "St Bonaventure")
_s("Saint Joseph's", "Hawks", "St. Joseph's")
_s("Saint Louis", "Billikens", "SLU")
_s("VCU", "Rams", "Virginia Commonwealth")
# West Coast
_s("Denver", "Pioneers")
_s("Loyola Marymount", "Lions", "LMU")
_s("Pacific", "Tigers")
_s("Pepperdine", "Waves")
_s("Portland", "Pilots")
_s("Saint Mary's", "Gaels", "St. Mary's", "Saint Mary's (CA)")
SAN_DIEGO = _s("San Diego", "Toreros")
_s("San Francisco", "Dons")
_s("Santa Clara", "Broncos")
_s("Seattle U", "Redhawks", "Seattle")
# Missouri Valley
_s("Belmont", "Bruins")
_s("Bradley", "Braves")
DRAKE = _s("Drake", "Bulldogs")
_s("Evansville", "Purple Aces")
ILLINOIS_STATE = _s("Illinois State", "Redbirds")
INDIANA_STATE = _s("Indiana State", "Sycamores")
MURRAY_STATE = _s("Murray State", "Racers")
NORTHERN_IOWA = _s("Northern Iowa", "Panthers", "UNI")
SOUTHERN_ILLINOIS = _s("Southern Illinois", "Salukis")
_s("UIC", "Flames", "Illinois-Chicago")
VALPARAISO = _s("Valparaiso", "Beacons", "Valpo")
# Horizon
_s("Cleveland State", "Vikings")
_s("Detroit Mercy", "Titans")
_s("Green Bay", "Phoenix")
_s("IU Indy", "Jaguars", "IU Indianapolis", "IUPUI")
_s("Milwaukee", "Panthers")
_s("Northern Kentucky", "Norse")
_s("Oakland", "Golden Grizzlies")
_s("Purdue Fort Wayne", "Mastodons")
ROBERT_MORRIS = _s("Robert Morris", "Colonials")
_s("Wright State", "Raiders")
YOUNGSTOWN_STATE = _s("Youngstown State", "Penguins")
# Summit
_s("Kansas City", "Roos", "UMKC")
NORTH_DAKOTA = _s("North Dakota", "Fighting Hawks")
_s("Omaha", "Mavericks", "Nebraska Omaha")
_s("Oral Roberts", "Golden Eagles")
SOUTH_DAKOTA = _s("South Dakota", "Coyotes")
SOUTH_DAKOTA_STATE = _s("South Dakota State", "Jackrabbits")
ST_THOMAS = _s("St. Thomas", "Tommies", "St. Thomas (MN)", "St Thomas")
# United Athletic Conference (the WAC until July 2026)
ACU = _s("Abilene Christian", "Wildcats")
TARLETON = _s("Tarleton State", "Texans")
_s("UT Arlington", "Mavericks", "UTA", "Texas-Arlington")
AUSTIN_PEAY = _s("Austin Peay", "Governors")
CENTRAL_ARKANSAS = _s("Central Arkansas", "Bears")
EKU = _s("Eastern Kentucky", "Colonels")
NORTH_ALABAMA = _s("North Alabama", "Lions")
WEST_GEORGIA = _s("West Georgia", "Wolves")
_s("Little Rock", "Trojans", "Arkansas-Little Rock", "UALR")
# ASUN
_s("Bellarmine", "Knights")
_s("Florida Gulf Coast", "Eagles", "FGCU")
_s("Jacksonville", "Dolphins")
_s("Lipscomb", "Bisons")
_s("North Florida", "Ospreys", "UNF")
_s("Queens", "Royals")
STETSON = _s("Stetson", "Hatters")
WEST_FLORIDA = _s("West Florida", "Argonauts", "UWF")
# Big Sky
EWU = _s("Eastern Washington", "Eagles")
IDAHO = _s("Idaho", "Vandals")
IDAHO_STATE = _s("Idaho State", "Bengals")
MONTANA = _s("Montana", "Grizzlies")
MONTANA_STATE = _s("Montana State", "Bobcats")
NAU = _s("Northern Arizona", "Lumberjacks")
UNCO = _s("Northern Colorado", "Bears")
PORTLAND_STATE = _s("Portland State", "Vikings")
SUU = _s("Southern Utah", "Thunderbirds")
UTAH_TECH = _s("Utah Tech", "Trailblazers")
WEBER_STATE = _s("Weber State", "Wildcats")
# Big South
CHARLESTON_SOUTHERN = _s("Charleston Southern", "Buccaneers")
GARDNER_WEBB = _s("Gardner-Webb", "Runnin' Bulldogs", "Gardner Webb")
_s("High Point", "Panthers")
_s("Longwood", "Lancers")
PRESBYTERIAN = _s("Presbyterian", "Blue Hose")
_s("Radford", "Highlanders")
_s("UNC Asheville", "Bulldogs")
_s("USC Upstate", "Spartans")
_s("Winthrop", "Eagles")
# Big West
CAL_POLY = _s("Cal Poly", "Mustangs")
_s("Cal State Bakersfield", "Roadrunners", "CSU Bakersfield", "CSUB")
_s("Cal State Fullerton", "Titans", "CSU Fullerton")
_s("Cal State Northridge", "Matadors", "CSUN", "CSU Northridge")
_s("Long Beach State", "Beach", "Long Beach St")
_s("UC Irvine", "Anteaters")
_s("UC Riverside", "Highlanders")
_s("UC San Diego", "Tritons", "UCSD")
_s("UC Santa Barbara", "Gauchos", "UCSB")
_s("California Baptist", "Lancers", "Cal Baptist")
_s("Utah Valley", "Wolverines")
# CAA
CAMPBELL = _s("Campbell", "Fighting Camels")
_s("Charleston", "Cougars", "College of Charleston")
_s("Drexel", "Dragons")
ELON = _s("Elon", "Phoenix")
HAMPTON = _s("Hampton", "Pirates")
_s("Hofstra", "Pride")
MONMOUTH = _s("Monmouth", "Hawks")
NC_AT = _s("North Carolina A&T", "Aggies", "NC A&T")
_s("Northeastern", "Huskies")
STONY_BROOK = _s("Stony Brook", "Seawolves")
TOWSON = _s("Towson", "Tigers")
_s("UNC Wilmington", "Seahawks", "UNCW")
WILLIAM_MARY = _s("William & Mary", "Tribe", "William and Mary")
# America East
ALBANY = _s("Albany", "Great Danes", "UAlbany")
_s("Binghamton", "Bearcats")
BRYANT = _s("Bryant", "Bulldogs")
MAINE = _s("Maine", "Black Bears")
_s("NJIT", "Highlanders")
NEW_HAMPSHIRE = _s("New Hampshire", "Wildcats")
_s("UMBC", "Retrievers")
_s("UMass Lowell", "River Hawks")
_s("Vermont", "Catamounts")
# Ivy
IVY = tuple(_s(school, nick, *more) for school, nick, *more in (
    ("Brown", "Bears"), ("Columbia", "Lions"), ("Cornell", "Big Red"),
    ("Dartmouth", "Big Green"), ("Harvard", "Crimson"),
    ("Penn", "Quakers", "Pennsylvania"), ("Princeton", "Tigers"),
    ("Yale", "Bulldogs")))
# Metro (the MAAC until July 2026)
_s("Canisius", "Golden Griffins")
_s("Fairfield", "Stags")
_s("Iona", "Gaels")
_s("Manhattan", "Jaspers")
MARIST = _s("Marist", "Red Foxes")
_s("Merrimack", "Warriors")
_s("Mount St. Mary's", "Mountaineers", "Mount St Mary's")
_s("Niagara", "Purple Eagles")
_s("Quinnipiac", "Bobcats")
_s("Rider", "Broncs")
_s("Sacred Heart", "Pioneers")
_s("Saint Peter's", "Peacocks", "St. Peter's")
_s("Siena", "Saints")
# MEAC
_s("Coppin State", "Eagles")
DELAWARE_STATE = _s("Delaware State", "Hornets")
HOWARD = _s("Howard", "Bison")
_s("Maryland Eastern Shore", "Hawks", "UMES")
MORGAN_STATE = _s("Morgan State", "Bears")
NORFOLK_STATE = _s("Norfolk State", "Spartans")
NCCU = _s("North Carolina Central", "Eagles", "NC Central")
SC_STATE = _s("South Carolina State", "Bulldogs")
# Northeast
CCSU = _s("Central Connecticut", "Blue Devils", "Central Connecticut State")
_s("Chicago State", "Cougars")
_s("Fairleigh Dickinson", "Knights", "FDU")
_s("Le Moyne", "Dolphins")
LIU = _s("LIU", "Sharks", "Long Island University")
MERCYHURST = _s("Mercyhurst", "Lakers")
NEW_HAVEN = _s("New Haven", "Chargers")
# Saint Francis left Division I basketball in 2026 but still plays FCS
# football in the NEC (NCAA FCS standings, Dec. 2026).
SAINT_FRANCIS = _s("Saint Francis", "Red Flash", "Saint Francis (PA)", "St. Francis (PA)",
                   "St. Francis")
STONEHILL = _s("Stonehill", "Skyhawks")
WAGNER = _s("Wagner", "Seahawks")
# Ohio Valley
EIU = _s("Eastern Illinois", "Panthers")
LINDENWOOD = _s("Lindenwood", "Lions")
MOREHEAD_STATE = _s("Morehead State", "Eagles")
_s("SIU Edwardsville", "Cougars", "SIUE")
SEMO = _s("Southeast Missouri State", "Redhawks", "Southeast Missouri", "SEMO")
_s("Southern Indiana", "Screaming Eagles")
TENNESSEE_STATE = _s("Tennessee State", "Tigers")
UT_MARTIN = _s("UT Martin", "Skyhawks", "Tennessee-Martin")
WIU = _s("Western Illinois", "Leathernecks")
# Patriot
_s("American", "Eagles", "American University")
_s("Boston University", "Terriers")
BUCKNELL = _s("Bucknell", "Bison")
COLGATE = _s("Colgate", "Raiders")
HOLY_CROSS = _s("Holy Cross", "Crusaders")
LAFAYETTE = _s("Lafayette", "Leopards")
LEHIGH = _s("Lehigh", "Mountain Hawks")
_s("Loyola Maryland", "Greyhounds", "Loyola (MD)")
# Southern
CHATTANOOGA = _s("Chattanooga", "Mocs")
ETSU = _s("East Tennessee State", "Buccaneers", "ETSU")
FURMAN = _s("Furman", "Paladins")
MERCER = _s("Mercer", "Bears")
SAMFORD = _s("Samford", "Bulldogs")
CITADEL = _s("The Citadel", "Bulldogs", "Citadel")
_s("UNC Greensboro", "Spartans", "UNCG")
VMI = _s("VMI", "Keydets")
WCU = _s("Western Carolina", "Catamounts")
WOFFORD = _s("Wofford", "Terriers")
TENNESSEE_TECH = _s("Tennessee Tech", "Golden Eagles")
# Southland
EAST_TEXAS_AM = _s("East Texas A&M", "Lions")
HCU = _s("Houston Christian", "Huskies")
UIW = _s("Incarnate Word", "Cardinals")
LAMAR = _s("Lamar", "Cardinals")
MCNEESE = _s("McNeese", "Cowboys", "McNeese State")
_s("New Orleans", "Privateers")
NICHOLLS = _s("Nicholls", "Colonels", "Nicholls State")
NW_STATE = _s("Northwestern State", "Demons")
SE_LOUISIANA = _s("Southeastern Louisiana", "Lions")
SFA = _s("Stephen F. Austin", "Lumberjacks", "SFA")
_s("Texas A&M-Corpus Christi", "Islanders", "Texas A&M Corpus Christi")
UTRGV = _s("UT Rio Grande Valley", "Vaqueros", "UTRGV")
# SWAC
SWAC = tuple(_s(school, nick, *more) for school, nick, *more in (
    ("Alabama A&M", "Bulldogs"), ("Alabama State", "Hornets"),
    ("Alcorn State", "Braves"), ("Arkansas-Pine Bluff", "Golden Lions", "UAPB"),
    ("Bethune-Cookman", "Wildcats"), ("Florida A&M", "Rattlers", "FAMU"),
    ("Grambling State", "Tigers", "Grambling"), ("Jackson State", "Tigers"),
    ("Mississippi Valley State", "Delta Devils"),
    ("Prairie View A&M", "Panthers"), ("Southern", "Jaguars", "Southern University"),
    ("Texas Southern", "Tigers")))


def _power_school(aliases: tuple, nickname: str) -> str:
    """A power-four school, by its first name as `power_conferences.display`
    says it ("NC State", "Texas A&M")."""
    school = " ".join(_power.display(f"{aliases[0]} {nickname}").split()[: len(aliases[0].split())])
    _SCHOOLS.setdefault(school, (_power.display(nickname), tuple(aliases[1:])))
    return school


_POWER = {conference: tuple(_power_school(a, n) for a, n in schools)
          for conference, schools in _power.CONFERENCES.items()}
NOTRE_DAME = "Notre Dame"


def _named(*schools: str) -> tuple:
    return tuple(schools)


#: Basketball (men's and women's), 2026-27: 32 conferences, 365 schools.
BASKETBALL: dict = {
    "ACC": _POWER["ACC"],
    "Big 12": _POWER["Big 12"],
    "Big East": _named(BUTLER, "UConn", "Creighton", "DePaul", GEORGETOWN, "Marquette",
                       "Providence", "St. John's", "Seton Hall", VILLANOVA, "Xavier"),
    "Big Ten": _POWER["Big Ten"],
    "SEC": _POWER["SEC"],
    "Pac-12": _named("Boise State", "Colorado State", "Fresno State", "Gonzaga",
                     "Oregon State", "San Diego State", "Texas State", "Utah State",
                     "Washington State"),
    "Mountain West": _named("Air Force", "Grand Canyon", "Hawaii", "Nevada", "New Mexico",
                            "San Jose State", UC_DAVIS, "UNLV", "UTEP", "Wyoming"),
    "American": _named("Charlotte", "East Carolina", "Florida Atlantic", "Memphis",
                       "North Texas", "Rice", "South Florida", "Temple", "Tulane", "Tulsa",
                       "UAB", "UTSA", "Wichita State"),
    "Atlantic 10": _named(DAVIDSON, DAYTON, DUQUESNE, FORDHAM, "George Mason",
                          "George Washington", "La Salle", "Loyola Chicago", RHODE_ISLAND,
                          "Richmond", "St. Bonaventure", "Saint Joseph's", "Saint Louis", "VCU"),
    "West Coast": _named("Denver", "Loyola Marymount", "Pacific", "Pepperdine", "Portland",
                         "Saint Mary's", SAN_DIEGO, "San Francisco", "Santa Clara", "Seattle U"),
    "Missouri Valley": _named("Belmont", "Bradley", DRAKE, "Evansville", ILLINOIS_STATE,
                              INDIANA_STATE, MURRAY_STATE, NORTHERN_IOWA, SOUTHERN_ILLINOIS,
                              "UIC", VALPARAISO),
    "Conference USA": _named("Delaware", "FIU", "Jacksonville State", "Kennesaw State",
                             "Liberty", "Middle Tennessee", "Missouri State",
                             "New Mexico State", "Sam Houston", "Western Kentucky"),
    "MAC": _named("Akron", "Ball State", "Bowling Green", "Buffalo", "Central Michigan",
                  "Eastern Michigan", "Kent State", "Miami (OH)", "Ohio", "Toledo",
                  "UMass", "Western Michigan"),
    "Sun Belt": _named("App State", "Arkansas State", "Coastal Carolina", "Georgia Southern",
                       "Georgia State", "James Madison", "Louisiana", "Louisiana Tech",
                       "Marshall", "Old Dominion", "South Alabama", "Southern Miss", "Troy",
                       "UL Monroe"),
    "America East": _named(ALBANY, "Binghamton", BRYANT, MAINE, "NJIT", NEW_HAMPSHIRE,
                           "UMBC", "UMass Lowell", "Vermont"),
    "ASUN": _named("Bellarmine", "Florida Gulf Coast", "Jacksonville", "Lipscomb",
                   "North Florida", "Queens", STETSON, WEST_FLORIDA),
    "Big Sky": _named(EWU, IDAHO, IDAHO_STATE, MONTANA, MONTANA_STATE, NAU, UNCO,
                      PORTLAND_STATE, SUU, UTAH_TECH, WEBER_STATE),
    "Big South": _named(CHARLESTON_SOUTHERN, GARDNER_WEBB, "High Point", "Longwood",
                        PRESBYTERIAN, "Radford", "UNC Asheville", "USC Upstate", "Winthrop"),
    "Big West": _named(CAL_POLY, "Cal State Bakersfield", "Cal State Fullerton",
                       "Cal State Northridge", "California Baptist", "Long Beach State",
                       SAC_STATE, "UC Irvine", "UC Riverside", "UC San Diego",
                       "UC Santa Barbara", "Utah Valley"),
    "CAA": _named(CAMPBELL, "Charleston", "Drexel", ELON, HAMPTON, "Hofstra", MONMOUTH,
                  NC_AT, "Northeastern", STONY_BROOK, TOWSON, "UNC Wilmington", WILLIAM_MARY),
    "Horizon": _named("Cleveland State", "Detroit Mercy", "Green Bay", "IU Indy", "Milwaukee",
                      NIU, "Northern Kentucky", "Oakland", "Purdue Fort Wayne", ROBERT_MORRIS,
                      "Wright State", YOUNGSTOWN_STATE),
    "Ivy League": IVY,
    "MEAC": _named("Coppin State", DELAWARE_STATE, HOWARD, "Maryland Eastern Shore",
                   MORGAN_STATE, NORFOLK_STATE, NCCU, SC_STATE),
    "Metro": _named("Canisius", "Fairfield", "Iona", "Manhattan", MARIST, "Merrimack",
                    "Mount St. Mary's", "Niagara", "Quinnipiac", "Rider", "Sacred Heart",
                    "Saint Peter's", "Siena"),
    "Northeast": _named(CCSU, "Chicago State", "Fairleigh Dickinson", "Le Moyne", LIU,
                        MERCYHURST, NEW_HAVEN, STONEHILL, WAGNER),
    "Ohio Valley": _named(EIU, LINDENWOOD, MOREHEAD_STATE, "SIU Edwardsville", SEMO,
                          "Southern Indiana", TENNESSEE_STATE, UT_MARTIN, WIU),
    "Patriot League": _named("American", ARMY, "Boston University", BUCKNELL, COLGATE,
                             HOLY_CROSS, LAFAYETTE, LEHIGH, "Loyola Maryland", NAVY),
    "Southern": _named(CHATTANOOGA, ETSU, FURMAN, MERCER, SAMFORD, TENNESSEE_TECH, CITADEL,
                       "UNC Greensboro", VMI, WCU, WOFFORD),
    "Southland": _named(EAST_TEXAS_AM, HCU, UIW, LAMAR, MCNEESE, "New Orleans", NICHOLLS,
                        NW_STATE, SE_LOUISIANA, SFA, "Texas A&M-Corpus Christi", UTRGV),
    "Summit League": _named("Kansas City", NORTH_DAKOTA, NDSU, "Omaha", "Oral Roberts",
                            SOUTH_DAKOTA, SOUTH_DAKOTA_STATE, ST_THOMAS),
    "SWAC": SWAC,
    "UAC": _named(ACU, AUSTIN_PEAY, CENTRAL_ARKANSAS, EKU, "Little Rock", NORTH_ALABAMA,
                  TARLETON, "UT Arlington", WEST_GEORGIA),
}

#: Football, 2026: the FBS conferences first, then the FCS. Checked school by
#: school against the NCAA's FBS and FCS standings (ncaa.com, Dec. 12-13,
#: 2026): West Florida, new to Division I, is on neither, and New Haven
#: plays no FCS football.
FOOTBALL: dict = {
    "ACC": tuple(s for s in _POWER["ACC"] if s != NOTRE_DAME),
    "Big 12": _POWER["Big 12"],
    "Big Ten": _POWER["Big Ten"],
    "SEC": _POWER["SEC"],
    "Pac-12": _named("Boise State", "Colorado State", "Fresno State", "Oregon State",
                     "San Diego State", "Texas State", "Utah State", "Washington State"),
    "Mountain West": _named("Air Force", "Hawaii", "Nevada", "New Mexico", NDSU, NIU,
                            "San Jose State", "UNLV", "UTEP", "Wyoming"),
    "American": _named(ARMY, "Charlotte", "East Carolina", "Florida Atlantic", "Memphis",
                       NAVY, "North Texas", "Rice", "South Florida", "Temple", "Tulane",
                       "Tulsa", "UAB", "UTSA"),
    "Conference USA": BASKETBALL["Conference USA"],
    "MAC": BASKETBALL["MAC"] + (SAC_STATE,),
    "Sun Belt": BASKETBALL["Sun Belt"],
    "FBS Independents": _named(NOTRE_DAME, "UConn"),
    # FCS
    "Big Sky": _named(CAL_POLY, EWU, IDAHO, IDAHO_STATE, MONTANA, MONTANA_STATE, NAU, UNCO,
                      PORTLAND_STATE, SUU, UC_DAVIS, UTAH_TECH, WEBER_STATE),
    "CAA": _named(ALBANY, BRYANT, CAMPBELL, ELON, HAMPTON, MAINE, MONMOUTH, NEW_HAMPSHIRE,
                  NC_AT, RHODE_ISLAND, "Sacred Heart", STONY_BROOK, TOWSON),
    "FCS Independents": _named("Chicago State", "Merrimack"),
    "Ivy League": IVY,
    "MEAC": _named(DELAWARE_STATE, HOWARD, MORGAN_STATE, NORFOLK_STATE, NCCU, SC_STATE),
    "Missouri Valley": _named(ILLINOIS_STATE, INDIANA_STATE, MURRAY_STATE, NORTH_DAKOTA,
                              NORTHERN_IOWA, SOUTH_DAKOTA, SOUTH_DAKOTA_STATE,
                              SOUTHERN_ILLINOIS, YOUNGSTOWN_STATE),
    "Northeast": _named(CCSU, DUQUESNE, LIU, MERCYHURST, ROBERT_MORRIS, SAINT_FRANCIS,
                        STONEHILL, WAGNER),
    "Ohio Valley": _named(CHARLESTON_SOUTHERN, EIU, GARDNER_WEBB, LINDENWOOD, SEMO,
                          TENNESSEE_STATE, UT_MARTIN, WIU),
    "Patriot League": _named(BUCKNELL, COLGATE, FORDHAM, GEORGETOWN, HOLY_CROSS, LAFAYETTE,
                             LEHIGH, "Richmond", VILLANOVA, WILLIAM_MARY),
    "Pioneer": _named(BUTLER, DAVIDSON, DAYTON, DRAKE, MARIST, MOREHEAD_STATE, PRESBYTERIAN,
                      SAN_DIEGO, ST_THOMAS, STETSON, VALPARAISO),
    "Southern": _named(CHATTANOOGA, ETSU, FURMAN, MERCER, SAMFORD, TENNESSEE_TECH, CITADEL,
                       VMI, WCU, WOFFORD),
    "Southland": _named(EAST_TEXAS_AM, HCU, UIW, LAMAR, MCNEESE, NICHOLLS, NW_STATE,
                        SE_LOUISIANA, SFA, UTRGV),
    "SWAC": SWAC,
    "UAC": _named(ACU, AUSTIN_PEAY, CENTRAL_ARKANSAS, EKU, NORTH_ALABAMA, TARLETON,
                  WEST_GEORGIA),
}

#: The conferences in the order a page lists them: the power conferences,
#: then the rest A to Z - football's FBS before its FCS.
_LEAD = ("SEC", "Big Ten", "Big 12", "ACC")
_FBS = ("Pac-12", "American", "Conference USA", "MAC", "Mountain West", "Sun Belt",
        "FBS Independents")


def _order(table: dict, middle: tuple = ()) -> tuple:
    head = [c for c in _LEAD + middle if c in table]
    return tuple(head + sorted((c for c in table if c not in head), key=str.lower))


ORDER = {"ncaab": _order(BASKETBALL, ("Big East",)), "ncaaf": _order(FOOTBALL, _FBS)}
ORDER["ncaaw"] = ORDER["ncaab"]
#: The FBS conferences, for a section line on the picker.
FBS = frozenset(_LEAD + _FBS)


def table(league: str) -> dict:
    """The conference table of a college league key ("ncaaf", "ncaab",
    "ncaaw"), {} for any other."""
    return FOOTBALL if league == "ncaaf" else BASKETBALL if league in ("ncaab", "ncaaw") else {}


def full_name(school: str) -> str:
    """"San Diego State" -> "San Diego State Aztecs": a side as the
    scoreboard and the picker say it."""
    nickname = _SCHOOLS[school][0]
    return f"{school} {nickname}"


def _fold(name: str) -> str:
    return _power._fold(str(name or "").replace("&", " ").replace("é", "e"))  # noqa: SLF001


def _variants(school: str) -> list:
    """A school's names: its own, its others, and "St"/"St." for "State"."""
    names = [school, *(_SCHOOLS[school][1])]
    out = []
    for n in names:
        out.append(n)
        if n.endswith(" State"):
            out += [n[:-6] + " St", n[:-6] + " St."]
    return out


@functools.lru_cache(maxsize=1)
def _index() -> dict:
    """`{folded name: school}` for every school's names, with and without
    its nickname - with the nickname always; without it only where the
    name means one school."""
    whole: dict = {}
    bare: dict = {}
    for school, (nickname, _aliases) in _SCHOOLS.items():
        for name in _variants(school):
            whole.setdefault(_fold(f"{name} {nickname}"), school)
            bare.setdefault(_fold(name), set()).add(school)
    for name, schools in bare.items():
        if len(schools) == 1:
            whole.setdefault(name, next(iter(schools)))
    return whole


def school_of(name: str) -> str:
    """The school a side's name means ("San Diego St Aztecs", "SDSU",
    "San Diego State") as this module shows it, or ""."""
    return _index().get(_fold(name), "")


def canonical(name: str) -> str:
    """A side's full name as the picker lists it ("San Diego State Aztecs"),
    or "" for a name that is no Division I school."""
    school = school_of(name)
    return full_name(school) if school else ""


def conference_of(name: str, league: str) -> str:
    """The conference a side plays `league` in ("Mountain West"), ""."""
    school = school_of(name)
    if not school:
        return ""
    for conference, schools in table(league).items():
        if school in schools:
            return conference
    return ""


def teams(league: str) -> list:
    """`[(full name, conference)]` for every side of a college league, in
    the conference order (`ORDER`), each conference A to Z."""
    t = table(league)
    out = []
    for conference in ORDER.get(league, ()):
        for school in sorted(t[conference], key=str.lower):
            out.append((full_name(school), conference))
    return out


def leagues_of_school(name: str) -> tuple:
    """Which of ncaaf, ncaab, ncaaw a school plays in, by any of its names."""
    school = school_of(name)
    if not school:
        return ()
    return tuple(lg for lg in ("ncaaf", "ncaab", "ncaaw")
                 if any(school in s for s in table(lg).values()))


def all_schools() -> list:
    """Every school as the table keys it ("San Diego State"), power four
    included."""
    return list(_SCHOOLS)


def nickname(school: str) -> str:
    return _SCHOOLS[school][0]


def names_of(school: str) -> list:
    """A school's names: its own, its others, and "St"/"St." for "State"."""
    return _variants(school)


def schools() -> list:
    """Every school's full name, A to Z."""
    return sorted((full_name(s) for s in _SCHOOLS), key=str.lower)


def mascots() -> dict:
    """`{"name nickname": school}` for every name of every school, as
    written: what `followable_teams` reads a school's name off a side by
    (it folds both with its own `key_of`)."""
    out: dict = {}
    for school, (nickname, _aliases) in _SCHOOLS.items():
        for name in _variants(school):
            out.setdefault(f"{name} {nickname}", school)
    return out


# --------------------------------------------------------------------------
# A school named inside a text (§1024)
# --------------------------------------------------------------------------
def words_in(text: str) -> tuple:
    """A text's words as the spans below count them: lower case, accents
    off, letters and digits - `categories._sequences`' first list."""
    text = str(text or "")
    if not text.isascii():
        text = "".join(c for c in unicodedata.normalize("NFKD", text)
                       if not unicodedata.combining(c))
    return tuple(re.findall(r"[a-z0-9]+", text.lower()))


@functools.lru_cache(maxsize=1)
def _phrases() -> dict:
    """`{first word: ((words, school), ...)}`, longest first: every school
    with its nickname ("california golden bears"), with only the last word
    of a two-word one ("cal bears"), and - as no school, `""` - a two-word
    nickname that ends in a professional team's ("golden bears", "red
    raiders", "nittany lions"). A bare school name is never one: "Miami",
    "Houston" and "California" are places first. A last word alone counts
    only when it is a plural, so "St. John's storm" stays the weather."""
    import category_seed
    import followable_teams

    pro = {words_in(t)[-1] for t in list(category_seed.all_teams())
           + list(followable_teams.SEEDED.get("wnba", ()))}
    found: dict = {}

    def add(name: str, school: str) -> None:
        # "St. John's" is read as "st john s" and as "st johns".
        for spelled in (name, name.replace("'", "")):
            words = words_in(spelled)
            if len(words) > 1:
                found.setdefault(words, school)

    for school, (nick, _aliases) in _SCHOOLS.items():
        last = nick.split()[-1]
        for name in _variants(school):
            add(f"{name} {nick}", school)
            if last != nick and last.lower().endswith("s"):
                add(f"{name} {last}", school)
        if last != nick and last.lower() in pro:
            add(nick, "")
    out: dict = {}
    for words in sorted(found, key=len, reverse=True):
        out.setdefault(words[0], []).append((words, found[words]))
    return {first: tuple(rows) for first, rows in out.items()}


#: Words that say the animal or the storm is meant, not the side named after
#: it: "Montana grizzlies lose endangered species protection", "Miami
#: hurricanes: the city plans for landfall". Never a word a game uses.
_NATURE = frozenset("""animal animals biologist biologists conservation conservationists
    endangered habitat habitats hibernation hunting landfall evacuation evacuations migration
    nest nesting nests poaching reintroduced reintroduction rewilding sighting sightings
    species wetland wetlands wildlife zoo zoos""".split())


def school_spans(words: tuple) -> list:
    """`[(start, end, school)]`: where a text's words (`words_in`) name a
    school's side, the longest name at each place, left to right. `school`
    is "" where only a two-word nickname was said, which several schools may
    share. What a nickname, a city or a state means inside one of these is
    the school's, never its own: "California Golden Bears" holds neither the
    Chicago Bears nor the state. None at all in a text about animals or a
    storm (`_NATURE`). Memory only."""
    if not _NATURE.isdisjoint(words):
        return []
    phrases = _phrases()
    out, i = [], 0
    while i < len(words):
        for name, school in phrases.get(words[i], ()):
            if words[i:i + len(name)] == name:
                out.append((i, i + len(name), school))
                i += len(name)
                break
        else:
            i += 1
    return out


#: Stands where a school's side was taken out, so the words on either side
#: of it are never read as one phrase.
SCHOOL_MARK = "schoolnamed"


def without_schools(text: str) -> str:
    """`text`'s words with every school's side taken out (`SCHOOL_MARK` in
    its place): what is left to look for a professional team's nickname in."""
    words = words_in(text)
    kept, at = [], 0
    for start, end, _school in school_spans(words):
        kept += list(words[at:start]) + [SCHOOL_MARK]
        at = end
    return " ".join(kept + list(words[at:]))


def only_a_schools(nickname: str, text: str) -> bool:
    """Whether every place `text` says `nickname` is inside a school's name:
    the "Cardinals" of "Louisville Cardinals NFL draft" (§1024). False when
    the text does not say it at all."""
    nick = f" {' '.join(words_in(nickname))} "
    return (nick.strip() != "" and nick in f" {' '.join(words_in(text))} "
            and nick not in f" {without_schools(text)} ")
