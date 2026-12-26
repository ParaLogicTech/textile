from unittest.mock import patch

import frappe
from frappe.core.doctype.file.utils import delete_file
from frappe.permissions import add_user_permission
from frappe.tests.utils import FrappeTestCase

from textile.controllers.textile_order import reassign_customer
from textile.fabric_pretreatment.doctype.pretreatment_order import pretreatment_order
from textile.fabric_pretreatment.doctype.pretreatment_order.test_pretreatment_order import make_pretreatment_order
from textile.fabric_pretreatment.doctype.pretreatment_pricing_rule.pretreatment_pricing_rule import (
	get_pretreatment_rate_breakup,
)
from textile.fabric_printing.doctype.coating_order import coating_order
from textile.fabric_printing.doctype.coating_order.test_coating_order import make_coating_order
from textile.fabric_printing.doctype.print_order import print_order
from textile.fabric_printing.doctype.print_order.test_print_order import make_print_order
from textile.fabric_printing.doctype.print_pricing_rule.print_pricing_rule import get_printing_rate_breakup
from textile.tests.utils import (
	COATING,
	COMPANY,
	CUSTOMER,
	OTHER_CUSTOMER,
	PRICE_LIST,
	PRINT_PROCESS,
	PRINTED_DESIGN,
	READY_FABRIC,
	TextileTestCase,
	add_stock,
	make_component_bom,
	make_design_image,
)
from textile.utils import get_fabric_item_details_for_form, get_rotated_image


class TestPermissions(FrappeTestCase):
	def test_methods_are_for_desk_users(self):
		frappe.is_whitelisted(get_fabric_item_details_for_form)

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(get_website_user())
		self.assertRaises(frappe.PermissionError, frappe.is_whitelisted, get_fabric_item_details_for_form)
		frappe.is_whitelisted(get_rotated_image)

	def test_private_images_are_not_for_website_users(self):
		"""Not even their own"""
		user = get_website_user()
		image = frappe.get_doc({
			"doctype": "File",
			"file_name": "_test_textile_private_image.png",
			"content": "private image",
			"is_private": 1,
		}).insert()
		image.db_set("owner", user)

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)
		self.assertRaises(frappe.PermissionError, get_rotated_image, image.file_url)


