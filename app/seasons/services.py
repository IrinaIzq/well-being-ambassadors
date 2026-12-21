import json

from app.extensions import db
from app.seasons.data import SEASON_CHALLENGES
from app.models import (
    BonusChallenge,
    ChallengeCompletion,
    SeasonResult,
    Team,
    TeamMember,
    User,
)


def get_team_points(team, season):
    points = 0

    bonus_keys = {
        c.key
        for c in BonusChallenge.query.filter(
            BonusChallenge.season == season,
            (BonusChallenge.created_by_team_id == None)
            | (BonusChallenge.created_by_team_id == team.id)
        )
    }

    bonus_points = {
        c.key: c.points
        for c in BonusChallenge.query.filter_by(season=season).all()
    }

    for completion in team.completions:
        if completion.season != season:
            continue

        if completion.challenge_key in bonus_keys:
            if completion.completed:
                points += bonus_points[completion.challenge_key]
            continue

        if completion.completed:
            points += 1

        if completion.proof_sent:
            points += 1

    return points


def ranked_teams(season):
    ranking = [
        {
            "team": team,
            "points": get_team_points(team, season),
        }
        for team in Team.query.order_by(Team.name.asc()).all()
        if team.current_season == season
    ]

    return sorted(
        ranking,
        key=lambda item: (-item["points"], item["team"].name.lower())
    )


def team_challenge_breakdown(team, season):
    """Every challenge this team did (or sent proof for) in `season`, plus any
    custom challenge the team created, with title, description and points.
    type: "regular" (official), "bonus" (created by the admin) or
    "custom" (created by the team itself)."""
    regular = {c["key"]: c for c in SEASON_CHALLENGES.get(season, [])}
    bonus = {c.key: c for c in BonusChallenge.query.filter_by(season=season).all()}

    breakdown = []
    seen = set()
    for completion in team.completions:
        if completion.season != season:
            continue
        if not (completion.completed or completion.proof_sent):
            continue

        key = completion.challenge_key
        seen.add(key)
        if key in bonus:
            challenge = bonus[key]
            kind = "custom" if challenge.created_by_team_id == team.id else "bonus"
            title, description = challenge.title, challenge.description
            earned = challenge.points if completion.completed else 0
            approved = challenge.approved
        else:
            kind = "regular"
            info = regular.get(key, {})
            title = info.get("title", key)
            description = info.get("description", "")
            earned = (1 if completion.completed else 0) + (1 if completion.proof_sent else 0)
            approved = ""

        breakdown.append(
            {
                "key": key,
                "title": title,
                "description": description,
                "type": kind,
                "approved": approved,
                "completed": completion.completed,
                "proof_sent": completion.proof_sent,
                "points": earned,
            }
        )

    # Custom challenges the team created but did not complete: keep them too.
    for key, challenge in bonus.items():
        if challenge.created_by_team_id == team.id and key not in seen:
            breakdown.append(
                {
                    "key": key,
                    "title": challenge.title,
                    "description": challenge.description,
                    "type": "custom",
                    "approved": challenge.approved,
                    "completed": False,
                    "proof_sent": False,
                    "points": 0,
                }
            )
    return breakdown


def archive_and_reset_season(season, year, reset=True):
    ranking = ranked_teams(season)

    snapshot = [
        {
            "team_name": item["team"].name,
            "logo_url": item["team"].logo_url,
            "points": item["points"],
            "departments": item["team"].departments,
            "captain": (
                {"name": item["team"].captain.full_name, "email": item["team"].captain.email}
                if item["team"].captain else None
            ),
            "members": [
                {"name": m.full_name, "email": m.email} for m in item["team"].members
            ],
            "challenges": team_challenge_breakdown(item["team"], season),
        }
        for item in ranking
    ]

    db.session.add(
        SeasonResult(
            season=season,
            year=year,
            ranking_json=json.dumps(snapshot),
        )
    )

    if reset:
        BonusChallenge.query.filter(
            BonusChallenge.created_by_team_id.isnot(None)
        ).delete()

        ChallengeCompletion.query.delete()
        TeamMember.query.delete()
        Team.query.delete()

        User.query.filter(User.role != "admin").delete()

    db.session.commit()
