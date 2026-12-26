import frappe
from erpnext.accounts.doctype.pricing_rule.test_pricing_rule import make_item_price

from textile.controllers.textile_order import reassign_customer
from textile.fabric_pretreatment.doctype.pretreatment_order import pretreatment_order
from textile.fabric_pretreatment.doctype.pretreatment_order.test_pretreatment_order import (
	make_produced_pretreatment_order,
)
from textile.fabric_printing.doctype.print_order import print_order
from textile.fabric_printing.doctype.print_order.test_print_order import make_print_order, make_started_print_order
from textile.tests.utils import (
	CUSTOMER,
	OTHER_CUSTOMER,
	PRICE_LIST,
	READY_FABRIC,
	TextileTestCase,
	make_coating_warehouse_rule,
	make_internal_customer,
	pack,
	produce,
)


class TestCustomerReassignment(TextileTestCase):
	def test_print_order(self):
		order = make_started_print_order(100)
		produce(order, 100)
		pack(print_order.make_packing_slip(order.name), 100)
		delivery_note = print_order.make_delivery_note(order.name).insert()

		reassign_customer("Print Order", order.name, OTHER_CUSTOMER)
		order.reload()
		self.assertEqual((order.customer, order.customer_name), (OTHER_CUSTOMER, OTHER_CUSTOMER))
		self.assertTrue(order.title.startswith(OTHER_CUSTOMER))
		self.assert_linked_customers("print_order", order.name, ("Sales Order", "Packing Slip", "Delivery Note"))

		# The order can be completed for the new customer
		delivery_note.reload()
		delivery_note.submit()
		order.reload()
		self.assertEqual((order.delivery_status, order.status), ("Delivered", "Completed"))
		self.assertEqual(print_order.make_sales_invoice(order.name).customer, OTHER_CUSTOMER)

	def test_pretreatment_order(self):
		make_coating_warehouse_rule()
		order = make_produced_pretreatment_order(100)
		pretreatment_order.create_coating_orders(order.name)

		reassign_customer("Pretreatment Order", order.name, OTHER_CUSTOMER)
		order.reload()
		self.assertEqual(order.customer, OTHER_CUSTOMER)
		self.assert_linked_customers("pretreatment_order", order.name, ("Sales Order",))
		self.assertEqual(frappe.db.get_value("Coating Order", {"pretreatment_order": order.name}, "customer"),
			OTHER_CUSTOMER)

	def test_order_cannot_be_reassigned(self):
		order = make_print_order([{"qty": 100}]).insert()
		self.assert_refused("is not submitted", order)

		order.submit()
		self.assert_refused("select a different customer", order, CUSTOMER)
		self.assert_refused("Cannot reassign to an internal customer", order, make_internal_customer())
		self.assertRaisesRegex(frappe.ValidationError, "cannot be reassigned on Coating Order", reassign_customer,
			"Coating Order", order.name, OTHER_CUSTOMER)

	def test_delivered_order(self):
		order = make_produced_pretreatment_order(100)
		delivery_note = pretreatment_order.make_delivery_note(order.name).submit()
		self.assert_refused("submitted Delivery Note already exists", order)

		delivery_note.cancel()
		reassign_customer("Pretreatment Order", order.name, OTHER_CUSTOMER)

	def test_sales_order_with_another_order(self):
		make_item_price(READY_FABRIC, PRICE_LIST, 40)
		orders = []
		sales_order = None
		for _ in range(2):
			order = make_print_order([{"qty": 100}])
			order.submit()
			print_order.create_design_items_and_boms(order.name)
			sales_order = print_order.make_sales_order(order.name, sales_order)
			orders.append(order)

		sales_order.submit()
		self.assert_refused(f"also has items of .*{orders[1].name}", orders[0])

	def assert_refused(self, message, order, customer=OTHER_CUSTOMER):
		with self.subTest(message=message):
			self.assertRaisesRegex(frappe.ValidationError, message, reassign_customer, order.doctype, order.name, customer)
			self.assertEqual(frappe.db.get_value(order.doctype, order.name, "customer"), CUSTOMER)

	def assert_linked_customers(self, link_field, order, doctypes):
		work_orders = frappe.get_all("Work Order", {link_field: order}, ["customer", "customer_name"])
		self.assertTrue(work_orders)
		self.assertEqual({(d.customer, d.customer_name) for d in work_orders}, {(OTHER_CUSTOMER, OTHER_CUSTOMER)})

		for doctype in doctypes:
			names = frappe.get_all(f"{doctype} Item", {link_field: order}, pluck="parent", distinct=True)
			self.assertTrue(names, doctype)
			for d in frappe.get_all(doctype, {"name": ["in", names]}, ["name", "customer", "customer_name"]):
				self.assertEqual((d.customer, d.customer_name), (OTHER_CUSTOMER, OTHER_CUSTOMER), f"{doctype} {d.name}")
