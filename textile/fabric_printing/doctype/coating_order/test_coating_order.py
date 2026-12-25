import frappe

from textile.fabric_printing.doctype.coating_order.coating_order import (
	make_stock_entry_from_coating_order,
	stop_unstop,
)
from textile.tests.utils import (
	CHEMICAL,
	COATING,
	FG_WAREHOUSE,
	READY_FABRIC,
	SOFTENER,
	TextileTestCase,
	add_stock,
	make_component_bom,
	make_order,
)


class TestCoatingOrder(TextileTestCase):
	def test_coating(self):
		bom = make_component_bom(COATING)
		add_stock(READY_FABRIC, 100)
		add_stock(CHEMICAL, 100)

		order = make_coating_order(qty=100)
		order.submit()
		self.assertEqual((order.status, order.coating_status, order.coating_bom), ("Not Started", "To Coat", bom.name))

		coat(order, 40)
		self.assertEqual((order.status, order.coated_qty, order.per_coated), ("In Process", 40, 40))

		coat(order, 60)
		self.assertEqual((order.status, order.coating_status, order.per_coated), ("Completed", "Coated", 100))

		# The fabric moves to the finished goods warehouse
		coated_qty = frappe.db.get_value("Bin", {"item_code": READY_FABRIC, "warehouse": FG_WAREHOUSE}, "actual_qty")
		self.assertEqual(coated_qty, 100)

	def test_stop_and_reopen(self):
		make_component_bom(COATING)
		order = make_coating_order()
		order.submit()

		self.assertEqual(stop_unstop(order.name, "Stopped"), "Stopped")
		self.assertEqual(frappe.db.get_value("Coating Order", order.name, "coating_status"), "Not Applicable")

		self.assertEqual(stop_unstop(order.name, "Not Started"), "Not Started")
		self.assertEqual(frappe.db.get_value("Coating Order", order.name, "coating_status"), "To Coat")

	def test_qty_in_yards(self):
		order = make_coating_order(qty=100, uom="Yard").insert()
		self.assertEqual(order.stock_qty, 91.44)

	def test_invalid_orders(self):
		for message, values in (
			("Qty must be greater than 0", {"qty": 0}),
			("Coating Item is mandatory", {"coating_item": None}),
			("is not a Coating Component", {"coating_item": SOFTENER}),
			("Default BOM for .* not found", {}),
		):
			with self.subTest(message=message):
				self.assertRaisesRegex(frappe.ValidationError, message, make_coating_order(**values).submit)


def make_coating_order(**values):
	return make_order("Coating Order", **{
		"fabric_item": READY_FABRIC,
		"coating_item": COATING,
		"qty": 100,
		"uom": "Meter",
		"stock_uom": "Meter",
		**values,
	})


def coat(order, qty):
	frappe.get_doc(make_stock_entry_from_coating_order(order.name, qty)).submit()
	order.reload()
