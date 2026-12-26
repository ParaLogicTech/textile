import json

import frappe
from erpnext.accounts.doctype.pricing_rule.test_pricing_rule import make_item_price
from frappe.utils import add_days, nowdate

from textile.fabric_printing.doctype.print_order.print_order import (
	close_or_unclose_print_orders,
	create_design_items_and_boms,
	create_work_orders,
	get_order_defaults_from_customer,
	make_delivery_note,
	make_fabric_reconciliation_entry,
	make_fabric_transfer_entry_for_form,
	make_packing_slip,
	make_sales_invoice,
	make_sales_order,
	start_print_order,
	update_status,
)
from textile.tests.utils import (
	CUSTOMER,
	FABRIC_WAREHOUSE,
	FG_WAREHOUSE,
	GREIGE_FABRIC,
	PRICE_LIST,
	PRINT_PROCESS,
	READY_FABRIC,
	REJECTED_WAREHOUSE,
	SOFTENER,
	WIP_WAREHOUSE,
	TextileTestCase,
	add_stock,
	make_component_bom,
	make_design_image,
	make_order,
	pack,
	produce,
)


class TestPrintOrder(TextileTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("Manufacturing Settings", "overproduction_percentage_for_work_order", 20)

	def test_lengths_with_wastage(self):
		order = make_print_order([
			{"qty": 100, "per_wastage": 20},
			{"qty": 100, "per_wastage": 20, "qty_type": "Fabric Qty"},
			{"qty": 100, "uom": "Yard"},
		])
		order.calculate_totals()

		print_qty, fabric_qty, yards = order.items
		self.assertEqual((print_qty.print_length, print_qty.fabric_length), (100, 125))
		self.assertEqual((fabric_qty.print_length, fabric_qty.fabric_length), (80, 100))
		self.assertEqual((yards.print_length, yards.stock_print_length), (100, 91.44))

		self.assertAlmostEqual(order.total_print_length, 271.44)
		self.assertAlmostEqual(order.total_fabric_length, 316.44)

	def test_panels(self):
		# 45 inches and a gap of 5 are 1.27 meters
		order = make_print_order([
			{"qty": 10, "uom": "Panel", "design_gap": 5, "qty_type": "Fabric Qty"},
			{"qty": 127, "design_gap": 5},
			{"qty": 127},
		])
		order.calculate_totals()

		panels, meters, without_gap = order.items
		# Panels are always a print qty
		self.assertEqual(panels.qty_type, "Print Qty")
		self.assertAlmostEqual(panels.panel_length_meter, 1.27)
		self.assertAlmostEqual(panels.stock_print_length, 12.7)
		self.assertEqual((panels.panel_based_qty, panels.panel_qty), (1, 10))
		self.assertEqual((meters.panel_based_qty, meters.panel_qty), (1, 100))
		self.assertEqual(without_gap.panel_based_qty, 0)

	def test_invalid_orders(self):
		def assert_invalid(message, row=None, **values):
			with self.subTest(message=message):
				order = make_print_order([{"qty": 100, **(row or {})}], **values)
				self.assertRaisesRegex(frappe.ValidationError, message, order.insert)

		assert_invalid("Qty must be greater than 0", {"qty": 0})
		assert_invalid("Image Dimensions cannot be empty", {"design_height": 0})
		assert_invalid("Wastage cannot be greater than", {"per_wastage": 21})
		assert_invalid("is not a Ready Fabric Item", fabric_item=GREIGE_FABRIC)
		assert_invalid("is not a Print Process Item", process_item=SOFTENER)
		assert_invalid("Delivery Date cannot be before Order Date", delivery_date=add_days(nowdate(), -1))

		order = make_print_order([{"qty": 100}], process_item=None)
		self.assertRaisesRegex(frappe.ValidationError, "Process Item is mandatory", order.submit)

	def test_first_order_sets_customer_defaults(self):
		self.assertEqual(get_order_defaults_from_customer(CUSTOMER), {})

		make_print_order([{"qty": 100}], default_uom="Yard", default_gap=2).submit()
		customer_defaults = {
			"default_uom": "Yard",
			"default_length_uom": "Yard",
			"default_qty_type": "Print Qty",
			"default_gap": 2,
		}
		self.assertEqual(get_order_defaults_from_customer(CUSTOMER), customer_defaults)

		# Later orders don't change them
		make_print_order([{"qty": 100}], default_uom="Meter", default_gap=3).submit()
		self.assertEqual(get_order_defaults_from_customer(CUSTOMER), customer_defaults)

	def test_customer_defaults_without_gap(self):
		make_print_order([{"qty": 100}], default_uom="Panel", default_length_uom="Yard").submit()
		self.assertEqual(get_order_defaults_from_customer(CUSTOMER), {
			"default_uom": "Panel",
			"default_length_uom": "Yard",
			"default_qty_type": "Print Qty",
			"default_gap": 0,
		})

		frappe.set_user("Guest")
		self.assertRaises(frappe.PermissionError, get_order_defaults_from_customer, CUSTOMER)

	def test_start_print_order(self):
		add_stock(READY_FABRIC, 200)
		make_item_price(READY_FABRIC, PRICE_LIST, 40)
		make_print_pricing_rule(100)

		order = make_print_order([{"qty": 100, "per_wastage": 20}, {"qty": 50, "design_height": 30}])
		order.submit()
		self.assertEqual(order.status, "Not Started")

		start_print_order(order.name, fabric_transfer_qty=175)
		order.reload()
		self.assertEqual(
			(order.status, order.per_ordered, order.per_work_ordered, order.fabric_transfer_status),
			("To Produce", 100, 100, "Transferred"),
		)
		self.assertTrue(order.items_created)

		design = frappe.get_doc("Item", order.items[0].item_code)
		self.assertEqual((design.textile_item_type, design.fabric_item), ("Printed Design", READY_FABRIC))
		bom_items = [d.item_code for d in frappe.get_doc("BOM", order.items[0].design_bom).items]
		self.assertEqual(bom_items, [READY_FABRIC, PRINT_PROCESS])

		sales_order = frappe.get_doc("Sales Order", {"customer": CUSTOMER, "docstatus": 1, "name": ["in",
			frappe.get_all("Sales Order Item", {"print_order": order.name}, pluck="parent")]})
		# Fabric and printing
		self.assertEqual([(d.qty, d.price_list_rate, d.warehouse) for d in sales_order.items], [
			(100, 140, FG_WAREHOUSE),
			(50, 140, FG_WAREHOUSE),
		])

		work_orders = get_work_orders(order)
		self.assertCountEqual([(d.production_item, d.qty) for d in work_orders], [
			(order.items[0].item_code, 100),
			(order.items[1].item_code, 50),
		])

		transfer = frappe.get_doc("Stock Entry", {"print_order": order.name, "docstatus": 1})
		row = transfer.items[0]
		self.assertEqual(
			(row.item_code, row.qty, row.s_warehouse, row.t_warehouse),
			(READY_FABRIC, 175, FABRIC_WAREHOUSE, WIP_WAREHOUSE),
		)

	def test_each_step_by_hand(self):
		add_stock(READY_FABRIC, 100)
		order = make_print_order([{"qty": 100}])
		order.submit()
		self.assertRaisesRegex(frappe.ValidationError, "Create Items and BOMs first", create_work_orders, order.name)
		self.assertRaisesRegex(frappe.ValidationError, "Create Items and BOMs first",
			make_fabric_transfer_entry_for_form, order.name)

		create_design_items_and_boms(order.name)
		order.reload()
		self.assertTrue(order.items_created)
		self.assertRaisesRegex(frappe.ValidationError, "already created", create_design_items_and_boms, order.name)
		self.assertRaisesRegex(frappe.ValidationError, "create Sales Order first", create_work_orders, order.name)

		sales_order = make_sales_order(order.name)
		sales_order.items[0].qty = 60
		sales_order.submit()
		# The first one is named after the order
		self.assertEqual(sales_order.name, order.name)
		order.reload()
		self.assertEqual(order.per_ordered, 60)

		sales_order = make_sales_order(order.name)
		self.assertEqual([d.qty for d in sales_order.items], [40])
		sales_order.submit()
		order.reload()
		self.assertEqual((order.per_ordered, order.status), (100, "Not Started"))

		create_work_orders(order.name)
		order.reload()
		self.assertEqual((order.per_work_ordered, order.status), (100, "To Produce"))
		self.assertCountEqual([d.qty for d in get_work_orders(order)], [60, 40])

		transfer = make_fabric_transfer_entry_for_form(order.name)
		self.assertEqual([(d.item_code, d.qty) for d in transfer.items], [(READY_FABRIC, 100)])
		transfer.submit()
		order.reload()
		self.assertEqual((order.fabric_transfer_qty, order.fabric_transfer_status), (100, "Transferred"))

		transfer.cancel()
		order.reload()
		self.assertEqual(order.fabric_transfer_qty, 0)
		self.assertNotEqual(order.fabric_transfer_status, "Transferred")

	def test_uploaded_designs_become_rows(self):
		order = make_print_order([{"qty": 100}], default_qty=20, default_uom="Meter", default_gap=5,
			default_qty_type="Print Qty", default_length_uom="Meter")
		order.insert()
		image_url = make_design_image(50, 40, attached_to_doctype="Print Order", attached_to_name=order.name)

		order.on_upload_complete()
		row = order.items[1]
		self.assertEqual((row.design_image, row.design_width, row.design_height), (image_url, 50, 40))
		self.assertEqual((row.qty, row.uom, row.design_gap), (20, "Meter", 5))

		# Once per image
		order.on_upload_complete()
		self.assertEqual(len(order.items), 2)

	def test_cancel(self):
		order = make_print_order([{"qty": 100}])
		order.submit()
		order.cancel()
		order.reload()
		self.assertEqual((order.status, order.production_status, order.delivery_status),
			("Cancelled", "Not Applicable", "Not Applicable"))

	def test_produce_pack_deliver_and_bill(self):
		order = make_started_print_order(100)

		produce(order, 60)
		self.assertEqual((order.per_produced, order.production_status, order.packing_status),
			(60, "To Produce", "To Pack"))
		produce(order, 40)
		self.assertEqual((order.production_status, order.status), ("Produced", "To Deliver"))

		self.assertRaisesRegex(frappe.ValidationError, "no packed Sales Orders", make_delivery_note, order.name)

		pack(make_packing_slip(order.name), 60)
		order.reload()
		self.assertEqual((order.per_packed, order.packing_status), (60, "To Pack"))

		# Only what is packed
		delivery_note = make_delivery_note(order.name)
		self.assertEqual([d.qty for d in delivery_note.items], [60])
		delivery_note.submit()
		order.reload()
		self.assertEqual((order.per_delivered, order.delivery_status), (60, "To Deliver"))

		packing_slip = make_packing_slip(order.name)
		self.assertEqual(packing_slip.items[0].qty, 40)
		pack(packing_slip, 40)
		make_delivery_note(order.name).submit()
		order.reload()
		self.assertEqual((order.packing_status, order.delivery_status, order.status),
			("Packed", "Delivered", "Completed"))

		invoice = make_sales_invoice(order.name)
		self.assertCountEqual([(d.qty, d.rate, d.print_order) for d in invoice.items], [
			(60, 140, order.name),
			(40, 140, order.name),
		])

	def test_shrinkage_and_rejection(self):
		order = make_started_print_order(100)
		produce(order, 100)
		pack(make_packing_slip(order.name), 85)

		rejection = make_fabric_reconciliation_entry(order.name, "Material Transfer")
		rejection.items[0].update({"qty": 10, "t_warehouse": REJECTED_WAREHOUSE})
		rejection.submit()
		order.reload()
		self.assertEqual((order.per_rejected, order.packing_status), (10, "To Pack"))

		# What is left
		shrinkage = make_fabric_reconciliation_entry(order.name, "Material Issue")
		self.assertEqual(shrinkage.items[0].qty, 5)
		shrinkage.submit()
		order.reload()
		self.assertEqual((order.per_shrinked, order.per_packed, order.packing_status), (5, 85, "Packed"))

	def test_not_enough_fabric(self):
		order = make_print_order([{"qty": 100}])
		order.submit()
		self.assertRaisesRegex(frappe.ValidationError, "Not enough Ready Fabric", start_print_order, order.name,
			fabric_transfer_qty=100)

	def test_repeat_order_uses_the_same_design_item_and_bom(self):
		design_image = make_design_image(width=50, height=45)
		row = {"qty": 100, "design_image": design_image, "design_width": 0, "design_height": 0}

		first_order = make_print_order([row])
		first_order.submit()
		self.assertEqual((first_order.items[0].design_width, first_order.items[0].design_height), (50, 45))
		start_print_order(first_order.name)
		first_order.reload()

		repeat_order = make_print_order([row])
		repeat_order.submit()
		self.assertTrue(repeat_order.items_created)
		self.assertEqual(
			(repeat_order.items[0].item_code, repeat_order.items[0].design_bom),
			(first_order.items[0].item_code, first_order.items[0].design_bom),
		)

		# Another process needs another BOM
		make_component_bom(SOFTENER)
		other_order = make_print_order([row], softener_item=SOFTENER)
		other_order.submit()
		self.assertEqual(other_order.items[0].item_code, first_order.items[0].item_code)
		self.assertFalse(other_order.items[0].design_bom)

	def test_component_without_bom(self):
		order = make_print_order([{"qty": 100}], softener_item=SOFTENER)
		order.submit()
		self.assertRaisesRegex(frappe.ValidationError, "does not have a Default BOM", start_print_order, order.name)

	def test_sales_order_in_another_warehouse(self):
		order = make_print_order([{"qty": 100}])
		order.submit()
		order._create_design_items_and_boms()

		sales_order = make_sales_order(order.name)
		sales_order.set_warehouse = FABRIC_WAREHOUSE
		sales_order.items[0].warehouse = FABRIC_WAREHOUSE
		self.assertRaisesRegex(frappe.ValidationError, f"Warehouse must be {FG_WAREHOUSE}", sales_order.insert)

	def test_close_and_reopen(self):
		order = make_print_order([{"qty": 100}])
		order.submit()
		start_print_order(order.name)

		update_status(order.name, "Closed")
		order.reload()
		self.assertEqual((order.status, order.production_status), ("Closed", "Not Applicable"))
		self.assertEqual([d.status for d in get_work_orders(order)], ["Stopped"])
		frappe.db.savepoint("before_cancel")
		self.assertRaisesRegex(frappe.ValidationError, "Re-open to cancel", order.cancel)
		frappe.db.rollback(save_point="before_cancel")

		update_status(order.name, "Re-Opened")
		order.reload()
		self.assertEqual((order.status, order.production_status), ("To Produce", "To Produce"))
		self.assertNotIn("Stopped", [d.status for d in get_work_orders(order)])

	def test_close_from_the_list(self):
		orders = [make_print_order([{"qty": 100}]).submit() for _ in range(2)]
		names = json.dumps([d.name for d in orders])

		close_or_unclose_print_orders(names, "Closed")
		self.assertEqual([d.db_get("status") for d in orders], ["Closed", "Closed"])
		self.assertRaisesRegex(frappe.ValidationError, "is Closed", start_print_order, orders[0].name)

		close_or_unclose_print_orders(names, "Re-Opened")
		self.assertEqual([d.db_get("status") for d in orders], ["Not Started", "Not Started"])


def make_print_order(items, **values):
	return make_order("Print Order", **{
		"fabric_item": READY_FABRIC,
		"process_item": PRINT_PROCESS,
		"items": [{
			"design_name": f"_Test Design {idx}",
			"design_width": 50,
			"design_height": 45,
			"uom": "Meter",
			"qty_type": "Print Qty",
			"length_uom": "Meter",
			"stock_uom": "Meter",
			**row,
		} for idx, row in enumerate(items, start=1)],
		**values,
	})


def make_started_print_order(qty):
	make_item_price(READY_FABRIC, PRICE_LIST, 40)
	make_print_pricing_rule(100)
	return make_and_start_print_order(qty)


def make_and_start_print_order(qty):
	add_stock(READY_FABRIC, qty)
	order = make_print_order([{"qty": qty}], packing_slip_required=1)
	order.submit()
	start_print_order(order.name, fabric_transfer_qty=qty)
	order.reload()
	return order


def make_print_pricing_rule(base_rate):
	frappe.get_doc({
		"doctype": "Print Pricing Rule",
		"print_pricing_rule_name": "_Test Print Order Rate",
		"price_list": PRICE_LIST,
		"type": "Base Rate",
		"value": base_rate,
		"customer_group": "",
	}).insert()


def get_work_orders(order):
	return frappe.get_all("Work Order", filters={"print_order": order.name, "docstatus": 1},
		fields=["name", "production_item", "qty", "status"])
