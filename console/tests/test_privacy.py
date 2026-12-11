from django.apps import apps
from django.test import TestCase

from shop.tests.test_privacy import PERSONAL


class ConsolePrivacyTests(TestCase):
    def test_no_personal_columns_in_console_tables(self):
        for model in apps.get_app_config("console").get_models():
            cols = {f.column.lower() for f in model._meta.concrete_fields}
            self.assertFalse(cols & PERSONAL, f"{model.__name__} has {cols & PERSONAL}")
