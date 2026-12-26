import frappe
from erpnext.accounts.doctype.pricing_rule.test_pricing_rule import make_item_price

from textile.fabric_pretreatment.doctype.pretreatment_pricing_rule.pretreatment_pricing_rule import (
	get_pretreatment_rate,
	get_pretreatment_rate_breakup,
)
from textile.fabric_printing.doctype.print_pricing_rule.print_pricing_rule import (
	get_printing_rate,
	get_printing_rate_breakup,
)
from textile.overrides.item_details_hooks import get_price_list_rate
from textile.tests.utils import (
	CUSTOMER,
	CUSTOMER_GROUP,
	FABRIC_GSM,
	FABRIC_MATERIAL,
	FABRIC_TYPE,
	FABRIC_WIDTH,
	OTHER_PRICE_LIST,
	PRICE_LIST,
	PRINTED_DESIGN,
	READY_FABRIC,
	TextileTestCase,
)


class PricingRuleTests:
	"""Run for both kinds of pricing rules, which share their code"""

	def test_most_specific_base_rate(self):
		self.make_rule("Base Rate", 100)
		self.assertEqual(self.get_rate(), 100)

		self.make_rule("Base Rate", 110, fabric_type=FABRIC_TYPE)
		self.assertEqual(self.get_rate(), 110)

		# Material goes before type
		self.make_rule("Base Rate", 120, fabric_material=FABRIC_MATERIAL)
		self.assertEqual(self.get_rate(), 120)

		self.make_rule("Base Rate", 130, fabric_material=FABRIC_MATERIAL, fabric_type=FABRIC_TYPE)
		self.assertEqual(self.get_rate(), 130)

		self.make_rule("Base Rate", 999, fabric_material="Silk")
		self.make_rule("Base Rate", 999, price_list=OTHER_PRICE_LIST, fabric_material=FABRIC_MATERIAL)
		self.assertEqual(self.get_rate(), 130)

	def test_additions_apply_before_multipliers(self):
		self.make_rule("Multiply", 1.5)
		self.make_rule("Add/Subtract", 30)
		self.make_rule("Add/Subtract", -10)
		self.make_rule("Base Rate", 100)
		self.assertEqual(self.get_rate(), 180)

	def test_width_and_gsm_limits(self):
		self.make_rule("Base Rate", 100)
		# The limits themselves are included
		self.make_rule("Add/Subtract", 1, fabric_width_lower_limit=FABRIC_WIDTH)
		self.make_rule("Add/Subtract", 2, fabric_width_upper_limit=FABRIC_WIDTH)
		self.make_rule("Add/Subtract", 4, fabric_gsm_lower_limit=FABRIC_GSM - 1, fabric_gsm_upper_limit=FABRIC_GSM + 1)
		self.make_rule("Add/Subtract", 100, fabric_width_lower_limit=FABRIC_WIDTH + 1)
		self.make_rule("Add/Subtract", 100, fabric_gsm_upper_limit=FABRIC_GSM - 1)
		self.make_rule("Add/Subtract", 100, fabric_width_lower_limit=FABRIC_WIDTH, fabric_gsm_upper_limit=FABRIC_GSM - 1)
		self.assertEqual(self.get_rate(), 107)

	def test_customer_groups(self):
		self.make_rule("Base Rate", 100)
		self.make_rule("Base Rate", 90, customer_group="All Customer Groups")
		self.assertEqual(self.get_rate(), 100)
		self.assertEqual(self.get_rate(customer=CUSTOMER), 90)

		self.make_rule("Base Rate", 80, customer_group=CUSTOMER_GROUP)
		self.make_rule("Base Rate", 70, customer_group="_Test Customer Group 1")
		self.assertEqual(self.get_rate(customer=CUSTOMER), 80)

	def test_customer_base_rate(self):
		self.make_rule("Base Rate", 100, fabric_material=FABRIC_MATERIAL)
		self.make_rule("Add/Subtract", 10)

		self.set_customer_values({self.base_rate_field: 50})
		self.assertEqual(self.get_rate(customer=CUSTOMER), 60)
		self.assertEqual(self.get_rate(), 110)

		self.set_customer_values({self.fixed_rate_field: 1})
		self.assertEqual(self.get_rate(customer=CUSTOMER), 50)

	def test_rate_in_another_uom(self):
		self.make_rule("Base Rate", 100)
		self.assertAlmostEqual(self.get_rate(uom="Yard"), 91.44, places=4)

	def test_rate_breakup(self):
		base_rate = self.make_rule("Base Rate", 100)
		multiplier = self.make_rule("Multiply", 2)
		addition = self.make_rule("Add/Subtract", 5)
		make_item_price(READY_FABRIC, PRICE_LIST, 40)

		breakup = self.get_rate_breakup(self.item_code, PRICE_LIST)
		self.assertEqual((breakup.fabric_rate, breakup.rule_rate, breakup.price_list_rate), (40, 210, 250))
		self.assertEqual([d["rule"] for d in breakup.applied_rules], [base_rate.name, addition.name, multiplier.name])

	def test_changed_rule_applies(self):
		rule = self.make_rule("Base Rate", 100)
		self.assertEqual(self.get_rate(), 100)

		rule.value = 120
		rule.save()
		self.assertEqual(self.get_rate(), 120)

		rule.delete()
		self.assertEqual(self.get_rate(), 0)

	def test_invalid_values(self):
		for rule_type, value in (("Add/Subtract", 0), ("Base Rate", -1), ("Multiply", 0)):
			self.assertRaises(frappe.ValidationError, self.make_rule, rule_type, value)

	def make_rule(self, rule_type, value, **values):
		self.no_of_rules = getattr(self, "no_of_rules", 0) + 1

		return frappe.get_doc({
			"doctype": self.doctype,
			frappe.scrub(self.doctype) + "_name": f"_Test Rule {self.no_of_rules}",
			"price_list": PRICE_LIST,
			# Else the site's default customer group is filled in
			"customer_group": "",
			"type": rule_type,
			"value": value,
			**values,
		}).insert()

	def set_customer_values(self, values):
		frappe.db.set_value("Customer", CUSTOMER, values)

	def get_rate(self, **args):
		return self.get_rate_method(self.item_code, PRICE_LIST, **args)


