"""Read explicit damage and repair statements from English and French text."""

import re
import unicodedata


PARTS = re.compile(r"\b(?:" + "|".join(
    f"(?P<{part}>{aliases})" for part, aliases in (
        ("rear_window", r"rear (?:window|glass)|back (?:window|glass)|lunette arriere"),
        ("windshield", r"windshields?|windscreens?|pare[ -]brise"),
        ("taillight", r"tail[ -]?lights?|rear lights?|feux? arrieres?"),
        ("headlight", r"head[ -]?(?:lights?|lamps?)|phares?"),
        ("mirror", r"mirrors?(?: glass)?|retroviseurs?"),
        ("bumper", r"bumpers?|pare[ -]chocs"),
        ("hood", r"hoods?|bonnet|capot"),
        ("trunk", r"trunk(?: lid)?|boot(?: lid)?|tailgates?|hatchbacks?|liftgates?|coffre|hayon"),
        ("rocker_panel", r"rocker panels?|side sills?|sills?|bas de caisse"),
        ("side_window", r"side windows?|door glass|quarter glass|vitres?(?: laterales?)?"),
        ("roof", r"roof|toit"),
        ("fender", r"fenders?|wings?|ailes?"),
        ("door", r"doors?|portes?"),
        ("grille", r"grilles?|calandre"),
        ("quarter_panel", r"quarter panels?|panneaux? de custode"),
    )
) + r")\b")
CLAUSES = re.compile(
    r"[.!?;,\n]|\b(?:but|whereas|while|mais|tandis que)\s+|\b(?:and|et)\s+(?=no\b|aucun[e]?\b|sans\b)"
)
MODIFIER = (r"(?:left|right)(?:[ -]+side)?|front|rear|(?:driver|passenger)(?:'s)?[ -]+side|"
            r"cote[ -]+(?:conducteur|passager)|gauche|droite?|avant|arriere")
BEFORE = re.compile(rf"\b((?:(?:{MODIFIER})(?:[ -]+|$)){{1,2}})$")
AFTER = re.compile(rf"^[ -]+((?:{MODIFIER})(?:[ -]+(?:{MODIFIER}))?)\b")
SIDES = {"gauche": "left", "droite": "right", "droit": "right", "avant": "front", "arriere": "rear",
         "cote conducteur": "driver-side", "cote passager": "passenger-side"}
VEHICLE_SIDES = {"left", "right"}
SEATING_SIDES = {"driver-side", "passenger-side"}
NEGATIVE = re.compile(r"\b(?:intact(?:e?s?)|undamaged|unaffected|untouched|no (?:visible )?damage|"
                      r"(?:not|never) damaged|without damage|aucun[e]? (?:dommage|degat)s?|"
                      r"sans (?:dommage|degat)s?|pas (?:de )?(?:dommage|degat)s?|indemnes?)\b")
DAMAGE = re.compile(r"\b(?:damag\w*|dents?|dented|crack\w*|scratch\w*|broken|bent|shatter\w*|"
                    r"impact(?:ed)?|chipped|hail|heurt\w*|endommag\w*|fissur\w*|bossel\w*|"
                    r"caboss\w*|enfonc\w*|cass\w*|ray\w*|degats?|dommages?)\b")
EXCLUSIVE = re.compile(r"\b(?:only|confined to|limited to|restricted to|exclusively|uniquement|seulement|"
                       r"seul(?:e|s|es)? (?:le |la |les |l')|limit(?:e|ee|es|ees) (?:au|a la|a l'|aux))\b")
REPAIR = re.compile(r"\b(?:replac\w*|renew\w*|repair\w*|repaint\w*|paint\w*|fit(?:ting)?|straighten\w*|"
                    r"refinish\w*|remplac\w*|repar\w*|repeind\w*|redress\w*|peint\w*)\b")
NON_REPAIR = re.compile(r"\b(?:no (?:need to |work on )?|not |do not |without |"
                        r"ne pas |sans )(?:(?:\w+)[ -]+){0,2}(?:" + REPAIR.pattern + r")")
