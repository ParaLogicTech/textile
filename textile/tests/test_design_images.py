import os
from unittest.mock import patch

import frappe
from frappe.core.doctype.file.utils import delete_file
from PIL import Image

from textile.rotated_image import get_file_path, get_rotated_image_url, is_rotated_image_current
from textile.tests.utils import READY_FABRIC, TextileTestCase, make_design_image, make_textile_item
from textile.utils import get_rotated_image


class TestDesignImages(TextileTestCase):
	def setUp(self):
		super().setUp()
		self.image_url = make_design_image(7, 3)

		# Making the rotated copy commits
		commit = patch.object(frappe.db, "commit")
		commit.start()
		self.addCleanup(commit.stop)

	def test_rotated_image(self):
		rotated_image_url = self.get_rotated_image()
		with Image.open(get_file_path(self.image_url)) as image, Image.open(get_file_path(rotated_image_url)) as rotated:
			self.assertEqual((image.size, rotated.size), ((70, 30), (30, 70)))

		self.assertEqual(get_rotated_image_url(self.image_url), rotated_image_url)

	def test_changed_image_is_rotated_again(self):
		rotated_image_url = self.get_rotated_image()
		rotated_path = get_file_path(rotated_image_url)
		os.utime(rotated_path, (0, 0))
		self.assertFalse(is_rotated_image_current(self.image_url, rotated_image_url))

		self.assertEqual(self.get_rotated_image(), rotated_image_url)
		self.assertTrue(is_rotated_image_current(self.image_url, rotated_image_url))

	def test_privacy_change_drops_the_rotated_image(self):
		self.get_rotated_image()
		file = frappe.get_doc("File", {"file_url": self.image_url})
		file.is_private = 1
		file.save()
		# The class's rollback moves the file back
		frappe.db.after_rollback.add(lambda: delete_file(self.image_url))
		self.assertIsNone(file.db_get("rotated_image"))

	def test_missing_image(self):
		self.assertRaises(frappe.DoesNotExistError, get_rotated_image, "/files/_test_textile_missing.png")
		self.assertRaisesRegex(frappe.ValidationError, "File URL not provided", get_rotated_image, "")

	def test_design_item_gets_its_size_from_the_image(self):
		item = make_textile_item("_Test Textile Design With Image", "Printed Design", fabric_item=READY_FABRIC,
			image=self.image_url)
		self.assertEqual((item.design_width, item.design_height), (7, 3))

		item.image = make_design_image(9, 4)
		item.save()
		self.assertEqual((item.design_width, item.design_height), (9, 4))

	def get_rotated_image(self):
		rotated_image_url = get_rotated_image(self.image_url, get_path=True)
		self.addCleanup(delete_file, rotated_image_url)
		return rotated_image_url
