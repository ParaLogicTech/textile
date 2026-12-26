import io

import frappe
from erpnext.manufacturing.doctype.production_plan.test_production_plan import make_bom
from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry as make_work_order_stock_entry
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate
from PIL import Image

COMPANY = "_Test Company"
FABRIC_WAREHOUSE = "_Test Warehouse - _TC"
WIP_WAREHOUSE = "_Test Warehouse 1 - _TC"
FG_WAREHOUSE = "_Test Warehouse 2 - _TC"
REJECTED_WAREHOUSE = "_Test Rejected Warehouse - _TC"

CUSTOMER = "_Test Customer"
OTHER_CUSTOMER = "_Test Customer 1"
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
CHEMICAL = "_Test Textile Chemical"

FABRIC_PRINTER = "_Test Fabric Printer"
PACKAGE_TYPE = "_Test Fabric Roll"


class TextileTestCase(FrappeTestCase):
	"""Has a greige fabric, its ready fabric, a printed design on that, and print processes and process components.
	Each test's changes are rolled back."""

	@classmethod
	def setUpClass(cls):
		# Runs after the class's changes are rolled back
		cls.addClassCleanup(frappe.clear_cache)
		super().setUpClass()

		# New Sales Orders start with these. In the company's currency, they don't need an exchange rate.
		frappe.db.set_default("currency", "INR")
		frappe.db.set_default("selling_price_list", PRICE_LIST)
		frappe.db.set_value("Customer", CUSTOMER, {"default_currency": "INR", "default_price_list": PRICE_LIST})
		frappe.db.set_single_value("Manufacturing Settings", "auto_submit_work_order", 1)
		frappe.db.set_single_value("Fabric Printing Settings", "default_item_group_for_printed_design_item",
			"_Test Item Group")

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
		# An error while starting an order leaves these set for the rest of the request
		for flag in ("skip_print_order_status_update", "skip_pretreatment_order_status_update"):
			self.addCleanup(frappe.flags.pop, flag, None)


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


def make_component_bom(component):
	"""Process components are made from a chemical, one for one"""
	make_item(CHEMICAL, {"item_group": "_Test Item Group", "stock_uom": "Meter", "is_stock_item": 1})
	return make_bom(item=component, raw_materials=[CHEMICAL], rate=1, currency="INR")


def make_coating_warehouse_rule():
	frappe.get_doc({
		"doctype": "Item Default Rule",
		"item_default_rule_name": "_Test Textile Coating Warehouses",
		"company": COMPANY,
		"textile_item_type": "Ready Fabric",
		"default_rm_warehouse": FABRIC_WAREHOUSE,
		"default_coating_fg_warehouse": FG_WAREHOUSE,
	}).insert()


def make_order(doctype, **values):
	return frappe.get_doc({
		"doctype": doctype,
		"company": COMPANY,
		"customer": CUSTOMER,
		"transaction_date": nowdate(),
		"delivery_date": add_days(nowdate(), 7),
		"fabric_warehouse": FABRIC_WAREHOUSE,
		"source_warehouse": FABRIC_WAREHOUSE,
		"wip_warehouse": WIP_WAREHOUSE,
		"fg_warehouse": FG_WAREHOUSE,
		**values,
	})


def add_stock(item_code, qty):
	make_stock_entry(item_code=item_code, target=FABRIC_WAREHOUSE, qty=qty, basic_rate=10)


def produce(order, qty):
	"""Makes this much of each of the order's items"""
	args = None
	if order.doctype == "Print Order":
		args = {"fabric_printer": get_or_insert("Fabric Printer", FABRIC_PRINTER, "printer_name")}

	for work_order in get_work_order_names(order):
		make_work_order_stock_entry(work_order, "Manufacture", qty, auto_submit=True, args=args)

	order.reload()


def get_work_order_names(order):
	return frappe.get_all("Work Order", {frappe.scrub(order.doctype): order.name, "docstatus": 1}, pluck="name")


def pack(packing_slip, qty):
	"""Submits a mapped Packing Slip for one item"""
	packing_slip.package_type = get_or_insert("Package Type", PACKAGE_TYPE, "package_type_name",
		package_uom="Nos", weight_uom="Kg")
	packing_slip.items[0].qty = qty
	# The other row is for returned fabric
	packing_slip.items = packing_slip.items[:1]
	return packing_slip.submit()


def get_or_insert(doctype, name, name_field, **values):
	if not frappe.db.exists(doctype, name):
		frappe.get_doc({"doctype": doctype, name_field: name, **values}).insert()

	return name


def make_internal_customer():
	return get_or_insert("Customer", "_Test Textile Internal Customer", "customer_name",
		customer_group=CUSTOMER_GROUP, customer_type="Company", territory="_Test Territory",
		is_internal_customer=1, represents_company=COMPANY, companies=[{"company": COMPANY}])


def make_design_image(width, height, **values):
	"""Its size is in inches: a design has 10 pixels per inch"""
	content = io.BytesIO()
	Image.new("RGB", (width * 10, height * 10), "red").save(content, "PNG")

	return frappe.get_doc({
		"doctype": "File",
		"file_name": "_test_textile_design.png",
		"content": content.getvalue(),
		**values,
	}).insert().file_url
