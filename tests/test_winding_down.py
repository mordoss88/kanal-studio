"""A channel with a planned end date stops raising low-schedule warnings as the date nears."""
import unittest
from datetime import date
from unittest import mock

import _env  # noqa: F401
from autopilot import runway


class WindingDown(unittest.TestCase):
    def at(self, day, days=3, conf=None):
        with mock.patch.object(runway.store, "channels", return_value={"c": conf or {"ends": "2027-01-07"}}):
            return runway.winding_down("c", date.fromisoformat(day), days)

    def test_warns_until_the_end_is_near(self):
        self.assertFalse(self.at("2027-01-03"))
        self.assertTrue(self.at("2027-01-04"))
        self.assertTrue(self.at("2027-02-01"))

    def test_channel_without_an_end_always_warns(self):
        self.assertFalse(self.at("2027-02-01", conf={"slots": {}}))


if __name__ == "__main__":
    unittest.main()
