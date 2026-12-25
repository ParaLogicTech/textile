import frappe
from erpnext.stock.doctype.item.test_item import make_item
from frappe.tests.utils import FrappeTestCase

CUSTOMER = "_Test Customer"
CUSTOMER_GROUP = "_Test Customer Group"
PRICE_LIST = "_Test Price List"
OTHER_PRICE_LIST = "_Test Price List 2"

FABRIC_MATERIAL = "Cotton"
FABRIC_TYPE = "Satin"
FABRIC_WIDTH = 60
FABRIC_GSM = 150

GREIGE_FABRIC = "_Test Textile Greige Fabric"
READY_FABRIC = "_Test Textile Ready Fabric"
PRINTED_DESIGN = "_Test Textile Printed Design"

PRINT_PROCESS = "_Test Textile Print Process"
COATED_PRINT_PROCESS = "_Test Textile Coated Print Process"
COATED_AND_SOFTENED_PRINT_PROCESS = "_Test Textile Coated and Softened Print Process"
COATING = "_Test Textile Coating"
SOFTENER = "_Test Textile Softener"
SINGEING = "_Test Textile Singeing"
DESIZING = "_Test Textile Desizing"
BLEACHING = "_Test Textile Bleaching"


class TextileTestCase(FrappeTestCase):
	"""Has a greige fabric, its ready fabric, a printed design on that, and print processes and process components.
	Each test's changes are rolled back."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()

		make_fabric(GREIGE_FABRIC, "Greige Fabric")
		make_fabric(READY_FABRIC, "Ready Fabric", fabric_item=GREIGE_FABRIC)
		make_textile_item(PRINTED_DESIGN, "Printed Design", fabric_item=READY_FABRIC, stock_uom="Meter")

		make_textile_item(PRINT_PROCESS, "Print Process", is_stock_item=0, softener_item_required=1)
		make_textile_item(COATED_PRINT_PROCESS, "Print Process", is_stock_item=0, coating_item_required=1)
		make_textile_item(COATED_AND_SOFTENED_PRINT_PROCESS, "Print Process", is_stock_item=0, coating_item_required=1,
			softener_item_required=1)
		make_textile_item(COATING, "Process Component", process_component="Coating")
		make_textile_item(SOFTENER, "Process Component", process_component="Softener")
		make_textile_item(SINGEING, "Process Component", process_component="Singeing")
		make_textile_item(DESIZING, "Process Component", process_component="Desizing")
		make_textile_item(BLEACHING, "Process Component", process_component="Bleaching")

	def setUp(self):
		frappe.db.savepoint("before_textile_test")
		# A savepoint rollback leaves changed documents and the lists of rules in the cache
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.db.rollback, save_point="before_textile_test")
		self.addCleanup(frappe.set_user, "Administrator")


def make_fabric(item_code, textile_item_type, **values):
	return make_textile_item(item_code, textile_item_type, **{
		"stock_uom": "Meter",
		"fabric_material": FABRIC_MATERIAL,
		"fabric_type": FABRIC_TYPE,
		"fabric_width": FABRIC_WIDTH,
		"fabric_gsm": FABRIC_GSM,
		**values,
	})


def make_textile_item(item_code, textile_item_type, **values):
	return make_item(item_code, {
		"item_group": "_Test Item Group",
		"stock_uom": "Meter",
		"is_stock_item": 1,
		"textile_item_type": textile_item_type,
		**values,
	})
