import frappe
from frappe.core.doctype.file.utils import delete_file


def drop_rotated_image_on_privacy_change(doc, method=None):
	"""Remove a File's rotated copy when the File switches between public and private.

	The copy is made in the folder that matches the File's privacy (textile.rotated_image), so the next request makes
	a new one in the right folder, and a public copy of a now private image doesn't stay downloadable.
	"""
	if not doc.get("rotated_image") or not doc.has_value_changed("is_private"):
		return

	rotated_image = doc.rotated_image
	doc.db_set("rotated_image", None, update_modified=False)

	if not rotated_image_in_use(rotated_image):
		frappe.db.after_commit.add(lambda: delete_file(rotated_image))


def rotated_image_in_use(rotated_image):
	# the database compares text without case, but names that differ only in case are different files
	return rotated_image in frappe.get_all("File", filters={"rotated_image": rotated_image}, pluck="rotated_image")
