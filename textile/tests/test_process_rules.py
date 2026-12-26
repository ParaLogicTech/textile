import frappe

from textile.fabric_pretreatment.doctype.pretreatment_process_rule.pretreatment_process_rule import (
	get_pretreatment_process_values,
)
from textile.fabric_printing.doctype.print_order.print_order import get_fabric_item_details
from textile.fabric_printing.doctype.print_process_rule.print_process_rule import (
	get_applicable_papers,
	get_print_process_values,
	paper_item_query,
)
from textile.tests.utils import (
	BLEACHING,
	COATED_AND_SOFTENED_PRINT_PROCESS,
	COATED_PRINT_PROCESS,
	COATING,
	DESIZING,
	FABRIC_MATERIAL,
	FABRIC_TYPE,
	PRINT_PROCESS,
	READY_FABRIC,
	SINGEING,
	SOFTENER,
	TextileTestCase,
	make_textile_item,
)


class TestPrintProcessRules(TextileTestCase):
	def test_most_specific_rule_applies(self):
		make_print_rule("All", process_item=PRINT_PROCESS)
		self.assertEqual(get_print_process_values(READY_FABRIC).process_item, PRINT_PROCESS)

		make_print_rule("Material", process_item=COATED_PRINT_PROCESS, fabric_material=FABRIC_MATERIAL)
		self.assertEqual(get_print_process_values(READY_FABRIC).process_item, COATED_PRINT_PROCESS)

		make_print_rule("Material and Type", process_item=PRINT_PROCESS, fabric_material=FABRIC_MATERIAL,
			fabric_type=FABRIC_TYPE)
		self.assertEqual(get_print_process_values(READY_FABRIC).process_item, PRINT_PROCESS)

	def test_other_rules_fill_in_components_the_process_needs(self):
		make_print_rule("All", process_item=COATED_AND_SOFTENED_PRINT_PROCESS, coating_item=COATING,
			softener_item=SOFTENER, coating_item_required=1, softener_item_required=1)
		make_print_rule("Material", process_item=COATED_PRINT_PROCESS, fabric_material=FABRIC_MATERIAL)

		values = get_print_process_values(READY_FABRIC)
		self.assertEqual((values.process_item, values.coating_item), (COATED_PRINT_PROCESS, COATING))
		# The coated process doesn't take a softener
		self.assertIsNone(values.softener_item)

	def test_component_is_cleared_unless_required(self):
		rule = make_print_rule("All", process_item=PRINT_PROCESS, coating_item=COATING)
		self.assertIsNone(rule.coating_item)

	def test_invalid_rules(self):
		self.assertRaisesRegex(frappe.ValidationError, "is not a Print Process", make_print_rule, "Invalid",
			process_item=COATING)
		self.assertRaisesRegex(frappe.ValidationError, "is not a Coating Component", make_print_rule, "Invalid",
			process_item=COATED_PRINT_PROCESS, coating_item_required=1, coating_item=SOFTENER)

		make_print_rule("Material", process_item=PRINT_PROCESS, fabric_material=FABRIC_MATERIAL)
		self.assertRaisesRegex(frappe.ValidationError, "already exists with the same filters", make_print_rule,
			"Duplicate", process_item=PRINT_PROCESS, fabric_material=FABRIC_MATERIAL)

	def test_papers_for_fabric_width(self):
		for width in (60, 62, 70):
			make_paper(f"_Test Textile Paper {width}", width)
		make_paper("_Test Textile Other Paper 62", 62)
		make_paper("_Test Textile Disabled Paper 61", 61, disabled=1)

		def get_papers(fabric_width):
			return [d.name for d in get_applicable_papers("Sublimation Paper", fabric_width)]

		# The narrowest paper that is wider than the fabric
		self.assertCountEqual(get_papers(60), ["_Test Textile Paper 62", "_Test Textile Other Paper 62"])
		self.assertEqual(get_papers(65), ["_Test Textile Paper 70"])
		self.assertEqual(get_papers(70), [])

		items = paper_item_query("Item", "", "name", 0, 20,
			{"process_component": "Sublimation Paper", "fabric_item": READY_FABRIC}, as_dict=True)
		self.assertCountEqual([d.name for d in items], ["_Test Textile Paper 62", "_Test Textile Other Paper 62"])

	def test_fabric_brings_its_process(self):
		sublimation_process = make_textile_item("_Test Textile Sublimation Process", "Print Process", is_stock_item=0,
			sublimation_paper_item_required=1).name
		make_print_rule("All", process_item=sublimation_process)
		make_paper("_Test Textile Paper 62", 62)

		details = get_fabric_item_details(READY_FABRIC)
		self.assertEqual((details.process_item, details.sublimation_paper_item),
			(sublimation_process, "_Test Textile Paper 62"))


class TestPretreatmentProcessRules(TextileTestCase):
	def test_specific_rule_goes_first_and_others_fill_in(self):
		other_singeing_item = make_textile_item("_Test Textile Singeing 2", "Process Component",
			process_component="Singeing").name

		make_pretreatment_rule("All", singeing_item=SINGEING, desizing_item=DESIZING)
		make_pretreatment_rule("Material", singeing_item=other_singeing_item, bleaching_item=BLEACHING,
			fabric_material=FABRIC_MATERIAL)

		values = get_pretreatment_process_values(READY_FABRIC)
		self.assertEqual(
			(values.singeing_item, values.desizing_item, values.bleaching_item),
			(other_singeing_item, DESIZING, BLEACHING),
		)

	def test_rule_can_leave_out_desizing(self):
		make_pretreatment_rule("All", singeing_item=SINGEING, desizing_item=DESIZING)
		make_pretreatment_rule("Material", bleaching_item=BLEACHING, desizing_item_unset=1,
			fabric_material=FABRIC_MATERIAL)

		values = get_pretreatment_process_values(READY_FABRIC)
		self.assertEqual((values.singeing_item, values.bleaching_item), (SINGEING, BLEACHING))
		self.assertIsNone(values.desizing_item)

	def test_invalid_rules(self):
		self.assertRaisesRegex(frappe.ValidationError, "at least one process component", make_pretreatment_rule,
			"Invalid")
		self.assertRaisesRegex(frappe.ValidationError, "is not a Singeing Component", make_pretreatment_rule,
			"Invalid", singeing_item=BLEACHING)

		make_pretreatment_rule("All", singeing_item=SINGEING)
		self.assertRaisesRegex(frappe.ValidationError, "already exists with the same filters",
			make_pretreatment_rule, "Duplicate", singeing_item=SINGEING)


def make_print_rule(name, **values):
	return frappe.get_doc({
		"doctype": "Print Process Rule",
		"print_process_rule_name": f"_Test {name}",
		**values,
	}).insert()


def make_pretreatment_rule(name, **values):
	return frappe.get_doc({
		"doctype": "Pretreatment Process Rule",
		"pretreatment_process_rule_name": f"_Test {name}",
		**values,
	}).insert()


def make_paper(item_code, paper_width, **values):
	return make_textile_item(item_code, "Process Component", process_component="Sublimation Paper",
		paper_width=paper_width, paper_gsm=50, **values)
