import io
import mimetypes
import os
from urllib.parse import quote

import frappe
from frappe import _
from frappe.core.doctype.file.utils import delete_file, find_file_by_url, get_local_image
from frappe.utils import cint
from frappe.utils.user import is_website_user
from werkzeug.utils import send_file
from werkzeug.wrappers import Response


@frappe.whitelist(allow_website=True)
def get_rotated_image(file: str, get_path: bool | None = False):
	if not file:
		frappe.throw(_("File URL not provided"))

	file_id = get_file_id(file)
	if not file_id:
		raise frappe.DoesNotExistError

	file_doc = frappe.get_doc("File", file_id)
	if file_doc.is_private and not can_read_image(file_doc):
		file_doc.raise_no_permission_to("read")

	rotated_image_url = get_or_make_rotated_image(file)
	if cint(get_path):
		return rotated_image_url

	return send_rotated_image(rotated_image_url)


def can_read_image(file_doc):
	if is_website_user():
		return False

	# Reading one of the documents it's attached to is enough. An image can have hundreds of Files, so try this one first
	return file_doc.is_downloadable() or bool(find_file_by_url(file_doc.file_url))


def get_or_make_rotated_image(file):
	file_id = get_file_id(file)
	if not file_id:
		raise frappe.DoesNotExistError

	rotated_image_url = get_rotated_image_url(file)
	if not rotated_image_url or not is_rotated_image_current(file, rotated_image_url):
		rotated_image_url = save_rotated_image_file(file, frappe.get_doc("File", file_id))

	return rotated_image_url


def send_rotated_image(rotated_image_url):
	site_relative_path = get_site_relative_path(rotated_image_url)
	rotated_filename = os.path.basename(site_relative_path)
	mimetype = mimetypes.guess_type(rotated_filename)[0] or "image/jpeg"

	# behind nginx, let nginx send the file and free the worker, as frappe does for private files
	if frappe.local.request.headers.get("X-Use-X-Accel-Redirect"):
		response = Response()
		response.headers["X-Accel-Redirect"] = quote(frappe.utils.encode("/protected/" + site_relative_path))
		response.headers["Cache-Control"] = "private,max-age=3600,stale-while-revalidate=86400"
		response.headers["Content-Type"] = mimetype
		return response

	return send_file(
		open(frappe.get_site_path(site_relative_path), "rb"),
		environ=frappe.local.request.environ,
		mimetype=mimetype,
		download_name=rotated_filename,
	)


def get_file_id(file_url, attached_to_doctype=None, attached_to_name=None):
	# files with the same content share one URL, but each upload keeps its own name: prefer the given document's
	files = frappe.db.sql("""
		select name, file_url
		from `tabFile`
		where file_url = %(file_url)s
		order by
			if(attached_to_doctype = %(attached_to_doctype)s and attached_to_name = %(attached_to_name)s, 0, 1),
			if(attached_to_doctype = 'Print Order', 0, 1),
			creation
	""", {
		"file_url": file_url,
		"attached_to_doctype": attached_to_doctype,
		"attached_to_name": attached_to_name,
	}, as_dict=1)

	file_id = None
	for d in files:
		if d.file_url == file_url:
			file_id = d.name
			break

	return file_id


def get_rotated_image_url(file_url):
	files = frappe.get_all("File", filters={
		"file_url": file_url, "rotated_image": ["is", "set"],
	}, fields=["file_url", "rotated_image"])

	rotated_image_url = None
	for d in files:
		if d.file_url == file_url:
			rotated_image_url = d.rotated_image
			break

	return rotated_image_url


def save_rotated_image_file(file, file_doc):
	rotated_filename, output = make_rotated_image(file)

	path = os.path.abspath(frappe.get_site_path(
		"private" if file_doc.is_private else "public",
		"files",
		rotated_filename.lstrip("/")),
	)

	with open(path, "wb") as f:
		f.write(output.getbuffer())

	if file_doc.is_private:
		rotated_image_url = "/private/files/" + rotated_filename
	else:
		rotated_image_url = "/files/" + rotated_filename

	file_doc.db_set("rotated_image", rotated_image_url)
	frappe.db.commit()

	return rotated_image_url


def make_rotated_image(file):
	angle = 90
	view_height = 150

	original_image, original_filename, ext = get_local_image(file)
	image_format = original_image.format

	if original_image.mode in ("RGBA", "CMYK"):
		original_image = original_image.convert("RGB")

	scaling_factor = view_height / original_image.width
	width = original_image.height * scaling_factor

	height = cint(view_height * 2)
	width = cint(width * 2)

	original_image.thumbnail((height, width))

	modified_image = original_image.rotate(angle, expand=True)

	rotated_filename = original_filename.split("/")[-1]
	rotated_filename = f"{rotated_filename}_rotated.{ext}"

	output = io.BytesIO()
	modified_image.save(
		output,
		format=image_format or "jpeg",
		quality=70,
	)
	output.seek(0)

	return rotated_filename, output


def is_rotated_image_current(file_url, rotated_image_url):
	rotated_file_path = get_file_path(rotated_image_url)
	if not os.path.isfile(rotated_file_path):
		return False

	try:
		original_modified = os.path.getmtime(get_file_path(file_url))
	except OSError:
		# keep showing the copy of an original that is gone from disk
		return True

	# the original can be replaced at the same URL, e.g. a different upload saved over it
	return os.path.getmtime(rotated_file_path) >= original_modified


def get_file_path(file_url):
	return frappe.get_site_path(get_site_relative_path(file_url))


def get_site_relative_path(file_url):
	if file_url.startswith("/private"):
		return file_url.lstrip("/")
	else:
		return "public/" + file_url.lstrip("/")


def delete_file_data_content(doc, only_thumbnail=False):
	doc.delete_file_from_filesystem(only_thumbnail=only_thumbnail)

	# frappe calls this once the File is deleted, so only other Files can still use the copy
	if doc.rotated_image and not rotated_image_in_use(doc.rotated_image):
		delete_file(doc.rotated_image)


def rotated_image_in_use(rotated_image):
	# binary: the database compares text without case, but names that differ only in case are different files
	return bool(frappe.db.sql(
		"select name from `tabFile` where rotated_image = %(url)s and binary rotated_image = %(url)s limit 1",
		{"url": rotated_image},
	))
