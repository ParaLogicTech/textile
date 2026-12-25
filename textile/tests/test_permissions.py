import frappe
from frappe.tests.utils import FrappeTestCase

from textile.utils import get_fabric_item_details, get_rotated_image


class TestPermissions(FrappeTestCase):
	def test_methods_are_for_desk_users(self):
		frappe.is_whitelisted(get_fabric_item_details)

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(get_website_user())
		self.assertRaises(frappe.PermissionError, frappe.is_whitelisted, get_fabric_item_details)
		frappe.is_whitelisted(get_rotated_image)


def get_website_user():
	user = frappe.get_doc({
		"doctype": "User",
		"email": "_test_textile_website_user@example.com",
		"first_name": "_Test Textile Website User",
		"user_type": "Website User",
		"send_welcome_email": 0,
	}).insert(ignore_if_duplicate=True)
	return user.name
