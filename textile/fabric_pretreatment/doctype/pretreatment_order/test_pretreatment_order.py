import frappe
from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry as make_work_order_stock_entry

from textile.fabric_pretreatment.doctype.pretreatment_order.pretreatment_order import (
	create_coating_orders,
	create_ready_fabric_bom,
	create_work_order,
	make_delivery_note,
	make_fabric_reconciliation_entry,
	make_packing_slip,
	make_sales_invoice,
	make_sales_order,
	start_pretreatment_order,
	update_status,
)
from textile.tests.utils import (
	BLEACHING,
	CHEMICAL,
	FABRIC_WAREHOUSE,
	FG_WAREHOUSE,
	GREIGE_FABRIC,
	READY_FABRIC,
	REJECTED_WAREHOUSE,
	SINGEING,
	TextileTestCase,
	add_stock,
	get_work_order_names,
	make_coating_warehouse_rule,
	make_component_bom,
	make_fabric,
	make_order,
	make_textile_item,
	pack,
	produce,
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

	def test_produce_deliver_and_bill(self):
		order = make_produced_pretreatment_order(100)
		self.assertEqual((order.production_status, order.packing_status, order.status),
			("Produced", "Not Applicable", "To Deliver"))

		make_delivery_note(order.name).submit()
		order.reload()
		self.assertEqual((order.delivery_status, order.status), ("Delivered", "Completed"))

		invoice = make_sales_invoice(order.name)
		self.assertEqual([(d.item_code, d.qty, d.pretreatment_order) for d in invoice.items],
			[(READY_FABRIC, 100, order.name)])

	def test_deliver_before_packing(self):
		order = make_produced_pretreatment_order(100, packing_slip_required=1)
		self.assertRaisesRegex(frappe.ValidationError, "no packed Sales Orders", make_delivery_note, order.name)

	def test_sales_order_in_another_warehouse(self):
		order = make_pretreatment_order()
		order.submit()

		sales_order = make_sales_order(order.name)
		sales_order.set_warehouse = FABRIC_WAREHOUSE
		sales_order.items[0].warehouse = FABRIC_WAREHOUSE
		self.assertRaisesRegex(frappe.ValidationError, f"Warehouse must be {FG_WAREHOUSE}", sales_order.insert)

	def test_each_step_by_hand(self):
		make_component_bom(BLEACHING)
		order = make_pretreatment_order()
		order.submit()
		self.assertRaisesRegex(frappe.ValidationError, "BOM not created", create_work_order, order.name)

		create_ready_fabric_bom(order.name)
		self.assertRaisesRegex(frappe.ValidationError, "BOM already created", create_ready_fabric_bom, order.name)
		self.assertRaisesRegex(frappe.ValidationError, "create Sales Order first", create_work_order, order.name)

		sales_order = make_sales_order(order.name)
		sales_order.items[0].qty = 60
		sales_order.submit()
		sales_order = make_sales_order(order.name)
		self.assertEqual([d.qty for d in sales_order.items], [40])
		sales_order.submit()

		create_work_order(order.name)
		order.reload()
		self.assertEqual((order.per_ordered, order.per_work_ordered, order.status), (100, 100, "To Produce"))
		self.assertCountEqual(get_work_orders(order), [(READY_FABRIC, 60), (READY_FABRIC, 40)])

	def test_require_packing_after_submit(self):
		order = make_produced_pretreatment_order(100)
		self.assertRaisesRegex(frappe.ValidationError, "no Work Orders to be packed", make_packing_slip, order.name)

		order.packing_slip_required = 1
		order.save()
		order.reload()
		self.assertEqual((order.packing_status, order.status), ("To Pack", "To Deliver"))

		pack(make_packing_slip(order.name), 85)
		order.reload()
		self.assertEqual((order.per_packed, order.packing_status), (85, "To Pack"))

		# Not once it's packed
		order.packing_slip_required = 0
		self.assertRaises(frappe.UpdateAfterSubmitError, order.save)

		rejection = make_fabric_reconciliation_entry(order.name, "Material Transfer")
		self.assertEqual(rejection.items[0].qty, 15)
		rejection.items[0].t_warehouse = REJECTED_WAREHOUSE
		rejection.submit()
		order.reload()
		self.assertEqual((order.per_rejected, order.packing_status), (15, "Packed"))

	def test_no_delivery_after_submit(self):
		order = make_produced_pretreatment_order(100)
		sales_order = frappe.db.get_value("Sales Order Item", {"pretreatment_order": order.name}, "parent")
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "delivery_status"), "To Deliver")

		# As in a new request
		frappe.db.value_cache.clear()
		order.delivery_required = 0
		order.save()
		order.reload()
		self.assertEqual((order.delivery_status, order.status), ("Not Applicable", "Completed"))
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "delivery_status"), "Not Applicable")

	def test_create_coating_orders(self):
		make_coating_warehouse_rule()
		order = make_pretreatment_order()
		order.submit()

		create_coating_orders(order.name)
		coating_order = frappe.get_doc("Coating Order", {"pretreatment_order": order.name})
		self.assertEqual((coating_order.fabric_item, coating_order.qty), (READY_FABRIC, 100))
		self.assertEqual(
			(coating_order.company, coating_order.fabric_warehouse, coating_order.source_warehouse, coating_order.fg_warehouse),
			(order.company, order.fg_warehouse, FABRIC_WAREHOUSE, FG_WAREHOUSE),
		)
		self.assertRaisesRegex(frappe.ValidationError, "No pending Coating Orders", create_coating_orders, order.name)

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


def make_produced_pretreatment_order(qty, **values):
	make_component_bom(BLEACHING)
	for item_code in (GREIGE_FABRIC, BLEACHING, CHEMICAL):
		add_stock(item_code, qty)

	order = make_pretreatment_order(qty=qty, delivery_required=1, **values)
	order.submit()
	start_pretreatment_order(order.name)

	for work_order in get_work_order_names(order):
		make_work_order_stock_entry(work_order, "Material Transfer for Manufacture", qty, auto_submit=True)

	produce(order, qty)
	return order


def get_work_orders(order):
	work_orders = frappe.get_all("Work Order", filters={"pretreatment_order": order.name, "docstatus": 1},
		fields=["production_item", "qty"])
	return [(d.production_item, d.qty) for d in work_orders]
