"""Batch-load the per-meal data the index page shows next to each meal.

The page used to request vote counts, comment counts and cached image lookups
with one API call per meal after loading (about four requests per meal). This
module loads the same data for all meals on the page in a few grouped queries,
so the counts can be rendered into the HTML directly.
"""

from sqlalchemy import func

from meal_image_lookup_cache import get_cached_meal_image_results
from models import MealComment, MealVote, db


def collect_meal_ids(meals_by_mensa):
    return sorted(
        {
            meal["id"]
            for meals in meals_by_mensa.values()
            for meal in meals
            if meal.get("id")
        }
    )


def build_meal_page_state(
    meals_by_mensa,
    selected_date,
    client_id,
    today,
    negative_lookup_ttl_seconds,
):
    """Return {meal_id: state} for every meal on the page that exists in the DB.

    state = {
        "votes": {"up": int, "down": int},
        "has_voted": bool,          # the client voted for this meal today
        "comment_count": int,
        "image": {mensa: payload or None},  # only mensas with a usable cache entry
    }
    """
    meal_ids = collect_meal_ids(meals_by_mensa)
    if not meal_ids:
        return {}

    state = {
        meal_id: {
            "votes": {"up": 0, "down": 0},
            "has_voted": False,
            "comment_count": 0,
            "image": {},
        }
        for meal_id in meal_ids
    }

    vote_rows = (
        db.session.query(MealVote.meal_id, MealVote.vote_type, func.count(MealVote.id))
        .filter(MealVote.meal_id.in_(meal_ids))
        .group_by(MealVote.meal_id, MealVote.vote_type)
        .all()
    )
    for meal_id, vote_type, count in vote_rows:
        if vote_type in ("up", "down"):
            state[meal_id]["votes"][vote_type] = count

    if client_id:
        voted_rows = (
            db.session.query(MealVote.meal_id)
            .filter(
                MealVote.meal_id.in_(meal_ids),
                MealVote.client_id == client_id,
                MealVote.date == today,
            )
            .all()
        )
        for (meal_id,) in voted_rows:
            state[meal_id]["has_voted"] = True

    comment_rows = (
        db.session.query(MealComment.meal_id, func.count(MealComment.id))
        .filter(MealComment.meal_id.in_(meal_ids))
        .group_by(MealComment.meal_id)
        .all()
    )
    for meal_id, count in comment_rows:
        state[meal_id]["comment_count"] = count

    for mensa_name, meals in meals_by_mensa.items():
        mensa_meal_ids = collect_meal_ids({mensa_name: meals})
        cached_images = get_cached_meal_image_results(
            mensa_meal_ids,
            mensa_name,
            selected_date,
            negative_lookup_ttl_seconds,
        )
        for meal_id, payload in cached_images.items():
            state[meal_id]["image"][mensa_name] = payload

    return state
