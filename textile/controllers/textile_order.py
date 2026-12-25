import frappe
from erpnext.accounts.party import validate_party_frozen_disabled
from erpnext.selling.doctype.customer.customer import is_internal_company_customer
from erpnext.stock.doctype.batch.batch import validate_batch_no
from erpnext.stock.get_item_details import get_bin_details, is_item_uom_convertible
from erpnext.utilities.transaction_base import TransactionBase
from frappe import _
from frappe.model.document import get_controller
from frappe.model.utils import get_fetch_values
from frappe.utils import cint, clean_whitespace, cstr, flt, getdate

from textile.utils import gsm_to_grams, validate_textile_item


class TextileOrder(TransactionBase):
	# Set by order classes that allow reassigning their customer: the field that links other documents to the
	# order, and the settings DocType that holds the role allowed to reassign
	customer_reassignment_link_field = None
	customer_reassignment_settings = None

	def set_fabric_title(self, fabric_material, qty):
		fabric_material_abbr = None
		if fabric_material:
			fabric_material_abbr = frappe.get_cached_value("Fabric Material", fabric_material, "abbreviation")

		customer_name = cstr(self.customer_name or self.customer)
		customer_name = customer_name[:20]

		self.title = "{0} {1} {2} m".format(
			customer_name,
			fabric_material_abbr or "Xx",
			cint(flt(qty, 0)),
		)

	def clean_remarks(self):
		fields = ["remarks", "notes", "po_no"]
		for f in fields:
			if self.meta.has_field(f):
				self.set(f, clean_whitespace(self.get(f)))

	def validate_dates(self):
		self.validate_delivery_date()

		if self.get("po_date") and self.get("delivery_date") and getdate(self.delivery_date) < getdate(self.po_date):
			frappe.throw(_("Planned Delivery Date cannot be before Customer's Purchase Order Date"))

		if self.get("planned_end_date") and getdate(self.planned_end_date) < getdate(self.transaction_date):
			frappe.throw(_("Planned End Date cannot be before Order Date"))

	def validate_delivery_date(self):
		if not self.meta.has_field("delivery_date"):
			return

		if self.meta.has_field("items"):
			items_meta = frappe.get_meta(self.meta.get_field("items").options)
			has_item_wise_delivery_date = items_meta.has_field("delivery_date")
		else:
			has_item_wise_delivery_date = False

		# Set delivery date from items
		if has_item_wise_delivery_date:
			item_delivery_dates = [getdate(d.delivery_date) for d in self.get("items") if d.delivery_date]
			max_item_delivery_date = max(item_delivery_dates) if item_delivery_dates else None

			if max_item_delivery_date and (not self.delivery_date or getdate(self.delivery_date) != max_item_delivery_date):
				self.delivery_date = max_item_delivery_date

		# Validate parent delivery date
		if self.get("delivery_date"):
			if getdate(self.delivery_date) < getdate(self.transaction_date):
				frappe.throw(_("Planned Delivery Date cannot be before Order Date"))

		# Validate items delivery date
		if has_item_wise_delivery_date:
			for d in self.get("items"):
				if not d.delivery_date and self.delivery_date:
					d.delivery_date = self.delivery_date

				if d.delivery_date and getdate(d.delivery_date) < getdate(self.transaction_date):
					frappe.throw(_("Row #{0}: Planned Delivery Date cannot be before Order Date").format(d.idx))

	def validate_customer(self):
		if self.get("customer"):
			validate_party_frozen_disabled("Customer", self.customer)

		self.validate_is_internal_customer()

	def validate_is_internal_customer(self):
		if self.meta.has_field("is_internal_customer"):
			self.is_internal_customer = is_internal_company_customer(self.customer, self.company)

			if self.is_internal_customer:
				if self.meta.has_field("delivery_required"):
					self.delivery_required = 0
				if self.meta.has_field("is_fabric_provided_by_customer"):
					self.is_fabric_provided_by_customer = 0

	def validate_pretreatment_order(self):
		if not self.get("pretreatment_order"):
			return

		pretreatment_order = frappe.db.get_value("Pretreatment Order", self.pretreatment_order,
			["customer", "ready_fabric_item", "fg_warehouse", "docstatus", "status", "is_internal_customer"],
			as_dict=1)

		if not pretreatment_order:
			frappe.throw(_("Pretreatment Order {0} does not exist").format(
				frappe.bold(self.pretreatment_order),
			))

		if pretreatment_order.docstatus != 1:
			frappe.throw(_("{0} is not submitted").format(
				frappe.get_desk_link("Pretreatment Order", self.pretreatment_order),
			))

		if not pretreatment_order.is_internal_customer and self.customer != pretreatment_order.customer:
			frappe.throw(_("Customer does not match with {0}. Customer should be {1}").format(
				frappe.get_desk_link("Pretreatment Order", self.pretreatment_order),
				frappe.bold(pretreatment_order.customer),
			))
		if self.fabric_item != pretreatment_order.ready_fabric_item:
			frappe.throw(_("Ready Fabric Item does not match with {0}. Fabric Item should be {1}").format(
				frappe.get_desk_link("Pretreatment Order", self.pretreatment_order),
				frappe.bold(pretreatment_order.ready_fabric_item),
			))
		if self.fabric_warehouse != pretreatment_order.fg_warehouse:
			frappe.throw(_("Fabric Warehouse does not match with {0}'s Finished Goods Warehouse. Fabric Warehouse should be {1}").format(
				frappe.get_desk_link("Pretreatment Order", self.pretreatment_order),
				frappe.bold(pretreatment_order.fg_warehouse),
			))

	def validate_fabric_item(self, textile_item_type, prefix=None):
		fabric_field = f"{cstr(prefix)}fabric_item"
		fabric_item = self.get(fabric_field)
		fabric_label = self.meta.get_label(fabric_field)

		if fabric_item:
			validate_textile_item(fabric_item, textile_item_type)

			if self.get("is_fabric_provided_by_customer"):
				item_details = frappe.get_cached_value("Item", fabric_item,
					["is_customer_provided_item", "customer"], as_dict=1)

				if not item_details.is_customer_provided_item:
					frappe.throw(_("{0} {1} is not a Customer Provided Item").format(
						fabric_label, frappe.bold(self.fabric_item),
					))

				if item_details.customer != self.customer and self.has_fabric_or_customer_changed(fabric_field):
					frappe.throw(_("Customer Provided {0} {1} does not belong to Customer {2}").format(
						fabric_label, frappe.bold(fabric_item), frappe.bold(self.customer),
					))

	def has_fabric_or_customer_changed(self, fabric_field):
		# A reassigned order keeps the previous customer's provided fabric, so the fabric's customer is only
		# checked when the fabric or the customer is set or changed
		previous = self.get_doc_before_save()
		if not previous:
			previous_name = self.name if not self.is_new() else self.get("amended_from")
			if previous_name:
				previous = frappe.db.get_value(self.doctype, previous_name, [fabric_field, "customer"], as_dict=1)

		if not previous:
			return True

		return previous.get(fabric_field) != self.get(fabric_field) or previous.get("customer") != self.customer

	def set_fabric_stock_qty(self, prefix=""):
		"""With the order's own Sales Orders and Work Orders, once it has them"""
		bin_details = self.get_order_bin_details(self.get(prefix + "fabric_item"), self.fabric_warehouse)
		self.set(prefix + "fabric_stock_qty", bin_details.actual_qty)
		self.set(prefix + "fabric_available_qty", bin_details.available_qty)

	def get_order_bin_details(self, item_code, warehouse):
		"""Fields and rows share the order's context and lookups"""
		if self.get("_stock_availability_args") is None:
			self._stock_availability_args = frappe._dict({
				"doctype": self.doctype,
				"stock_availability_cache": {},
				**self.get_stock_availability_context(),
			})

		return get_bin_details(item_code, warehouse, self._stock_availability_args)

	def get_stock_availability_context(self):
		context = frappe._dict({"customer": self.customer, "sales_orders": [], "work_orders": []})
		if self.is_new():
			return context

		# Linked by a field named after the order's DocType
		link_field = frappe.scrub(self.doctype)
		if frappe.get_meta("Sales Order Item").has_field(link_field):
			context.sales_orders = frappe.get_all("Sales Order Item", filters={
				link_field: self.name,
				"docstatus": 1,
			}, pluck="parent", distinct=True)

		if frappe.get_meta("Work Order").has_field(link_field):
			context.work_orders = frappe.get_all("Work Order", filters={
				link_field: self.name,
				"docstatus": 1,
			}, pluck="name")

		return context

	@staticmethod
	def add_fabric_components_to_bom(bom_doc, components, fabric_gsm, fabric_width, fabric_per_pickup):
		for component in components:
			if component.consumption_by_fabric_weight:
				bom_qty_precision = frappe.get_precision("BOM Item", "qty")

				if not fabric_width:
					frappe.throw(_("Could not create BOM because Fabric Width is not provided"))
				if not fabric_gsm:
					frappe.throw(_("Could not create BOM because Fabric GSM is not provided"))
				if not fabric_per_pickup:
					frappe.throw(_("Could not create BOM because Fabric Pickup % is not provided"))

				fabric_grams_per_meter = gsm_to_grams(fabric_gsm, fabric_width)
				consumption_grams_per_meter = fabric_grams_per_meter * flt(fabric_per_pickup) / 100

				qty = flt(consumption_grams_per_meter, bom_qty_precision)
				uom = "Gram"
			else:
				qty = 1
				uom = "Meter"

			if not component.do_not_validate_bom:
				TextileOrder.validate_item_has_bom(component.item_code)

			TextileOrder.validate_item_convertible_to_uom(component.item_code, uom)

			bom_doc.append("items", {
				"item_code": component.item_code,
				"qty": qty,
				"uom": uom,
				"skip_transfer_for_manufacture": 1,
			})

	@staticmethod
	def validate_item_convertible_to_uom(item_code, uom):
		def cache_generator():
			return is_item_uom_convertible(item_code, uom)

		is_convertible = frappe.local_cache("textile_order_item_convertible_to_uom", (item_code, uom), cache_generator)
		if not is_convertible:
			frappe.throw(_("Could not create BOM because {0} is not convertible to {1}").format(
				frappe.get_desk_link("Item", item_code), uom,
			))

	@staticmethod
	def validate_item_has_bom(item_code):
		if not frappe.db.get_value("Item", item_code, "is_stock_item", cache=1):
			return

		default_bom = frappe.db.get_value("Item", item_code, "default_bom", cache=1)
		if not default_bom:
			frappe.throw(_("Could not create BOM because {0} does not have a Default BOM").format(
				frappe.get_desk_link("Item", item_code),
			))

	def validate_fabric_batch_no(self, item_code, prefix=None):
		prefix = prefix or ""
		has_batch_no_field = f"{prefix}has_batch_no"
		batch_no_field = f"{prefix}batch_no"

		has_batch_no = cint(frappe.get_cached_value("Item", item_code, "has_batch_no"))
		self.set(has_batch_no_field, has_batch_no)
		if not has_batch_no:
			self.set(batch_no_field, None)

		batch_no = self.get(batch_no_field)
		if batch_no:
			validate_batch_no(
				batch_no,
				item_code,
				transaction_date=self.get("transaction_date"),
			)

	def get_production_progress_data(self, reference_fieldname, total_qty, uom, item_codes=None):
		item_conditions = ""
		if item_codes:
			item_conditions += " and wo.production_item in %(item_codes)s"

		args = {"name": self.name, "item_codes": item_codes}

		totals = frappe.db.sql(f"""
			select
				sum(wo.qty) as qty,
				sum(wo.producible_qty) as producible_qty,
				sum(wo.material_transferred_for_manufacturing) as material_transferred_for_manufacturing,
				sum(if(wo.skip_transfer, wo.producible_qty, wo.material_transferred_for_manufacturing)) as ready_to_produce_qty,
				sum(wo.completed_qty) as completed_qty,
				sum(wo.produced_qty) as produced_qty,
				sum(wo.process_loss_qty) as process_loss_qty,
				sum(wo.subcontract_order_qty) as subcontract_order_qty,
				sum(wo.subcontract_received_qty) as subcontract_received_qty,
				sum(wo.packed_qty) as packed_qty,
				sum(wo.rejected_qty) as rejected_qty,
				sum(wo.reconciled_qty) as reconciled_qty
			from `tabWork Order` wo
			where wo.`{reference_fieldname}` = %(name)s and wo.docstatus = 1 {item_conditions}
		""", args, as_dict=1)

		totals = totals[0] if totals else frappe._dict()
		progress_data = frappe._dict({
			"qty": flt(totals.qty) or flt(total_qty),
			"stock_uom": cstr(uom),
			"producible_qty": flt(totals.producible_qty),
			"material_transferred_for_manufacturing": flt(totals.material_transferred_for_manufacturing),
			"ready_to_produce_qty": flt(totals.ready_to_produce_qty),
			"completed_qty": flt(totals.completed_qty),
			"produced_qty": flt(totals.produced_qty),
			"process_loss_qty": flt(totals.process_loss_qty),
			"subcontract_order_qty": flt(totals.subcontract_order_qty),
			"subcontract_received_qty": flt(totals.subcontract_received_qty),
			"packed_qty": flt(totals.packed_qty),
			"rejected_qty": flt(totals.rejected_qty),
			"reconciled_qty": flt(totals.reconciled_qty),
			"operations": [],
		})

		operations_data = frappe.db.sql(f"""
			select
				woo.operation,
				sum(wo.producible_qty) as producible_qty,
				sum(if(wo.skip_transfer, wo.producible_qty, wo.material_transferred_for_manufacturing)) as ready_to_produce_qty,
				sum(woo.completed_qty) as completed_qty,
				sum(woo.process_loss_qty) as process_loss_qty,
				sum(woo.previous_loss_qty) as previous_loss_qty
			from `tabWork Order Operation` woo
			inner join `tabWork Order` wo on wo.name = woo.parent
			where wo.`{reference_fieldname}` = %(name)s and wo.docstatus = 1 {item_conditions}
			group by woo.operation
			order by max(woo.idx), min(woo.idx)
		""", args, as_dict=1)

		for row in operations_data:
			progress_data["operations"].append(row)

		return progress_data

	def set_customer_reassignment_onload(self):
		self.set_onload("can_reassign_customer", self.can_reassign_customer())

	def can_reassign_customer(self):
		if not self.customer_reassignment_link_field or not self.customer_reassignment_settings:
			return False

		allowed_role = frappe.db.get_single_value(self.customer_reassignment_settings, "role_allowed_to_reassign_customer")
		return bool(not allowed_role or allowed_role in frappe.get_roles())

	def reassign_customer(self, customer):
		self.check_permission("write")
		if not self.can_reassign_customer():
			frappe.throw(_("You do not have permission to reassign customer"))

		if self.docstatus != 1:
			frappe.throw(_("{0} is not submitted").format(frappe.get_desk_link(self.doctype, self.name)))
		if self.customer == customer:
			frappe.throw(_("Please select a different customer to reassign"))

		validate_party_frozen_disabled("Customer", customer)

		# Status and delivery logic depend on whether the customer is internal, so it cannot change
		if cint(is_internal_company_customer(customer, self.company)) != cint(self.get("is_internal_customer")):
			if self.get("is_internal_customer"):
				frappe.throw(_("Cannot reassign to an external customer because the {0} is for an internal customer").format(
					_(self.doctype),
				))
			else:
				frappe.throw(_("Cannot reassign to an internal customer because the {0} is for an external customer").format(
					_(self.doctype),
				))

		linked_documents = self.get_documents_for_customer_reassignment()
		self.validate_customer_reassignment(linked_documents)

		self._doc_before_save = frappe.get_doc(self.as_dict())
		self.customer = customer
		self.update(get_fetch_values(self.doctype, "customer", customer))
		self.set_title()
		save_reassigned_customer(self)

		for doctype, names in linked_documents.items():
			for name in names:
				linked_doc = frappe.get_doc(doctype, name, for_update=True)
				linked_doc._doc_before_save = frappe.get_doc(linked_doc.as_dict())
				self.set_reassigned_customer(linked_doc, customer)
				save_reassigned_customer(linked_doc)

		frappe.msgprint(_("Customer reassigned successfully."))

	def get_documents_for_customer_reassignment(self):
		link_field = self.customer_reassignment_link_field
		out = {}

		out["Quotation"] = self.get_quotations_for_customer_reassignment()

		for doctype in ("Sales Order", "Delivery Note", "Packing Slip"):
			out[doctype] = frappe.get_all(f"{doctype} Item", filters={
				link_field: self.name,
				"docstatus": 0 if doctype == "Delivery Note" else ["<", 2],
			}, pluck="parent", distinct=True)

		work_orders = self.get_work_orders_for_customer_reassignment()
		out["Work Order"] = work_orders

		if work_orders:
			packing_slips = frappe.get_all("Packing Slip Item", filters={
				"work_order": ["in", work_orders],
				"docstatus": ["<", 2],
			}, pluck="parent", distinct=True)
			out["Packing Slip"] += [name for name in packing_slips if name not in out["Packing Slip"]]

		# Stock Entries keep a customer only for customer provided material
		stock_entry_filters = {"docstatus": ["<", 2], "customer": ["is", "set"]}
		out["Stock Entry"] = frappe.get_all("Stock Entry", filters={
			**stock_entry_filters,
			link_field: self.name,
		}, pluck="name")

		if work_orders:
			stock_entries = frappe.get_all("Stock Entry", filters={
				**stock_entry_filters,
				"work_order": ["in", work_orders],
			}, pluck="name")
			out["Stock Entry"] += [name for name in stock_entries if name not in out["Stock Entry"]]

		out["Pick List"] = frappe.get_all("Pick List", filters={
			"work_order": ["in", work_orders],
			"docstatus": ["<", 2],
			"customer": ["is", "set"],
		}, pluck="name") if work_orders else []

		return out

	def get_quotations_for_customer_reassignment(self):
		quotations = list({d.quotation for d in self.get("items") or [] if d.get("quotation")})
		if not quotations:
			return []

		return frappe.get_all("Quotation", filters={
			"name": ["in", quotations],
			"quotation_to": "Customer",
			"docstatus": ["<", 2],
		}, pluck="name")

	def get_work_orders_for_customer_reassignment(self):
		work_orders = frappe.get_all("Work Order", filters={
			self.customer_reassignment_link_field: self.name,
			"docstatus": ["<", 2],
		}, pluck="name")

		parent_work_orders = work_orders
		while parent_work_orders:
			child_work_orders = frappe.get_all("Work Order", filters={
				"parent_work_order": ["in", parent_work_orders],
				"name": ["not in", work_orders],
				"docstatus": ["<", 2],
			}, pluck="name")

			work_orders += child_work_orders
			parent_work_orders = child_work_orders

		return work_orders

	def validate_customer_reassignment(self, linked_documents):
		link_field = self.customer_reassignment_link_field

		delivery_notes = frappe.get_all("Delivery Note Item", filters={
			link_field: self.name,
			"docstatus": 1,
		}, pluck="parent", distinct=True)
		if delivery_notes:
			frappe.throw(_("Cannot reassign customer because submitted Delivery Note already exists: {0}").format(
				", ".join(frappe.get_desk_link("Delivery Note", name) for name in delivery_notes),
			))

		sales_orders = linked_documents.get("Sales Order") or []
		for doctype in ("Sales Invoice", "Proforma Invoice"):
			invoices = set()
			if sales_orders:
				invoices.update(frappe.get_all(f"{doctype} Item", filters={
					"sales_order": ["in", sales_orders],
					"docstatus": ["<", 2],
				}, pluck="parent", distinct=True))
			if doctype == "Sales Invoice":
				invoices.update(frappe.get_all("Sales Invoice Item", filters={
					link_field: self.name,
					"docstatus": ["<", 2],
				}, pluck="parent", distinct=True))

			if invoices:
				frappe.throw(_("Cannot reassign customer because {0} already exists: {1}").format(
					_(doctype),
					", ".join(frappe.get_desk_link(doctype, name) for name in sorted(invoices)),
				))

		# Changing the customer of a document shared with another order would move that order's rows too
		for doctype in ("Sales Order", "Delivery Note", "Packing Slip"):
			names = linked_documents.get(doctype)
			if not names:
				continue

			shared_with = frappe.get_all(f"{doctype} Item", filters=[
				["parent", "in", names],
				[link_field, "is", "set"],
				[link_field, "!=", self.name],
			], fields=["parent", f"{link_field} as other_order"], distinct=True)

			if shared_with:
				frappe.throw(_("Cannot reassign customer because {0} also has items of {1}").format(
					frappe.get_desk_link(doctype, shared_with[0].parent),
					frappe.get_desk_link(self.doctype, shared_with[0].other_order),
				))

		quotations = linked_documents.get("Quotation")
		if quotations:
			other_order = frappe.get_all(self.meta.get_field("items").options, filters={
				"quotation": ["in", quotations],
				"parent": ["!=", self.name],
				"docstatus": ["<", 2],
			}, fields=["parent", "quotation"], limit=1)
			if other_order:
				frappe.throw(_("Cannot reassign customer because {0} is also used in {1}").format(
					frappe.get_desk_link("Quotation", other_order[0].quotation),
					frappe.get_desk_link(self.doctype, other_order[0].parent),
				))

			other_sales_order = frappe.get_all("Sales Order Item", filters=[
				["quotation", "in", quotations],
				["parent", "not in", sales_orders or [""]],
				["docstatus", "<", 2],
			], fields=["parent", "quotation"], limit=1)
			if other_sales_order:
				frappe.throw(_("Cannot reassign customer because {0} is also used in {1}").format(
					frappe.get_desk_link("Quotation", other_sales_order[0].quotation),
					frappe.get_desk_link("Sales Order", other_sales_order[0].parent),
				))

	def set_reassigned_customer(self, doc, customer):
		if doc.doctype in ("Quotation", "Sales Order", "Delivery Note"):
			party_field = "party_name" if doc.doctype == "Quotation" else "customer"
			if doc.get("bill_to") and doc.bill_to == doc.get(party_field):
				doc.bill_to = customer

			doc.set(party_field, customer)
			doc.customer_address = None
			doc.contact_person = None

			doc.set_missing_lead_customer_details()
			doc.set_party_account()
			doc.set_title()

		elif doc.doctype == "Packing Slip":
			doc.customer = customer
			doc.update(get_fetch_values(doc.doctype, "customer", customer))
			doc.set_title()

		elif doc.doctype == "Work Order":
			doc.customer = customer
			doc.update(get_fetch_values(doc.doctype, "customer", customer))

		elif doc.doctype == "Stock Entry":
			doc.customer = customer
			doc.customer_name = frappe.get_cached_value("Customer", customer, "customer_name")
			doc.customer_address = None

		elif doc.doctype == "Pick List":
			doc.customer = customer
			doc.update(get_fetch_values(doc.doctype, "customer", customer))
			doc.set_title()


@frappe.whitelist()
def reassign_customer(doctype: str, name: str, customer: str):
	controller = get_controller(doctype)
	if (
		not issubclass(controller, TextileOrder)
		or not controller.customer_reassignment_link_field
		or not controller.customer_reassignment_settings
	):
		frappe.throw(_("Customer cannot be reassigned on {0}").format(_(doctype)))

	doc = frappe.get_doc(doctype, name, for_update=True)
	doc.reassign_customer(customer)


def save_reassigned_customer(doc):
	doc.set_user_and_timestamp()
	doc.db_update()
	doc.save_version()
	doc.notify_update()


def get_fabric_stock_details(doctype, fabric_item, fabric_warehouse, customer=None, prefix=""):
	"""For a fabric's item details, before the order has Sales Orders or Work Orders of its own"""
	bin_details = get_bin_details(fabric_item, fabric_warehouse, {"doctype": doctype, "customer": customer})
	return frappe._dict({
		f"{prefix}fabric_stock_qty": bin_details.actual_qty,
		f"{prefix}fabric_available_qty": bin_details.available_qty,
	})