class TestDeskUserPermissions(TextileTestCase):
	@classmethod
	def setUpClass(cls):
		# Inserting a User commits
		cls.user = get_desk_user()
		super().setUpClass()

	def setUp(self):
		super().setUp()
		self.print_order = make_print_order([{"qty": 100}])
		self.print_order.submit()
		self.pretreatment_order = make_pretreatment_order(delivery_required=1)
		self.pretreatment_order.submit()
		make_component_bom(COATING)
		self.coating_order = make_coating_order()
		self.coating_order.submit()

	def test_orders_need_permission(self):
		for method in (
			print_order.start_print_order,
			print_order.create_design_items_and_boms,
			print_order.create_work_orders,
			print_order.make_fabric_transfer_entry_for_form,
			print_order.make_packing_slip,
			print_order.make_delivery_note,
			print_order.make_sales_invoice,
			print_order.make_customer_fabric_stock_entry,
		):
			self.assert_refused(method, self.print_order.name)

		self.assert_refused(print_order.update_status, self.print_order.name, "Closed")
		self.assert_refused(print_order.close_or_unclose_print_orders, [self.print_order.name], "Closed")
		self.assert_refused(print_order.make_fabric_reconciliation_entry, self.print_order.name, "Material Issue")

		for method in (
			pretreatment_order.start_pretreatment_order,
			pretreatment_order.create_ready_fabric_bom,
			pretreatment_order.create_work_order,
			pretreatment_order.make_packing_slip,
			pretreatment_order.make_delivery_note,
			pretreatment_order.make_sales_invoice,
			pretreatment_order.make_purchase_order,
			pretreatment_order.create_coating_orders,
		):
			self.assert_refused(method, self.pretreatment_order.name)

		self.assert_refused(pretreatment_order.update_status, self.pretreatment_order.name, "Closed")
		self.assert_refused(pretreatment_order.make_fabric_reconciliation_entry, self.pretreatment_order.name,
			"Material Issue")

		self.assert_refused(coating_order.stop_unstop, self.coating_order.name, "Stopped")
		self.assert_refused(coating_order.make_stock_entry_from_coating_order, self.coating_order.name, 10)

	def test_user_permissions_apply(self):
		self.set_roles("Print Sales User", "Pretreatment Sales User")
		for doc in (self.print_order, self.pretreatment_order, self.coating_order):
			self.assertTrue(doc.has_permission("write", user=self.user), doc.doctype)

		add_user_permission("Customer", "_Test Customer 1", self.user, ignore_permissions=True)

		self.assert_refused(print_order.start_print_order, self.print_order.name)
		self.assert_refused(print_order.update_status, self.print_order.name, "Closed")
		self.assert_refused(pretreatment_order.start_pretreatment_order, self.pretreatment_order.name)
		self.assert_refused(pretreatment_order.update_status, self.pretreatment_order.name, "Closed")
		self.assert_refused(coating_order.stop_unstop, self.coating_order.name, "Stopped")

	def test_close_with_submit_permission(self):
		self.set_roles("Print Sales User")
		self.as_user(print_order.update_status, self.print_order.name, "Closed")
		self.assertEqual(self.print_order.db_get("status"), "Closed")

	def test_role_allowed_to_reassign_customer(self):
		frappe.db.set_single_value("Fabric Printing Settings", "role_allowed_to_reassign_customer", "Accounts Manager")
		self.set_roles("Print Sales User")
		with self.assertRaisesRegex(frappe.ValidationError, "do not have permission to reassign"):
			self.as_user(reassign_customer, "Print Order", self.print_order.name, OTHER_CUSTOMER)

		frappe.db.set_single_value("Fabric Printing Settings", "role_allowed_to_reassign_customer", "Print Sales User")
		self.as_user(reassign_customer, "Print Order", self.print_order.name, OTHER_CUSTOMER)
		self.assertEqual(self.print_order.db_get("customer"), OTHER_CUSTOMER)

	def test_work_orders_and_stock_entries_of_orders(self):
		"""Only for the roles that work on that kind of order"""
		add_stock(READY_FABRIC, 100)
		print_order.start_print_order(self.print_order.name, fabric_transfer_qty=100)
		filters = {"print_order": self.print_order.name}

		for doctype, role in (("Work Order", "Manufacturing User"), ("Stock Entry", "Stock User")):
			doc = frappe.get_doc(doctype, filters)
			for roles, allowed in (([role], False), ([role, "Print Production User"], True)):
				with self.subTest(doctype=doctype, roles=roles):
					self.set_roles(*roles)
					self.assertEqual(bool(self.as_user(frappe.get_list, doctype, filters=filters)), allowed)
					self.assertEqual(bool(doc.has_permission("read", user=self.user)), allowed)

	def test_create_work_orders_without_write(self):
		"""Reading the order is enough here: Work Orders check their own permissions"""
		self.set_roles("Packing User", "Manufacturing User")
		self.assertFalse(frappe.has_permission("Print Order", "write", user=self.user))

		# Past the permission check
		with self.assertRaisesRegex(frappe.ValidationError, "Create Items and BOMs first"):
			self.as_user(print_order.create_work_orders, self.print_order.name)

	def test_form_lookups(self):
		lookups = (
			(print_order.get_fabric_item_details_for_form, [READY_FABRIC], "Print Sales User"),
			(print_order.get_fabric_item_defaults_for_form, [COMPANY, READY_FABRIC], "Print Sales User"),
			(print_order.get_default_fabric_warehouse_for_form, [COMPANY, READY_FABRIC], "Print Sales User"),
			(print_order.get_process_item_details_for_form, [PRINT_PROCESS], "Print Sales User"),
			(pretreatment_order.get_fabric_item_details_for_form, [READY_FABRIC], "Pretreatment Sales User"),
			(pretreatment_order.get_fabric_item_defaults_for_form, [COMPANY], "Pretreatment Sales User"),
			(coating_order.get_fabric_item_details_for_form, [READY_FABRIC], "Coating User"),
			(coating_order.get_fabric_item_defaults_for_form, [COMPANY], "Coating User"),
			(coating_order.get_default_coating_bom_for_form, [COATING], "Coating User"),
			(get_fabric_item_details_for_form, [READY_FABRIC], "Item Manager"),
		)
		for method, args, role in lookups:
			with self.subTest(method=f"{method.__module__}.{method.__name__}"):
				self.set_roles()
				self.assert_refused(method, *args)
				self.set_roles(role)
				self.as_user(method, *args)

	def test_rates(self):
		for method, item_code in ((get_printing_rate_breakup, PRINTED_DESIGN), (get_pretreatment_rate_breakup, READY_FABRIC)):
			self.set_roles("Print Sales User")
			self.assert_refused(method, item_code, PRICE_LIST, CUSTOMER)
			# Invoice User reads the pricing rules, Sales User only creates Quotations and Sales Orders
			for role in ("Invoice User", "Sales User"):
				self.set_roles(role)
				self.as_user(method, item_code, PRICE_LIST, CUSTOMER)

	def test_order_dropdowns_ignore_the_given_doctype(self):
		for method in (
			print_order.get_print_orders_to_be_delivered,
			print_order.get_print_orders_to_be_billed,
			pretreatment_order.get_pretreatment_orders_to_be_delivered,
			pretreatment_order.get_pretreatment_orders_to_be_billed,
		):
			self.assert_refused(method, "ToDo", "", "name", 0, 20, {}, as_dict=True)

	def test_private_images_need_read_on_the_order(self):
		image_url = make_design_image(2, 4, is_private=1, attached_to_doctype="Print Order",
			attached_to_name=self.print_order.name)

		# Another File of the same image
		make_design_image(2, 4, is_private=1, attached_to_doctype="Pretreatment Order",
			attached_to_name=self.pretreatment_order.name)

		self.set_roles("Item Manager")
		self.assertEqual(frappe.db.get_value("User", self.user, "user_type"), "System User")
		self.assert_refused(get_rotated_image, image_url, get_path=True)

		# Reading either document is enough
		for role in ("Print Sales User", "Pretreatment Sales User"):
			with self.subTest(role=role):
				self.set_roles(role)
				# Making the rotated copy commits
				with patch.object(frappe.db, "commit"):
					rotated_image_url = self.as_user(get_rotated_image, image_url, get_path=True)
				self.addCleanup(delete_file, rotated_image_url)
				self.assertIn("_rotated", rotated_image_url)

	def set_roles(self, *roles):
		user = frappe.get_doc("User", self.user)
		user.set("roles", [{"role": role} for role in roles])
		user.save()

	def as_user(self, method, *args, **kwargs):
		frappe.set_user(self.user)
		try:
			return method(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def assert_refused(self, method, *args, **kwargs):
		with self.subTest(method=f"{method.__module__}.{method.__name__}"):
			self.assertRaises(frappe.PermissionError, self.as_user, method, *args, **kwargs)


def get_desk_user():
	return frappe.get_doc({
		"doctype": "User",
		"email": "_test_textile_desk_user@example.com",
		"first_name": "_Test Textile Desk User",
		"user_type": "System User",
		"send_welcome_email": 0,
	}).insert(ignore_if_duplicate=True).name


def get_website_user():
	user = frappe.get_doc({
		"doctype": "User",
		"email": "_test_textile_website_user@example.com",
		"first_name": "_Test Textile Website User",
		"user_type": "Website User",
		"send_welcome_email": 0,
	}).insert(ignore_if_duplicate=True)
	return user.name
