from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from textile.fabric_pretreatment.doctype.pretreatment_order.test_pretreatment_order import (
	make_produced_pretreatment_order,
)
from textile.fabric_pretreatment.report.pretreatment_production_register import pretreatment_production_register
from textile.fabric_printing.doctype.coating_order.test_coating_order import coat, make_coating_order
from textile.fabric_printing.doctype.print_order.print_order import (
	make_delivery_note,
	make_fabric_reconciliation_entry,
	make_packing_slip,
)
from textile.fabric_printing.doctype.print_order.test_print_order import (
	make_and_start_print_order,
	make_started_print_order,
)
from textile.fabric_printing.report.coating_production_register import coating_production_register
from textile.fabric_printing.report.fabric_printing_summary import fabric_printing_summary
from textile.fabric_printing.report.print_production_register import print_production_register
from textile.tests.utils import (
	CHEMICAL,
	COATING,
	COMPANY,
	CUSTOMER,
	FABRIC_MATERIAL,
	READY_FABRIC,
	REJECTED_WAREHOUSE,
	TextileTestCase,
	add_stock,
	make_component_bom,
	pack,
	produce,
)
from textile.textile.doctype.textile_email_digest.textile_email_digest import send_textile_email_digest
from textile.textile.report.fabric_delivery_register import fabric_delivery_register
from textile.textile.report.fabric_ledger import fabric_ledger
from textile.textile.report.fabric_packing_list import fabric_packing_list


class TestProductionRegisters(TextileTestCase):
	def test_print_production_register(self):
		order = make_started_print_order(100)
		produce(order, 60)
		produce(order, 40)

		data = run(print_production_register, print_order=order.name)
		self.assertEqual([d.length for d in data], [60, 40])
		self.assert_area_and_weight(data)

		data = run(print_production_register, print_order=order.name, group_by_1="Group by Print Order", totals_only=1)
		self.assertIn((order.name, 100), [(d.get("print_order"), d.get("length")) for d in data[0].rows])

	def test_pretreatment_production_register(self):
		order = make_produced_pretreatment_order(100)

		data = run(pretreatment_production_register, pretreatment_order=order.name)
		self.assertEqual([(d.ready_fabric, d.length) for d in data], [(READY_FABRIC, 100)])
		self.assert_area_and_weight(data)

	def test_coating_production_register(self):
		make_component_bom(COATING)
		add_stock(READY_FABRIC, 100)
		add_stock(CHEMICAL, 100)
		order = make_coating_order(qty=100)
		order.submit()
		coat(order, 60)
		coat(order, 40)

		data = run(coating_production_register, coating_order=order.name)
		self.assertEqual([d.length for d in data], [60, 40])
		self.assert_area_and_weight(data)

		data = run(coating_production_register, coating_order=order.name, group_by_1="Group by Customer", totals_only=1)
		self.assertIn((CUSTOMER, 100), [(d.get("customer"), d.get("length")) for d in data[0].rows])

	def assert_area_and_weight(self, data):
		# 100 m of 60 inch wide fabric of 150 g per square meter
		self.assertAlmostEqual(sum(d.area for d in data), 152.4, places=2)
		self.assertAlmostEqual(sum(d.net_weight for d in data), 22.86, places=2)


