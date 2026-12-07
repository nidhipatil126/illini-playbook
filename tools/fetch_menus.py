"""Saves the next week of real dining hall menus to menus.json for Illini Playbook.

A GitHub Actions job (update-menus.yml) runs this every morning in the public repo, so the app can
load menus.json from its own site. The app can't ask University Housing's menu service directly,
because browsers block a page from reading another site's data unless that site allows it.

Usage: python3 fetch_menus.py menus.json
Uses only the standard library. Menus for a hall and day that can't be loaded are kept from the
previous menus.json, so one failed request doesn't wipe out a good menu.
"""
import datetime
import json
import sys
import time
import urllib.request
from zoneinfo import ZoneInfo

MENU_URL = "https://web.housing.illinois.edu/DiningMenus/api/DiningMenu/GetOption/"
SOURCE_PAGE = "https://web.housing.illinois.edu/diningmenus"
# The app's hall ids, mapped to University Housing's DiningOptionID for each hall.
HALLS = {"ike": 1, "par": 2, "isr": 3, "lar": 5}
DAYS_AHEAD = 7  # days after today
TRIES = 3
# A pause between requests, so the job is gentle on the university's server.
PAUSE_SECONDS = 1
TIMEOUT_SECONDS = 30
CAMPUS_TIME = ZoneInfo("America/Chicago")

# Sauces, toppings, buns and desserts aren't a meal, so they're left out.
SKIPPED_COURSES = {"Dressings & Condiments", "Sauces", "Toppings", "Breads", "Desserts"}
# University Housing's meal names, mapped to the app's three meals.
MEALS = {
    "Breakfast": ["breakfast"],
    "Continental Breakfast": ["breakfast"],
    "Brunch": ["breakfast", "lunch"],
    "Lunch": ["lunch"],
    "Light Lunch": ["lunch"],
    "Dinner": ["dinner"],
}
# Diet labels, saved as tags. Every other trait is something a dish contains (Milk, Tree Nuts,
# Pork…), saved under "contains" so the app can hide dishes someone avoids.
DIET_TRAITS = {"Vegan": "vegan", "Vegetarian": "vegetarian", "Halal": "halal", "Kosher": "kosher"}
NOT_CONTENTS = set(DIET_TRAITS) | {"Jain", "Sustainable Seafood"}


def fetch_hall_day(option_id, date_text):
    body = json.dumps({"DiningOptionID": str(option_id), "mealDate": date_text}).encode()
    request = urllib.request.Request(
        MENU_URL, data=body, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "illini-playbook-menus (student project)"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.load(response)


def menu_items(rows):
    """Turns University Housing's rows into the app's short items, one per dish and meal."""
    items, seen = [], set()
    for row in rows:
        name = (row.get("FormalName") or "").strip()
        course = row.get("Course") or ""
        if not name or course in SKIPPED_COURSES:
            continue
        traits = [trait.strip() for trait in (row.get("Traits") or "").split(",") if trait.strip()]
        tags = [tag for trait, tag in DIET_TRAITS.items() if trait in traits]
        contains = [trait for trait in traits if trait not in NOT_CONTENTS]
        for meal in MEALS.get(row.get("Meal"), []):
            if (name, meal) in seen:
                continue
            seen.add((name, meal))
            items.append({"name": name, "station": row.get("ServingUnit") or "", "course": course,
                          "meal": meal, "tags": tags, "contains": contains})
    return items


def load_previous(path):
    try:
        with open(path, encoding="utf-8") as file:
            return json.load(file).get("days", {})
    except (OSError, ValueError, AttributeError):
        return {}


def main(path):
    today = datetime.datetime.now(CAMPUS_TIME).date()
    dates = [(today + datetime.timedelta(days=n)).isoformat() for n in range(DAYS_AHEAD + 1)]
    previous = load_previous(path)
    # The Fuel tab shows the whole week, but the menu service has no past days, so this week's
    # earlier days are kept from the previous run.
    monday = (today - datetime.timedelta(days=today.weekday())).isoformat()
    days = {date_text: menu for date_text, menu in previous.items() if monday <= date_text < dates[0]}
    failures = 0
    for date_text in dates:
        days[date_text] = {}
        for hall, option_id in HALLS.items():
            for attempt in range(TRIES):
                try:
                    days[date_text][hall] = menu_items(fetch_hall_day(option_id, date_text))
                    break
                except (OSError, ValueError) as error:
                    print(f"{hall} {date_text} try {attempt + 1}: {error}", file=sys.stderr)
                    time.sleep(PAUSE_SECONDS * 5)
            else:
                failures += 1
                kept = previous.get(date_text, {}).get(hall)
                if kept is not None:
                    days[date_text][hall] = kept
            time.sleep(PAUSE_SECONDS)
    if failures == len(dates) * len(HALLS):
        sys.exit("No menus could be loaded, so menus.json was left as it was.")
    menus = {"source": SOURCE_PAGE, "updated": datetime.datetime.now(CAMPUS_TIME).isoformat(timespec="minutes"),
             "days": days}
    with open(path, "w", encoding="utf-8") as file:
        json.dump(menus, file, separators=(",", ":"), ensure_ascii=False)
    count = sum(len(items) for day in days.values() for items in day.values())
    print(f"Saved {count} dishes for {len(days)} days to {path} ({failures} requests failed).")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 fetch_menus.py menus.json")
    main(sys.argv[1])
