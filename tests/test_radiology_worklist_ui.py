"""Imaging worklist screen: state tabs with counts, the order's patient and procedure, and the server-side
refusal for roles without radiology rights. Presentation only, so these tests read the rendered page and
the context the view supplies."""
from decimal import Decimal

from django.urls import reverse

from radiology import services as rd
from radiology.models import ImagingOrder, ImagingProcedure
from tests.test_clinical_modules import Base


class RadiologyWorklistUITests(Base):
    def setUp(self):
        super().setUp()
        self.us = ImagingProcedure.objects.create(code="US_ABD", name="Abdominal ultrasound", modality="US",
                                                  price=Decimal("2500"), uses_contrast=False)
        self.order = rd.order_imaging(self.doctor, self.enc, self.us, {"indication": "Right upper quadrant pain"})

    def test_radiologist_sees_state_tabs_with_counts_and_the_order(self):
        self.client.force_login(self.radiologist)
        response = self.client.get(reverse("radiology:worklist"))
        self.assertEqual(response.status_code, 200)
        tabs = {tab["code"]: tab for tab in response.context["tabs"]}
        self.assertEqual((tabs["open"]["label"], tabs["open"]["count"]), ("Open", 1))
        self.assertEqual((tabs["ORDERED"]["label"], tabs["ORDERED"]["count"]), ("Ordered", 1))
        self.assertEqual(tabs["RELEASED"]["count"], 0)
        content = response.content.decode()
        self.assertIn("Ann Wanjiru", content)
        self.assertIn("Abdominal ultrasound", content)
        self.assertIn("Right upper quadrant pain", content)
        self.assertIn(reverse("radiology:action", args=[self.order.pk]), content)

    def test_tab_counts_follow_the_search_filter(self):
        self.client.force_login(self.radiologist)
        response = self.client.get(reverse("radiology:worklist"), {"q": "no-such-number"})
        tabs = {tab["code"]: tab for tab in response.context["tabs"]}
        self.assertEqual(tabs["open"]["count"], 0)
        self.assertContains(response, "No orders here.")

    def test_role_without_radiology_rights_gets_403(self):
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("radiology:worklist")).status_code, 403)
