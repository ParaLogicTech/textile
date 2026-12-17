import frappe


def execute():
	"""Print and Pretreatment Orders completed while one of their Work Orders still had goods to pack are now To Close"""
	for doctype, fieldname in [("Print Order", "print_order"), ("Pretreatment Order", "pretreatment_order")]:
		order_names = frappe.get_all("Work Order", filters={
			fieldname: ["is", "set"],
			"docstatus": 1,
			"status": ["not in", ["Stopped", "Completed"]],
			"packing_status": "To Pack",
		}, pluck=fieldname, distinct=True)

		if not order_names:
			continue

		completed_orders = frappe.get_all(doctype, filters={
			"name": ["in", order_names],
			"docstatus": 1,
			"status": "Completed",
		}, pluck="name")

		for name in completed_orders:
			frappe.get_doc(doctype, name).set_status(update=True, update_modified=False)