class TestFabricReports(TextileTestCase):
	"""100 m are printed and packed, and 60 m of them delivered"""

	def setUp(self):
		super().setUp()
		self.order = make_started_print_order(100)
		produce(self.order, 100)

		pack(make_packing_slip(self.order.name), 60)
		make_delivery_note(self.order.name).submit()
		pack(make_packing_slip(self.order.name), 40)

	def test_fabric_printing_summary(self):
		data = run(fabric_printing_summary)
		row = next(d for d in data if d.fabric_material == FABRIC_MATERIAL)
		self.assertEqual(
			(row.received_qty, row.ordered_qty, row.produced_qty, row.packed_qty, row.delivered_qty),
			(100, 100, 100, 100, 60),
		)
		self.assertEqual(
			(row.no_of_orders, row.no_of_orders_produced, row.no_of_orders_packed, row.no_of_orders_delivered),
			(1, 1, 1, 1),
		)
		self.assertEqual((row.production_backlog_qty, row.packing_backlog_qty, row.delivery_backlog_qty), (0, 0, 40))
		self.assertEqual(row.most_produced_item, self.order.items[0].item_code)

	def test_fabric_printing_summary_columns(self):
		columns = fabric_printing_summary.execute({"from_date": nowdate(), "to_date": nowdate()})[0]
		fieldnames = {d["label"]: d["fieldname"] for d in columns}
		self.assertEqual(fieldnames["Orders Produced"], "no_of_orders_produced")
		self.assertEqual(fieldnames["Orders Packed"], "no_of_orders_packed")

	def test_fabric_ledger(self):
		data = run(fabric_ledger, item_code=READY_FABRIC)
		self.assertEqual((data[0].entry_type, data[-1].entry_type), ("Opening Stock", "Closing Stock"))

		# The ready fabric and the designs printed on it
		closing = data[-1]
		self.assertEqual((closing.in_qty, closing.out_qty, closing.qty_after_transaction), (100, 60, 40))
		self.assertEqual(closing.packed_qty_after_transaction, 40)

		entries = {d.entry_type for d in data[1:-1]}
		self.assertEqual(entries, {"Fabric Receipt", "Transfer to Production", "Printing", "Packing", "Delivery"})

		data = run(fabric_ledger, item_code=READY_FABRIC, hide_internal_entries=1)
		self.assertEqual([d.entry_type for d in data[1:-1]], ["Fabric Receipt", "Delivery"])

	def test_fabric_ledger_of_rejected_fabric(self):
		frappe.db.set_value("Warehouse", REJECTED_WAREHOUSE, "stock_type", "Rejected")
		order = make_and_start_print_order(50)
		produce(order, 50)
		rejection = make_fabric_reconciliation_entry(order.name, "Material Transfer")
		rejection.items[0].update({"qty": 10, "t_warehouse": REJECTED_WAREHOUSE})
		rejection.submit()

		data = run(fabric_ledger, item_code=READY_FABRIC)
		self.assertEqual([d.out_qty for d in data if d.entry_type == "Wastage"], [10])
		# 40 m of the first order are left, and 50 m were received
		self.assertEqual(data[-1].qty_after_transaction, 80)

	def test_fabric_packing_list(self):
		filters = {"print_order": self.order.name}
		self.assertEqual([d.qty for d in run(fabric_packing_list, **filters)], [40])
		self.assertEqual([d.qty for d in run(fabric_packing_list, show_delivered=1, **filters)], [60, 40])

		data = run(fabric_packing_list, show_delivered=1, group_by_1="Group by Customer", totals_only=1, **filters)
		self.assertIn((CUSTOMER, 100), [(d.get("customer"), d.get("total_qty")) for d in data[0].rows])

		data = run(fabric_packing_list, show_delivered=1, group_by_1="Group by Package", totals_only=1, **filters)
		self.assertCountEqual(
			[(d.print_order, d.customer, d.total_qty) for d in data[0].rows],
			[(self.order.name, CUSTOMER, 60), (self.order.name, CUSTOMER, 40)],
		)

		data = run(fabric_packing_list, show_delivered=1, group_by_1="Group by Design Item", totals_only=1, **filters)
		self.assertEqual(
			[(d.item_code, d.fabric_item, d.total_qty) for d in data[0].rows],
			[(self.order.items[0].item_code, READY_FABRIC, 100)],
		)

	def test_fabric_packing_list_filters(self):
		filters = {"print_order": self.order.name, "show_delivered": 1}
		for values, qtys in (
			({"customer": CUSTOMER, "fabric_item": READY_FABRIC, "fabric_material": FABRIC_MATERIAL}, [60, 40]),
			({"customer": "_Test Customer 1"}, []),
			({"fabric_material": "Silk"}, []),
		):
			with self.subTest(**values):
				self.assertEqual([d.qty for d in run(fabric_packing_list, **filters, **values)], qtys)

	def test_fabric_delivery_register(self):
		data = run(fabric_delivery_register)
		self.assertIn((self.order.name, 60), [(d.get("print_order"), d.get("total_qty")) for d in data])

		self.assertFalse(run(fabric_delivery_register, fabric_material="Silk"))
		data = run(fabric_delivery_register, fabric_item=READY_FABRIC, group_by_1="Group by Transaction", totals_only=1)
		self.assertIn((self.order.name, READY_FABRIC), [(d.get("print_order"), d.get("fabric_item")) for d in data[0].rows])

	def test_email_digest(self):
		make_digest_template()
		digest = frappe.get_single("Textile Email Digest")
		digest.email_template = None
		self.assertRaisesRegex(frappe.ValidationError, "set Email Template first", digest.get_preview_html)

		digest.email_template = "_Test Textile Email Digest"
		email = digest.get_preview_html(date=nowdate())
		self.assertEqual(email["subject"], "100.0 m printed")
		self.assertIn("60.0 m delivered", email["message"])

		# Yesterday, unless a date is given
		self.assertRegex(digest.get_preview_html()["subject"], r"^0(\.0)? m printed$")

	def test_scheduled_email_digest(self):
		make_digest_template()
		digest = frappe.get_single("Textile Email Digest")
		digest.update({
			"enabled": 1,
			"email_template": "_Test Textile Email Digest",
			"recipient_list": "test@example.com\n_test_textile_not_a_user@example.com",
			"send_at_hour_of_the_day": 0,
			"do_not_send_if_no_transaction": 0,
		})
		digest.save()

		with patch.object(frappe, "sendmail") as sendmail:
			send_textile_email_digest()
			self.assertEqual(sendmail.call_args.kwargs["recipients"], ["test@example.com"])

			# Once a day
			send_textile_email_digest()
			sendmail.assert_called_once()


def make_digest_template():
	frappe.get_doc({
		"doctype": "Email Template",
		"name": "_Test Textile Email Digest",
		"subject": "{{ daily_totals.produced_qty }} m printed",
		"response": "{{ daily_totals.delivered_qty }} m delivered",
	}).insert()


def run(report, **filters):
	return report.execute(frappe._dict({
		"company": COMPANY,
		"from_date": add_days(nowdate(), -1),
		"to_date": nowdate(),
		**filters,
	}))[1]
