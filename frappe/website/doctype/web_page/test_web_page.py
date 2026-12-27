from unittest.mock import patch

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.tests import IntegrationTestCase
from frappe.website.doctype.web_page.web_page import get_pages_with_context_script
from frappe.website.path_resolver import PathResolver
from frappe.website.serve import get_response_content


class TestWebPage(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete("Web Page")
		for t in self.globalTestRecords["Web Page"]:
			frappe.get_doc(t).insert()

	def test_path_resolver(self):
		self.assertTrue(PathResolver("test-web-page-1").is_valid_path())
		self.assertTrue(PathResolver("test-web-page-1/test-web-page-2").is_valid_path())
		self.assertTrue(PathResolver("test-web-page-1/test-web-page-3").is_valid_path())
		self.assertFalse(PathResolver("test-web-page-1/test-web-page-Random").is_valid_path())

	def test_content_type(self):
		web_page = frappe.get_doc(
			doctype="Web Page",
			title="Test Content Type",
			published=1,
			content_type="Rich Text",
			main_section="rich text",
			main_section_md="# h1\nmarkdown content",
			main_section_html="<div>html content</div>",
		).insert()

		self.assertIn("rich text", get_response_content("/test-content-type"))

		web_page.content_type = "Markdown"
		web_page.save()
		self.assertIn("markdown content", get_response_content("/test-content-type"))

		web_page.content_type = "HTML"
		web_page.save()
		self.assertIn("html content", get_response_content("/test-content-type"))

		web_page.delete()

	def test_dynamic_route(self):
		web_page = frappe.get_doc(
			doctype="Web Page",
			title="Test Dynamic Route",
			published=1,
			dynamic_route=1,
			route="/doctype-view/<doctype>",
			content_type="HTML",
			dynamic_template=1,
			main_section_html="<div>{{ frappe.form_dict.doctype }}</div>",
		).insert()
		try:
			from frappe.utils import get_html_for_route

			content = get_html_for_route("/doctype-view/DocField")
			self.assertIn("<div>DocField</div>", content)
		finally:
			web_page.delete()


class TestWebPageContextScript(IntegrationTestCase):
	SCRIPT = "context.greeting = 'set by script'"

	@classmethod
	def setUpClass(cls):
		cls.enterClassContext(cls.enable_safe_exec())
		super().setUpClass()
		cls.website_manager = create_user("web-page-editor@example.com", "Website Manager").name
		cls.script_manager = create_user(
			"web-page-scripter@example.com", "Website Manager", "Script Manager"
		).name

	def make_page(self, **values):
		return frappe.get_doc(
			{
				"doctype": "Web Page",
				"title": f"Script Page {frappe.generate_hash(length=8)}",
				"published": 1,
				"content_type": "HTML",
				"dynamic_template": 1,
				"main_section_html": "<p>{{ greeting }}</p>",
				**values,
			}
		)

	def test_website_manager_cannot_create_script(self):
		with self.set_user(self.website_manager):
			page = self.make_page(context_script=self.SCRIPT)
			self.assertRaises(frappe.PermissionError, page.insert)

	def test_website_manager_cannot_create_script_during_import(self):
		with self.set_user(self.website_manager), patch.dict(frappe.flags, {"in_import": True}):
			page = self.make_page(context_script=self.SCRIPT)
			self.assertRaises(frappe.PermissionError, page.insert)

	def test_website_manager_cannot_change_script(self):
		for old_script in (None, self.SCRIPT):
			with self.subTest(old_script=old_script):
				name = self.make_page(context_script=old_script).insert().name
				with self.set_user(self.website_manager):
					page = frappe.get_doc("Web Page", name)
					page.context_script = "context.greeting = 'changed'"
					self.assertRaises(frappe.PermissionError, page.save)
				self.assertEqual(frappe.db.get_value("Web Page", name, "context_script"), old_script)

	def test_website_manager_can_save_page_without_script(self):
		with self.set_user(self.website_manager):
			page = self.make_page().insert()
			page.main_section_html = "<p>Edited</p>"
			page.save()
		self.assertEqual(page.get_db_value("main_section_html"), "<p>Edited</p>")

	def test_website_manager_can_edit_title_of_scripted_page(self):
		name = self.make_page(context_script=self.SCRIPT).insert().name
		with self.set_user(self.website_manager):
			page = frappe.get_doc("Web Page", name)
			page.title = "Edited Title"
			page.save()
		self.assertEqual(page.get_db_value("title"), "Edited Title")
		self.assertEqual(page.get_db_value("context_script"), self.SCRIPT)

	def test_website_manager_can_clear_script(self):
		name = self.make_page(context_script=self.SCRIPT).insert().name
		with self.set_user(self.website_manager):
			page = frappe.get_doc("Web Page", name)
			page.context_script = ""
			page.save()
		self.assertFalse(page.get_db_value("context_script"))

	def test_script_manager_can_add_script(self):
		with self.set_user(self.script_manager):
			page = self.make_page().insert()
			page.context_script = self.SCRIPT
			page.save()
		self.assertEqual(page.get_db_value("context_script"), self.SCRIPT)

	def test_guest_can_view_scripted_page(self):
		page = self.make_page(context_script=self.SCRIPT).insert()
		with self.set_user("Guest"):
			self.assertIn("<p>set by script</p>", get_response_content(page.route))

	def test_list_pages_with_context_script(self):
		scripted = self.make_page(context_script=self.SCRIPT).insert()
		plain = self.make_page().insert()

		with self.set_user(self.script_manager):
			pages = {page.name: page for page in get_pages_with_context_script()}
		self.assertEqual(pages[scripted.name].owner, "Administrator")
		self.assertEqual(pages[scripted.name].modified_by, "Administrator")
		self.assertNotIn(plain.name, pages)

		with self.set_user(self.website_manager):
			self.assertRaises(frappe.PermissionError, get_pages_with_context_script)
