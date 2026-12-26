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
	make_fabric,
	make_order,
	make_textile_item,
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

	def test_coating_item_needs(self):
		"""By fabric weight it needs the fabric's GSM, otherwise a conversion to the fabric's UOM"""
		coating_by_weight = make_textile_item("_Test Textile Coating By Weight", "Process Component",
			process_component="Coating", consumption_by_fabric_weight=1, stock_uom="Gram").name
		coating_in_nos = make_textile_item("_Test Textile Coating In Nos", "Process Component",
			process_component="Coating", stock_uom="Nos").name

		fabric = make_fabric("_Test Textile Fabric Without GSM", "Ready Fabric", fabric_gsm=0).name

		for message, coating_item in (
			(f"Fabric GSM is mandatory for Coating Item .*{coating_by_weight}.* set Fabric GSM in .*{fabric}", coating_by_weight),
			(f"{coating_in_nos}.* is not convertible to UOM .*Meter", coating_in_nos),
		):
			make_component_bom(coating_item)
			with self.subTest(message=message):
				order = make_coating_order(coating_item=coating_item, fabric_item=fabric)
				self.assertRaisesRegex(frappe.ValidationError, message, order.submit)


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