INSPECTION = re.compile(r"\b(?:inspect\w*|check\w*|control\w*|verifi\w*|diagnos\w*)\b")
UNCERTAIN = re.compile(r"\b(?:possibly|possible|suspect\w*|may|might|unclear|unrelated|pre[ -]?existing|"
                       r"potential|eventuel\w*|ancien\w*|a confirmer|if needed|if necessary|si necessaire)\b")


def normalize(value):
    decomposed = unicodedata.normalize("NFKD", value.casefold().replace("’", "'"))
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def parts(clause):
    for match in PARTS.finditer(clause):
        before = BEFORE.search(clause[:match.start()])
        after = AFTER.match(clause[match.end():])
        modifiers = " ".join(item.group(1).strip() for item in (before, after) if item)
        modifiers = re.sub(r"\b(left|right)[ -]+side\b", r"\1", modifiers)
        modifiers = re.sub(r"\b(driver|passenger)(?:'s)?[ -]+side\b", r"\1-side", modifiers)
        modifiers = re.sub(r"\bcote[ -]+(conducteur|passager)\b", lambda side: SIDES[f"cote {side[1]}"], modifiers)
        modifiers = {SIDES.get(item, item) for item in modifiers.split()}
        lateral = modifiers & (VEHICLE_SIDES | SEATING_SIDES)
        longitudinal = modifiers & {"front", "rear"}
        yield [match.lastgroup, next(iter(lateral)) if len(lateral) == 1 else "",
               next(iter(longitudinal)) if len(longitudinal) == 1 else ""]


def claim_damage(description):
    result = {"damaged": [], "undamaged": [], "exclusive": False}
    for sentence in CLAUSES.split(normalize(description)):
        clauses = re.split(r"\b(?:and|et)\b", sentence)
        # A conjunction can also join a list of parts under a single damage statement.
        if not all(PARTS.search(clause) and (NEGATIVE.search(clause) or DAMAGE.search(clause))
                   for clause in clauses):
            clauses = [sentence]
        for clause in clauses:
            if UNCERTAIN.search(clause):
                continue
            if NEGATIVE.search(clause):
                result["undamaged"].extend(parts(clause))
            elif DAMAGE.search(clause) or EXCLUSIVE.search(clause):
                found = list(parts(clause))
                result["damaged"].extend(found)
                result["exclusive"] |= bool(found and EXCLUSIVE.search(clause))
    return result if result["damaged"] or result["undamaged"] else None


def quote_repairs(text):
    found = []
    for clause in CLAUSES.split(normalize(text)):
        if UNCERTAIN.search(clause) or NEGATIVE.search(clause):
            continue
        actions = list(REPAIR.finditer(clause))
        if not actions or NON_REPAIR.search(clause):
            continue
        inspections = list(INSPECTION.finditer(clause))
        if inspections:
            # Restrict mixed instructions to the text governed by each repair verb.
            boundaries = sorted([match.start() for match in actions + inspections] + [len(clause)])
            for action in actions:
                end = boundaries[boundaries.index(action.start()) + 1]
                found.extend(parts(clause[action.end():end]))
        else:
            found.extend(parts(clause))
    return found


def part_relation(first, second):
    if first[0] != second[0]:
        return "different"
    lateral = {first[1], second[1]}
    if lateral & VEHICLE_SIDES and lateral & SEATING_SIDES:
        return "unresolved"
    if lateral in (VEHICLE_SIDES, SEATING_SIDES) or {first[2], second[2]} == {"front", "rear"}:
        return "different"
    return "compatible"


def compare_damage(declared, quoted):
    """Use review for an uncovered repair unless the source establishes a conflict."""
    uncertain = False
    for repair in quoted:
        for part in declared["undamaged"]:
            relation = part_relation(repair, part)
            if relation != "different":
                if relation == "compatible" and all(
                    not value or value == actual for value, actual in zip(part[1:], repair[1:])
                ):
                    return "contradiction"
                uncertain = True
    matches = []
    for repair in quoted:
        relations = {part_relation(repair, part) for part in declared["damaged"]}
        uncertain |= "unresolved" in relations
        matches.append("compatible" in relations)
    if uncertain:
        return "unverified"
    if not declared["damaged"] or all(matches):
        return None
    if declared["exclusive"] and not any(matches):
        return "contradiction"
    return "unverified"
