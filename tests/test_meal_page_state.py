import unittest
from datetime import date, datetime, timedelta, timezone

from flask import Flask

from meal_page_state import build_meal_page_state
from models import Meal, MealComment, MealImageLookupCache, MealVote, db

IMAGE_ID = "4ff2b6bf-1239-4a2b-ade2-73196977b777"
TODAY = date(2026, 6, 8)


class MealPageStateTest(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        self.app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()

        self.curry = Meal(description="Linsencurry")
        self.pasta = Meal(description="Pasta")
        db.session.add_all([self.curry, self.pasta])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def _vote(self, meal, client_id, vote_type, vote_date=TODAY):
        db.session.add(
            MealVote(meal_id=meal.id, client_id=client_id, vote_type=vote_type, date=vote_date)
        )

    def _page(self):
        return {
            "Hauptmensa": [
                {"id": self.curry.id, "description": "Linsencurry"},
                {"id": self.pasta.id, "description": "Pasta"},
                {"id": 0, "description": "Not in the database"},
            ]
        }

    def test_counts_match_the_per_meal_api(self):
        self._vote(self.curry, "a", "up")
        self._vote(self.curry, "b", "up")
        self._vote(self.curry, "c", "down")
        self._vote(self.pasta, "me", "down", vote_date=TODAY - timedelta(days=1))
        self._vote(self.pasta, "me", "up")
        db.session.add(MealComment(meal_id=self.pasta.id, client_id="x", rating="good"))
        db.session.add(MealComment(meal_id=self.pasta.id, client_id="y", rating="bad"))
        db.session.commit()

        state = build_meal_page_state(self._page(), "08.06.2026", "me", TODAY, 3600)

        self.assertEqual(set(state), {self.curry.id, self.pasta.id})
        self.assertEqual(state[self.curry.id]["votes"], {"up": 2, "down": 1})
        self.assertEqual(state[self.pasta.id]["votes"], {"up": 1, "down": 1})
        self.assertFalse(state[self.curry.id]["has_voted"])
        self.assertTrue(state[self.pasta.id]["has_voted"])
        self.assertEqual(state[self.curry.id]["comment_count"], 0)
        self.assertEqual(state[self.pasta.id]["comment_count"], 2)

    def test_has_voted_needs_a_vote_from_today_by_this_client(self):
        self._vote(self.curry, "me", "up", vote_date=TODAY - timedelta(days=1))
        self._vote(self.pasta, "someone-else", "up")
        db.session.commit()

        state = build_meal_page_state(self._page(), "08.06.2026", "me", TODAY, 3600)
        self.assertFalse(state[self.curry.id]["has_voted"])
        self.assertFalse(state[self.pasta.id]["has_voted"])

        state = build_meal_page_state(self._page(), "08.06.2026", None, TODAY, 3600)
        self.assertFalse(state[self.pasta.id]["has_voted"])

    def test_includes_cached_image_lookups_only(self):
        now = datetime.now(timezone.utc)
        db.session.add_all(
            [
                MealImageLookupCache(
                    meal_id=self.curry.id,
                    mensa_name="Hauptmensa",
                    date="08.06.2026",
                    found=True,
                    image_file_id=IMAGE_ID,
                    matched_name="Linsencurry",
                    checked_at=now,
                ),
                MealImageLookupCache(
                    meal_id=self.pasta.id,
                    mensa_name="Hauptmensa",
                    date="08.06.2026",
                    found=False,
                    checked_at=now,
                ),
            ]
        )
        db.session.commit()

        state = build_meal_page_state(self._page(), "08.06.2026", None, TODAY, 3600)
        self.assertEqual(state[self.curry.id]["image"]["Hauptmensa"]["image_file_id"], IMAGE_ID)
        self.assertIsNone(state[self.pasta.id]["image"]["Hauptmensa"])

        state = build_meal_page_state(self._page(), "09.06.2026", None, TODAY, 3600)
        self.assertEqual(state[self.curry.id]["image"], {})

    def test_empty_page(self):
        self.assertEqual(build_meal_page_state({"Hauptmensa": []}, "08.06.2026", "me", TODAY, 60), {})


if __name__ == "__main__":
    unittest.main()
