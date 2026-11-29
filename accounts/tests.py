from django.test import TestCase
from django.urls import reverse

from .models import User


class RoleRouterTest(TestCase):
	def test_login_sends_volunteer_to_volunteer_dashboard(self):
		User.objects.create_user(
			username="volunteer-dashboard",
			password="test-pass-123",
			role=User.Role.VOLUNTEER,
		)

		response = self.client.post(
			reverse("accounts:login"),
			{"username": "volunteer-dashboard", "password": "test-pass-123"},
			follow=True,
		)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.redirect_chain[-1][0], reverse("events:dashboard"))

	def test_warden_is_sent_to_event_management_dashboard(self):
		User.objects.create_user(
			username="warden-dashboard",
			password="test-pass-123",
			role=User.Role.WARDEN,
		)
		self.client.login(username="warden-dashboard", password="test-pass-123")

		response = self.client.get(reverse("accounts:role_router"))

		self.assertRedirects(response, reverse("events:event_list"))

	def test_volunteer_navigation_shows_portal_links_not_public_enrolment(self):
		User.objects.create_user(
			username="volunteer-nav",
			password="test-pass-123",
			role=User.Role.VOLUNTEER,
		)
		self.client.login(username="volunteer-nav", password="test-pass-123")

		response = self.client.get(reverse("events:dashboard"))

		self.assertContains(response, "My Dashboard")
		self.assertContains(response, "My Profile")
		self.assertContains(response, "Events")
		self.assertNotContains(response, ">Enrolment</a>")

	def test_sdm_dc_is_sent_to_event_management_dashboard(self):
		User.objects.create_user(
			username="sdm-dashboard",
			password="test-pass-123",
			role=User.Role.SDM_DC,
		)
		self.client.login(username="sdm-dashboard", password="test-pass-123")

		response = self.client.get(reverse("accounts:role_router"))

		self.assertRedirects(response, reverse("events:event_list"))
