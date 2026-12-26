import frappe

from textile.fabric_pretreatment.doctype.pretreatment_order.test_pretreatment_order import make_pretreatment_order
from textile.tests.utils import (
	FABRIC_GSM,
	FABRIC_MATERIAL,
	FABRIC_TYPE,
	FABRIC_WIDTH,
	GREIGE_FABRIC,
	PRINTED_DESIGN,
	READY_FABRIC,
	TextileTestCase,
	make_fabric,
	make_textile_item,
)
from textile.utils import get_combined_fabric_items


class TestTextileItems(TextileTestCase):
	def test_weight_and_conversions(self):
		item = frappe.get_doc("Item", READY_FABRIC)

		# 150 g per square meter, 60 inches (1.524 meters) wide
		self.assertEqual((item.net_weight_per_unit, item.weight_uom), (228.6, "Gram"))

		conversions = {(d.from_uom, d.to_uom): (d.from_qty, d.to_qty) for d in item.uom_conversion_graph}
		self.assertAlmostEqual(conversions["Yard", "Meter"][1], 0.9144, places=6)
		self.assertEqual(conversions["Meter", "Square Meter"], (1, 1.524))

		# The conversion follows the width, without a second row
		no_of_rows = len(item.uom_conversion_graph)
		item.fabric_width = 100
		item.set_fabric_conversion_uoms()
		conversions = {(d.from_uom, d.to_uom): d.to_qty for d in item.uom_conversion_graph}
		self.assertAlmostEqual(conversions["Meter", "Square Meter"], 2.54)
		self.assertEqual(len(item.uom_conversion_graph), no_of_rows)

	def test_tariff_number_follows_type_and_gsm(self):
		for item_code, tariff_number in (
			(GREIGE_FABRIC, "5208.1200"),
			(READY_FABRIC, "5208.2200"),
			(PRINTED_DESIGN, "5208.5200"),
		):
			self.assertEqual(frappe.db.get_value("Item", item_code, "customs_tariff_number"), tariff_number)

		light_fabric = make_fabric("_Test Textile Light Fabric", "Greige Fabric", fabric_gsm=80)
		self.assertEqual(light_fabric.customs_tariff_number, "5208.1100")

	def test_printed_design_gets_fabric_details(self):
		item = frappe.get_doc("Item", PRINTED_DESIGN)
		self.assertEqual(
			(item.fabric_material, item.fabric_type, item.fabric_width, item.fabric_gsm),
			(FABRIC_MATERIAL, FABRIC_TYPE, FABRIC_WIDTH, FABRIC_GSM),
		)

	def test_invalid_items(self):
		def assert_invalid(message, textile_item_type, **values):
			with self.subTest(message=message):
				self.assertRaisesRegex(frappe.ValidationError, message,
					make_textile_item, "_Test Textile Invalid Item", textile_item_type, **values)

		fabric = {"fabric_material": FABRIC_MATERIAL, "fabric_width": FABRIC_WIDTH}
		assert_invalid("Fabric Width is required", "Greige Fabric", fabric_material=FABRIC_MATERIAL)
		assert_invalid("Fabric Material is required", "Greige Fabric", fabric_width=FABRIC_WIDTH)
		assert_invalid("must be a Stock Item", "Greige Fabric", is_stock_item=0, **fabric)
		assert_invalid("must be Meter", "Greige Fabric", stock_uom="Yard", **fabric)
		assert_invalid("is not a Greige Fabric", "Ready Fabric", fabric_item=READY_FABRIC, **fabric)
		assert_invalid("Fabric Material does not match", "Ready Fabric", fabric_item=GREIGE_FABRIC,
			fabric_material="Silk", fabric_width=FABRIC_WIDTH)
		assert_invalid("Ready Fabric Item is mandatory", "Printed Design")
		assert_invalid("is not a Ready Fabric", "Printed Design", fabric_item=GREIGE_FABRIC)
		assert_invalid("must not be a Stock Item", "Print Process")
		assert_invalid("Process Component is mandatory", "Process Component")

	def test_fabric_of_an_order_keeps_its_type(self):
		make_pretreatment_order().submit()
		fabric = frappe.get_doc("Item", READY_FABRIC)
		fabric.textile_item_type = "Greige Fabric"
		self.assertRaisesRegex(frappe.ValidationError, "can not change the value of", fabric.save)

	def test_combined_fabric_items(self):
		for item_code in (GREIGE_FABRIC, READY_FABRIC):
			combined = get_combined_fabric_items(item_code)
			self.assertCountEqual(combined.fabric_item_codes, [GREIGE_FABRIC, READY_FABRIC, PRINTED_DESIGN])

		combined = get_combined_fabric_items(READY_FABRIC, combine_greige_ready=False, combine_ready_printed=False)
		self.assertEqual(combined.fabric_item_codes, [READY_FABRIC])
