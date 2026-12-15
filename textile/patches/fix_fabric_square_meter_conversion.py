import frappe


def execute():
	# Square Meter conversion of fabric items was stored inverted (1 Square Meter = fabric width Meter)
	item_codes = frappe.db.sql_list("""
		select distinct i.name
		from `tabItem` i
		inner join `tabUOM Conversion Graph` g on g.parent = i.name and g.parenttype = 'Item'
		where i.textile_item_type in ('Printed Design', 'Ready Fabric', 'Greige Fabric')
			and g.from_uom = 'Square Meter' and g.to_uom = 'Meter'
			and abs(g.to_qty / g.from_qty - i.fabric_width * 0.0254) < 0.000001
	""")

	# rewrites both child tables of every fabric item: more rows than one transaction allows
	# safe to commit in parts, since a rerun only picks items still on the old row
	frappe.db.auto_commit_on_many_writes = True

	for name in item_codes:
		doc = frappe.get_doc("Item", name)
		doc.set_fabric_conversion_uoms()
		doc.calculate_uom_conversion_factors()
		doc.update_child_table("uom_conversion_graph")
		doc.update_child_table("uoms")

	frappe.db.auto_commit_on_many_writes = False
