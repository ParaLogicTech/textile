import frappe
from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice as make_invoice_from_sales_order
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_return

from textile.fabric_pretreatment.doctype.pretreatment_order import pretreatment_order
from textile.fabric_pretreatment.doctype.pretreatment_order.test_pretreatment_order import (
	make_pretreatment_order,
	make_produced_pretreatment_order,
)
from textile.fabric_printing.doctype.print_order import print_order
from textile.fabric_printing.doctype.print_order.test_print_order import make_print_order, make_started_print_order
from textile.tests.utils import (
	BLEACHING,
	GREIGE_FABRIC,
	OTHER_CUSTOMER,
	READY_FABRIC,
	TextileTestCase,
	get_work_order_names,
	make_component_bom,
	make_internal_customer,
	pack,
	produce,
)


class TestSalesOrdersOfOrders(TextileTestCase):
	"""A Sales Order has to match the order it's made from"""

	def test_print_order(self):
		order = make_print_order([{"qty": 100}])
		order.submit()
		print_order.create_design_items_and_boms(order.name)
		draft = make_print_order([{"qty": 100}]).insert()

		def assert_invalid(message, row=None, **values):
			with self.subTest(message=message):
				sales_order = print_order.make_sales_order(order.name)
				sales_order.update(values)
				sales_order.items[0].update(row or {})
				self.assertRaisesRegex(frappe.ValidationError, message, sales_order.insert)

		assert_invalid("Customer does not match", customer=OTHER_CUSTOMER)
		assert_invalid("Item Code does not match", {"item_code": READY_FABRIC})
		assert_invalid("UOM does not match", {"uom": "Yard"})
		assert_invalid("is in draft", {"print_order": draft.name, "print_order_item": draft.items[0].name})

		sales_order = print_order.make_sales_order(order.name)
		sales_order.append("items", frappe.copy_doc(sales_order.items[0]))
		self.assertRaisesRegex(frappe.ValidationError, "Duplicate row 2", sales_order.insert)

		print_order.update_status(order.name, "Closed")
		assert_invalid("is .*Closed")

	def test_pretreatment_order(self):
		order = make_pretreatment_order()
		order.submit()
		draft = make_pretreatment_order().insert()

		def assert_invalid(message, row=None, **values):
			with self.subTest(message=message):
				sales_order = pretreatment_order.make_sales_order(order.name)
				sales_order.update(values)
				sales_order.items[0].update(row or {})
				self.assertRaisesRegex(frappe.ValidationError, message, sales_order.insert)

		assert_invalid("Customer does not match", customer=OTHER_CUSTOMER)
		assert_invalid("Item Code does not match", {"item_code": GREIGE_FABRIC})
		assert_invalid("is in draft", {"pretreatment_order": draft.name})

		pretreatment_order.update_status(order.name, "Closed")
		assert_invalid("is .*Closed")


class TestReturnsAndInvoices(TextileTestCase):
	def setUp(self):
		super().setUp()
		# Mapping a return sets a flag for the request
		self.addCleanup(frappe.flags.pop, "args", None)

	def test_return_print_order(self):
		order = make_started_print_order(100)
		produce(order, 100)
		pack(print_order.make_packing_slip(order.name), 100)
		delivery_note = print_order.make_delivery_note(order.name).submit()
		order.reload()
		self.assertEqual((order.per_delivered, order.status), (100, "Completed"))

		self.make_return(delivery_note)
		order.reload()
		self.assertEqual((order.per_delivered, order.delivery_status, order.status), (0, "To Deliver", "To Deliver"))

	def test_return_pretreatment_order(self):
		order = make_produced_pretreatment_order(100)
		delivery_note = pretreatment_order.make_delivery_note(order.name).submit()
		order.reload()
		self.assertEqual((order.per_delivered, order.status), (100, "Completed"))

		self.make_return(delivery_note)
		order.reload()
		self.assertEqual((order.per_delivered, order.delivery_status, order.status), (0, "To Deliver", "To Deliver"))

	def test_invoice_that_updates_stock(self):
		order = make_produced_pretreatment_order(100)
		sales_order = frappe.db.get_value("Sales Order Item", {"pretreatment_order": order.name}, "parent")

		invoice = make_invoice_from_sales_order(sales_order)
		invoice.update_stock = 1
		invoice.items[0].update({
			"rate": 50,
			"income_account": "Sales - _TC",
			"expense_account": "Cost of Goods Sold - _TC",
			"cost_center": "_Test Cost Center - _TC",
		})
		invoice.submit()
		order.reload()
		self.assertEqual((order.per_delivered, order.delivery_status, order.status), (100, "Delivered", "Completed"))

		invoice.cancel()
		order.reload()
		self.assertEqual((order.per_delivered, order.status), (0, "To Deliver"))

	def make_return(self, delivery_note):
		sales_return = make_sales_return(delivery_note.name)
		self.assertEqual((sales_return.items[0].qty, sales_return.reopen_order), (-100, 1))
		sales_return.submit()


class TestInternalCustomer(TextileTestCase):
	"""Orders for the company itself are produced without a Sales Order, and not delivered"""

	def test_print_order(self):
		customer = make_internal_customer()
		order = make_print_order([{"qty": 100}], customer=customer)
		order.submit()
		self.assertTrue(order.is_internal_customer)

		print_order.start_print_order(order.name)
		order.reload()
		self.assertEqual((order.per_work_ordered, order.delivery_status, order.status),
			(100, "Not Applicable", "To Produce"))
		self.assertFalse(frappe.db.exists("Sales Order Item", {"print_order": order.name}))

		self.assertRaisesRegex(frappe.ValidationError, "against an internal customer",
			print_order.make_sales_order(order.name).insert)

	def test_pretreatment_order(self):
		make_component_bom(BLEACHING)
		order = make_pretreatment_order(customer=make_internal_customer(), delivery_required=1)
		order.submit()
		self.assertFalse(order.delivery_required)

		pretreatment_order.start_pretreatment_order(order.name)
		order.reload()
		self.assertEqual((order.per_work_ordered, order.delivery_status, order.status),
			(100, "Not Applicable", "To Produce"))
		self.assertEqual(len(get_work_order_names(order)), 1)
		self.assertFalse(frappe.db.exists("Sales Order Item", {"pretreatment_order": order.name}))
