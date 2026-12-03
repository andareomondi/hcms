from decimal import Decimal
from types import SimpleNamespace
from django.test import SimpleTestCase
from nursing.news import news2


def obs(**kw):
    base = dict(respiratory_rate=None, spo2_percent=None, systolic_mmhg=None, pulse_bpm=None, temperature_c=None)
    base.update(kw)
    return SimpleNamespace(**base)


class News2Tests(SimpleTestCase):
    def test_normal_obs_score_zero_and_complete(self):
        r = news2(obs(respiratory_rate=16, spo2_percent=97, systolic_mmhg=120, pulse_bpm=75,
                      temperature_c=Decimal("36.8")))
        self.assertEqual((r["score"], r["band"], r["complete"]), (0, "Low", True))

    def test_high_score_bands_as_high(self):
        r = news2(obs(respiratory_rate=26, spo2_percent=90, systolic_mmhg=95, pulse_bpm=135,
                      temperature_c=Decimal("39.5")))
        self.assertEqual(r["score"], 3 + 3 + 2 + 3 + 2)
        self.assertEqual(r["band"], "High")

    def test_single_red_score_is_low_medium(self):
        r = news2(obs(respiratory_rate=16, spo2_percent=97, systolic_mmhg=120, pulse_bpm=75,
                      temperature_c=Decimal("34.5")))
        self.assertEqual((r["score"], r["band"]), (3, "Low-medium"))

    def test_missing_vital_marks_incomplete(self):
        r = news2(obs(respiratory_rate=16, spo2_percent=97, systolic_mmhg=120, pulse_bpm=None,
                      temperature_c=Decimal("36.8")))
        self.assertFalse(r["complete"])
        self.assertIn("pulse_bpm", r["missing"])

    def test_medium_band(self):
        r = news2(obs(respiratory_rate=22, spo2_percent=94, systolic_mmhg=105, pulse_bpm=115,
                      temperature_c=Decimal("36.8")))
        self.assertEqual((r["score"], r["band"]), (2 + 1 + 1 + 2, "Medium"))