class TestPrintPricingRules(PricingRuleTests, TextileTestCase):
	doctype = "Print Pricing Rule"
	item_code = PRINTED_DESIGN
	base_rate_field = "base_printing_rate"
	fixed_rate_field = "is_fixed_printing_rate"
	get_rate_method = staticmethod(get_printing_rate)
	get_rate_breakup = staticmethod(get_printing_rate_breakup)


class TestPretreatmentPricingRules(PricingRuleTests, TextileTestCase):
	doctype = "Pretreatment Pricing Rule"
	item_code = READY_FABRIC
	base_rate_field = "base_pretreatment_rate"
	fixed_rate_field = "is_fixed_pretreatment_rate"
	get_rate_method = staticmethod(get_pretreatment_rate)
	get_rate_breakup = staticmethod(get_pretreatment_rate_breakup)


class TestPrintedDesignPrice(TextileTestCase):
	def test_with_and_without_customer(self):
		make_item_price(READY_FABRIC, PRICE_LIST, 40)
		for customer_group, rate in (("", 100), (CUSTOMER_GROUP, 80)):
			frappe.get_doc({
				"doctype": "Print Pricing Rule",
				"print_pricing_rule_name": f"_Test Printed Design Rate {rate}",
				"price_list": PRICE_LIST,
				"type": "Base Rate",
				"value": rate,
				"customer_group": customer_group,
			}).insert()

		for values, rate in (
			({}, 140),
			({"quotation_to": "Lead", "party_name": "_Test Lead"}, 140),
			({"quotation_to": "Customer", "party_name": CUSTOMER}, 120),
			({"customer": CUSTOMER}, 120),
		):
			with self.subTest(values=values):
				args = frappe._dict(values, selling_or_buying="selling", uom="Meter")
				self.assertEqual(get_price_list_rate(PRINTED_DESIGN, PRICE_LIST, args), rate)
