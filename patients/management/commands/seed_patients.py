"""
Seed the registry with realistic test patients.

    python manage.py seed_patients                       # 50 patients, added as the first superuser
    python manage.py seed_patients --count 20 --seed 7   # 20 patients, a different mix
    python manage.py seed_patients --user reception@hospital.test

Test data only. Do not run this against a live hospital database.

Every patient goes through the normal registration service, so hospital numbers, consent for minors
and duplicate checks behave exactly as they do for reception. A patient that would be an exact
duplicate of an earlier one in the same run is skipped and counted, not forced through.
"""
import random
from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

import rules
from patients import services
from staff.models import User

FEMALE_FIRST = [
    "Amina", "Grace", "Faith", "Mercy", "Esther", "Lilian", "Wanjiru", "Njeri", "Achieng", "Akinyi",
    "Brenda", "Caroline", "Diana", "Eunice", "Fatuma", "Hellen", "Irene", "Janet", "Joyce", "Lucy",
    "Margaret", "Naomi", "Ruth", "Sarah", "Susan", "Winnie",
]
MALE_FIRST = [
    "Brian", "Collins", "Daniel", "Emmanuel", "Felix", "George", "Henry", "Isaac", "James", "Kevin",
    "Lawrence", "Martin", "Nicholas", "Peter", "Samuel", "Tom", "Victor", "Walter", "Dennis", "Edwin",
]
LAST_NAMES = [
    "Otieno", "Kamau", "Wanjiru", "Mwangi", "Odhiambo", "Kipkemboi", "Achieng", "Njoroge", "Mutua",
    "Chebet", "Wekesa", "Kariuki", "Omondi", "Ngugi", "Atieno", "Muthoni", "Rotich", "Kimani", "Maina", "Owino",
]
CONSENT_RELATIONSHIPS = ["MOTHER", "FATHER", "GUARDIAN"]


def _random_phone(rng):
    number = "7" + "".join(rng.choice("0123456789") for _ in range(8))
    return f"+254{number}" if rng.random() < 0.3 else f"0{number}"


def _random_dob(rng, minor):
    today = timezone.localdate()
    if minor:
        age_days = rng.randint(0, 17 * 365 + 364)
    else:
        age_days = rng.randint(18 * 365 + 5, 90 * 365)
    return today - timedelta(days=age_days)


def _random_digits(rng, length=8):
    return "".join(rng.choice("0123456789") for _ in range(length))


class Command(BaseCommand):
    help = "Add realistic test patients through the normal registration service."

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=50, help="How many patients to try to add (default 50).")
        parser.add_argument("--seed", type=int, default=1, help="Random seed. The same seed gives the same patients.")
        parser.add_argument("--user", help="Email of the reception, admin or superuser account to register as.")

    def handle(self, *args, **options):
        actor = self._actor(options["user"])
        rng = random.Random(options["seed"])
        identifier_kinds = list(rules.catalogue("PATIENT_IDENTIFIER_KINDS"))
        sexes = list(rules.catalogue("PATIENT_SEXES"))
        created, skipped = 0, []
        used_ids = set()

        for _ in range(options["count"]):
            sex = rng.choice(sexes)
            first = rng.choice(FEMALE_FIRST if sex == "F" else MALE_FIRST)
            last = rng.choice(LAST_NAMES)
            minor = rng.random() < 0.25
            dob = _random_dob(rng, minor)

            identifiers = []
            roll = rng.random()
            if roll < 0.6:
                identifiers.append(("NATIONAL_ID" if "NATIONAL_ID" in identifier_kinds else identifier_kinds[0],
                                    self._unique(rng, used_ids)))
            elif roll < 0.8 and "BIRTH_CERTIFICATE" in identifier_kinds:
                identifiers.append(("BIRTH_CERTIFICATE", f"BC/{_random_digits(rng, 6)}"))
            elif roll < 0.9 and "PASSPORT" in identifier_kinds:
                identifiers.append(("PASSPORT", f"A{_random_digits(rng, 7)}"))
            # the remaining 10% have no identifier at all, which the registry allows

            phone = _random_phone(rng) if rng.random() < 0.85 else ""

            consent = None
            if minor:
                consent = {
                    "given_by_name": f"{rng.choice(FEMALE_FIRST + MALE_FIRST)} {last}",
                    "relationship": rng.choice(CONSENT_RELATIONSHIPS),
                    "identification": _random_digits(rng),
                }

            label = f"{first} {last} ({dob:%d %b %Y})"
            try:
                patient = services.create_patient(
                    actor, first_name=first, last_name=last, sex=sex, date_of_birth=dob,
                    identifiers=identifiers, phone=phone, consent=consent)
                created += 1
                self.stdout.write(f"  added {patient.hospital_number}  {label}")
            except services.DuplicateFound:
                skipped.append(f"{label}: exact match already in the registry")
            except ValidationError as exc:
                skipped.append(f"{label}: {'; '.join(exc.messages)}")

        self.stdout.write(self.style.SUCCESS(f"\nAdded {created} patients."))
        if skipped:
            self.stdout.write(f"Skipped {len(skipped)}:")
            for line in skipped:
                self.stdout.write(f"  - {line}")

    def _actor(self, email):
        if email:
            user = User.objects.filter(email__iexact=email).first()
            if user is None:
                raise CommandError(f"No user with email {email}.")
            return user
        user = User.objects.filter(is_superuser=True).order_by("pk").first()
        if user is None:
            raise CommandError("Create a superuser first, or pass --user with a reception or admin email.")
        return user

    def _unique(self, rng, used):
        """A national ID not already used in this run or already on record."""
        while True:
            value = _random_digits(rng)
            if value not in used:
                used.add(value)
                return value
