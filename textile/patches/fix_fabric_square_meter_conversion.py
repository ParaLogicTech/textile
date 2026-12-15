import frappe


def execute():
	# Square Meter conversion of fabric items was stored inverted (1 Square Meter = fabric width Meter)
	item_codes = frappe.db.sql_list("""
		select distinct i.name
		from `tabItem` i
		inner join `tabUOM Conversion Graph` g on g.parent = i.name and g.parenttype = 'Item'
		where i.textile_item_type in ('Printed Design', 'Ready Fabric', 'Greige Fabric')
			and g.from_uom = 'Square Meter' and g.to_uom = 'Meter'
	""")

	for name in item_codes:
		doc = frappe.get_doc("Item", name)
		doc.set_fabric_conversion_uoms()
		doc.calculate_uom_conversion_factors()
		doc.update_child_table("uom_conversion_graph")
		doc.update_child_table("uoms")

		# commit per item: all fabric items together exceed the write limit of one transaction,
		# and a rerun only picks items still on the old row
		frappe.db.commit()
