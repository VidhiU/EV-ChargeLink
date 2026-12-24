import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.auth import DriverSignup, normalize_account_email
from app.schemas import PasswordLogin


class DriverRegistrationTests(unittest.TestCase):
    def test_registration_is_available_outside_development(self):
        with patch.dict(os.environ, {"APP_ENV": "production"}):
            signup = DriverSignup(display_name=" Sample Driver ", email="Driver.Test@EXAMPLE.COM",
                                  password="sample-password-2026")
            self.assertEqual(signup.display_name, "Sample Driver")
            self.assertEqual(signup.email, "driver.test@example.com")
            self.assertEqual(normalize_account_email("DRIVER.TEST@example.com"), signup.email)

    def test_invalid_email_and_short_password(self):
        with self.assertRaises(ValidationError):
            DriverSignup(display_name="Sample Driver", email="not-an-email", password="sample-password-2026")
        with self.assertRaises(ValidationError):
            DriverSignup(display_name="Sample Driver", email="driver@example.com", password="short")

    def test_synthetic_email_allowed_only_in_development(self):
        data = {"display_name": "Sample Driver", "email": "driver.sample@example.test", "password": "sample-password-2026"}
        with patch.dict(os.environ, {"APP_ENV": "development"}):
            self.assertEqual(DriverSignup(**data).email, data["email"])
        with patch.dict(os.environ, {"APP_ENV": "production"}):
            with self.assertRaises(ValidationError):
                DriverSignup(**data)

    def test_driver_password_login(self):
        login = PasswordLogin(role="driver", email="driver@example.com", password="sample-password-2026")
        self.assertEqual(login.role, "driver")


if __name__ == "__main__":
    unittest.main()
