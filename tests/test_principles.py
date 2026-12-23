"""
Enforces the rules that govern the whole codebase:
  1. Rules live only in rules/. No role, capability or chart id is written as a literal elsewhere.
  2. Every model that is a feature has at least one declared chart, and each chart has a builder.
"""
import re
from pathlib import Path

from django.apps import apps
from django.test import SimpleTestCase

import rules
from dashboards.charts import BUILDERS
from dashboards.views import ADMIN_LAYOUT
from rules import Cap, Role

PROJECT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {"rules", "migrations", "tests", "venv", ".venv", "staticfiles", "static", "__pycache__"}
FEATURE_APPS = ["staff", "clocking", "core", "triage", "billing", "doctors_portal", "lab", "pharmacy", "radiology", "wards", "maternity", "nursing", "surgery", "claims"]


def _literal_pattern():
    values = [v for k, v in vars(Role).items() if k.isupper()]
    values += [v for k, v in vars(Cap).items() if k.isupper()]
    escaped = "|".join(re.escape(v) for v in values)
    return re.compile(r"""["'](%s)["']""" % escaped)


class RulesLiveInOneFileTests(SimpleTestCase):
    def test_no_role_or_capability_literals_outside_rules(self):
        pattern = _literal_pattern()
        offenders = []
        for path in PROJECT.rglob("*"):
            if path.suffix not in {".py", ".html"}:
                continue
            if any(part in SKIP_DIRS for part in path.relative_to(PROJECT).parts):
                continue
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if pattern.search(line):
                    offenders.append(f"{path.relative_to(PROJECT)}:{lineno}: {line.strip()}")
        self.assertEqual(offenders, [], "Rules must be read from rules/, not written inline:\n" + "\n".join(offenders))

    def test_rules_module_is_data_only(self):
        source = (PROJECT / "rules" / "rules.py").read_text(encoding="utf-8")
        import ast
        tree = ast.parse(source)
        for node in tree.body:
            self.assertNotIsInstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.If, ast.For),
                                     "rules/rules.py must contain data only (classes and assignments).")


# Configuration rows, not feature records. They hold a secret or a single setting, so they have no chart.
# NoteTemplate is a catalogue of starting text, not activity, so it has no statistics.
NOT_FEATURE_MODELS = {"core.MailCredential", "patients.PatientNumberCounter", "billing.ReceiptCounter",
                      "doctors_portal.NoteTemplate",
                      "pharmacy.StockUnit", "lab.LabPanel", "lab.LabReferenceRange",
                      "maternity.LabourBed", "maternity.DeliveryPrice"}


class ChartCoverageTests(SimpleTestCase):
    def test_every_feature_model_has_a_declared_chart(self):
        missing = []
        for label in FEATURE_APPS:
            for model in apps.get_app_config(label).get_models():
                key = f"{model._meta.app_label}.{model.__name__}"
                if key in NOT_FEATURE_MODELS or model.__name__.startswith("Historical"):
                    continue  # simple-history change tables are generated, not features
                if not rules.charts_for(key):
                    missing.append(key)
        self.assertEqual(missing, [], f"Models without a chart: {missing}")

    def test_every_declared_chart_has_a_builder(self):
        self.assertEqual(sorted(rules.declared_chart_ids() - set(BUILDERS)), [])

    def test_every_declared_chart_appears_on_the_admin_dashboard(self):
        on_page = {cid for _, ids in ADMIN_LAYOUT for cid in ids}
        self.assertEqual(sorted(rules.declared_chart_ids() - on_page), [])

    def test_declared_models_exist(self):
        for key in rules.declared_models():
            app_label, name = key.split(".")
            self.assertIsNotNone(apps.get_model(app_label, name), key)
