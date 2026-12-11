from django.apps import apps
from django.test import TestCase

PERSONAL = {"employee", "employee_id", "emp_id", "first_name", "last_name", "full_name", "surname",
            "manager", "department", "dept", "email", "phone", "citizen_id", "ip", "ip_address", "user_agent"}


class PrivacyTests(TestCase):
    def test_no_personal_columns_in_shop_tables(self):
        for model in apps.get_app_config("shop").get_models():
            cols = {f.column.lower() for f in model._meta.concrete_fields}
            self.assertFalse(cols & PERSONAL, f"{model.__name__} has {cols & PERSONAL}")
