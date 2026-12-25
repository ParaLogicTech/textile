import frappe

from textile.fabric_pretreatment.doctype.pretreatment_order.pretreatment_order import (
	start_pretreatment_order,
	update_status,
)
from textile.tests.utils import (
	BLEACHING,
	GREIGE_FABRIC,
	READY_FABRIC,
	SINGEING,
	TextileTestCase,
	make_component_bom,
	make_fabric,
	make_order,
	make_textile_item,
)


class TestPretreatmentOrder(TextileTestCase):
	def test_start_pretreatment_order(self):
		make_component_bom(SINGEING)
		make_component_bom(BLEACHING)

		order = make_pretreatment_order(qty=100, uom="Yard", singeing_item=SINGEING)
		order.submit()
		self.assertEqual((order.status, order.stock_qty), ("Not Started", 91.44))

		start_pretreatment_order(order.name)
		order.reload()
		self.assertEqual((order.status, order.per_ordered, order.per_work_ordered), ("To Produce", 100, 100))

		bom = frappe.get_doc("BOM", order.ready_fabric_bom)
		self.assertEqual(bom.item, READY_FABRIC)
		self.assertEqual([d.item_code for d in bom.items], [GREIGE_FABRIC, SINGEING, BLEACHING])

		self.assertEqual(get_work_orders(order), [(READY_FABRIC, 91.44)])

		# The next order with the same process uses the same BOM
		next_order = make_pretreatment_order(singeing_item=SINGEING)
		next_order.submit()
		self.assertEqual(next_order.ready_fabric_bom, order.ready_fabric_bom)

	def test_consumption_by_fabric_weight(self):
		bleaching_item = make_textile_item("_Test Textile Bleaching By Weight", "Process Component",
			process_component="Bleaching", consumption_by_fabric_weight=1, stock_uom="Gram").name
		make_component_bom(bleaching_item)
		fabric = make_fabric("_Test Textile Greige Fabric 80% Pickup", "Greige Fabric", fabric_per_pickup=80).name

		order = make_pretreatment_order(greige_fabric_item=fabric, bleaching_item=bleaching_item)
		order.submit()

		# 228.6 g of fabric per meter picks up 80%
		row = order.make_ready_fabric_bom().items[1]
		self.assertEqual((row.item_code, row.uom), (bleaching_item, "Gram"))
		self.assertAlmostEqual(row.qty, 182.88)

		# The order sets the greige fabric that the ready fabric is made from
		self.assertEqual(frappe.db.get_value("Item", READY_FABRIC, "fabric_item"), fabric)

	def test_invalid_orders(self):
		silk_fabric = make_fabric("_Test Textile Silk Fabric", "Ready Fabric", fabric_material="Silk").name

		for message, values in (
			("Qty must be greater than 0", {"qty": 0}),
			("Bleaching.* is mandatory for submission", {"bleaching_item": None}),
			("is not a Bleaching Component", {"bleaching_item": SINGEING}),
			("is not a Greige Fabric Item", {"greige_fabric_item": READY_FABRIC}),
			("does not match with Ready Fabric Material", {"ready_fabric_item": silk_fabric}),
		):
			with self.subTest(message=message):
				self.assertRaisesRegex(frappe.ValidationError, message, make_pretreatment_order(**values).submit)

	def test_close_and_reopen(self):
		make_component_bom(BLEACHING)
		order = make_pretreatment_order()
		order.submit()
		start_pretreatment_order(order.name)

		update_status(order.name, "Closed")
		order.reload()
		self.assertEqual((order.status, order.production_status), ("Closed", "Not Applicable"))
		frappe.db.savepoint("before_cancel")
		self.assertRaisesRegex(frappe.ValidationError, "Re-open to cancel", order.cancel)
		frappe.db.rollback(save_point="before_cancel")

		update_status(order.name, "Re-Opened")
		order.reload()
		self.assertEqual((order.status, order.production_status), ("To Produce", "To Produce"))


def make_pretreatment_order(**values):
	return make_order("Pretreatment Order", **{
		"greige_fabric_item": GREIGE_FABRIC,
		"ready_fabric_item": READY_FABRIC,
		"bleaching_item": BLEACHING,
		"qty": 100,
		"uom": "Meter",
		"stock_uom": "Meter",
		**values,
	})


def get_work_orders(order):
	work_orders = frappe.get_all("Work Order", filters={"pretreatment_order": order.name, "docstatus": 1},
		fields=["production_item", "qty"])
	return [(d.production_item, d.qty) for d in work_orders]
