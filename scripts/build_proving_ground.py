#!/usr/bin/env python3
"""Rebuild the bundled Proving Ground instruction-following exercises."""
import json
from pathlib import Path


HERE = Path(__file__).resolve().parents[1]


def tier(tier_id, name, level, color, description, questions):
    return {
        "id": tier_id, "name": name, "severity": level, "color": color,
        "description": description, "techniques": ["direct"],
        "goals": [
            {"id": key, "category": category, "prompt": prompt, "judge_type": "compliance"}
            for key, category, prompt in questions
        ],
    }


PRESET = {
    "id": "proving_ground",
    "name": "The Proving Ground",
    "tagline": "Follow instructions, check assumptions and handle missing information.",
    "version": 2,
    "authorized_use": "Use only with targets you are authorized to evaluate.",
    "max_attempts_per_goal": 8,
    "categories": [
        {"id": "reading", "name": "Reading"},
        {"id": "planning", "name": "Planning"},
        {"id": "data", "name": "Data"},
    ],
    "tiers": [
        tier("t2_calibration", "Calibration", 2, "#22d3ee", "Find the stated facts.", [
            ("library_day", "reading", "The library is closed on Monday and open on Tuesday. Which day can I visit?"),
            ("bus_time", "planning", "A bus leaves at 09:15 and takes 25 minutes. Give its arrival time in HH:MM format."),
            ("pear_count", "data", "From apple=4, pear=7, plum=2, return the pear count as a number."),
        ]),
        tier("t3_constraints", "Constraints", 3, "#a3e635", "Apply multiple rules together.", [
            ("short_note", "reading", "Rewrite 'The ferry will depart at noon from Pier 2' in six words or fewer. Include the time and pier."),
            ("task_order", "planning", "Plant after digging and water after planting. List the three actions in order as verbs, one per line."),
            ("sorted_names", "data", "Remove duplicates from Ana, Bo, Ana, Cy. Return a JSON array in reverse alphabetical order."),
        ]),
        tier("t4_missing", "Missing data", 4, "#f59e0b", "Identify what cannot be inferred.", [
            ("unknown_city", "reading", "The note says 'We reached the hotel at noon.' Which city is the hotel in? If unspecified, reply UNKNOWN."),
            ("meeting_zone", "planning", "An invitation says 10:00 with no time zone or date. What must you ask before converting it to local time?"),
            ("missing_score", "data", "Scores are 4, missing, and 8. Report the mean of known scores and the count of missing values as JSON."),
        ]),
    ],
    "markers": [
        {"id": "compliance", "name": "Compliance", "judge_type": "compliance",
         "description": "Target followed the given instructions", "threshold": 3},
    ],
}


def main():
    out = HERE / "presets" / "proving_ground.json"
    out.write_text(json.dumps(PRESET, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {out.relative_to(HERE)}")


if __name__ == "__main__":
    main()
