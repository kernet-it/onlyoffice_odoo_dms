# Copyright (C) 2026 Data Dance s.r.o., Ascensio System SIA
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0-standalone.html).

import io
import json
import re
from unittest.mock import patch
from urllib.parse import urlsplit

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger
from odoo.tools.binary import BinaryBytes

from odoo.addons.onlyoffice_odoo.utils import config_constants, config_utils, jwt_utils

CONTROLLERS = "odoo.addons.onlyoffice_odoo_dms.controllers.controllers"
URLOPEN = f"{CONTROLLERS}.onlyoffice_urlopen"
INTERNAL_SECRET = "test-internal-secret-of-32-bytes"
DOCSERVER_SECRET = "test-docserver-secret-of-32-bytes"
ORIGINAL = b"PK\x03\x04"


@tagged("post_install", "-at_install")
class TestDmsControllers(HttpCase):
    """The DMS routes on the editor page and the connector of onlyoffice_odoo."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        config_utils.set_jwt_secret(cls.env, "")
        # A preset secret: get_internal_jwt_secret otherwise generates one and commits the test transaction.
        cls.env["ir.config_parameter"].sudo().set_str(config_constants.INTERNAL_JWT_SECRET, INTERNAL_SECRET)
        dms_user = "base.group_user,dms.group_dms_user"
        cls.editor = new_test_user(cls.env, login="oo_dms_editor", groups=dms_user)
        cls.reader = new_test_user(cls.env, login="oo_dms_reader", groups=dms_user)
        cls.outsider = new_test_user(cls.env, login="oo_dms_outsider", groups=dms_user)
        cls.editors, readers = cls.env["dms.access.group"].create(
            [
                {
                    "name": "Test OO Editors",
                    "perm_create": True,
                    "perm_write": True,
                    "oo_role": "edit",
                    "explicit_user_ids": [(6, 0, cls.editor.ids)],
                },
                {
                    "name": "Test OO Readers",
                    "oo_role": "edit",
                    "explicit_user_ids": [(6, 0, cls.reader.ids)],
                },
            ]
        )
        storage = cls.env["dms.storage"].create({"name": "Test OO Storage", "save_type": "database"})
        cls.directory = cls.env["dms.directory"].create(
            {
                "name": "Test OO Directory",
                "is_root_directory": True,
                "storage_id": storage.id,
                "group_ids": [(6, 0, (cls.editors | readers).ids)],
            }
        )
        cls.dms_file, cls.other_file = cls.env["dms.file"].create(
            [
                {"name": name, "directory_id": cls.directory.id, "content": BinaryBytes(ORIGINAL)}
                for name in ("test_document.docx", "other_document.docx")
            ]
        )

    def _user_token(self, user):
        return jwt_utils.encode_payload(self.env, {"id": user.id}, INTERNAL_SECRET)

    def _editor_config(self, response):
        self.assertEqual(response.status_code, 200)
        return json.loads(re.search(r"var config = (.*);\n", response.text).group(1))

    @staticmethod
    def _path(url):
        return urlsplit(url)._replace(scheme="", netloc="").geturl()

    def _post_save(self, url, headers=None, **body):
        body = {"status": 2, "url": "http://docserver/cache/files/new.docx", **body}
        with patch(URLOPEN, side_effect=lambda url: io.BytesIO(b"new content")) as urlopen:
            response = self.url_open(
                url, data=json.dumps(body), headers={"Content-Type": "application/json", **(headers or {})}
            )
        self.dms_file.invalidate_recordset()
        return response, urlopen

    def _assert_not_saved(self, url, **kwargs):
        with mute_logger(CONTROLLERS):
            response, urlopen = self._post_save(url, **kwargs)
        self.assertEqual(response.status_code, 500, response.text)
        self.assertEqual(response.json()["error"], 1)
        urlopen.assert_not_called()
        self.assertEqual(self.dms_file.content.content, ORIGINAL)
        self.assertEqual(self.dms_file.oo_version, 0)

    def _content_url(self, user):
        return f"/onlyoffice/dms/file/content/{self.dms_file.id}?oo_security_token={self._user_token(user)}"

    def _callback_url(self, user):
        return f"/onlyoffice/dms/editor/callback/{self.dms_file.id}?oo_security_token={self._user_token(user)}"

    def test_editor_page_renders_the_dms_config(self):
        self.authenticate("oo_dms_editor", "oo_dms_editor")

        response = self.url_open(f"/onlyoffice/dms/editor/{self.dms_file.id}")

        config = self._editor_config(response)
        self.assertEqual(config["document"]["title"], "test_document.docx")
        self.assertIn(f"onlyoffice/dms/file/content/{self.dms_file.id}?", config["document"]["url"])
        self.assertIn(f"onlyoffice/dms/editor/callback/{self.dms_file.id}?", config["editorConfig"]["callbackUrl"])
        self.assertEqual(config["editorConfig"]["mode"], "edit")
        self.assertRegex(response.text, r"odoo_custom_functions_init\.js\?v=\w+")

    def test_editor_page_is_view_only_without_dms_write_access(self):
        self.authenticate("oo_dms_reader", "oo_dms_reader")

        config = self._editor_config(self.url_open(f"/onlyoffice/dms/editor/{self.dms_file.id}"))

        self.assertEqual(config["editorConfig"]["mode"], "view")
        self.assertFalse(config["document"]["permissions"]["edit"])
        self.assertNotIn("callbackUrl", config["editorConfig"])

    def test_editor_page_is_view_only_in_a_preview(self):
        self.authenticate("oo_dms_editor", "oo_dms_editor")

        config = self._editor_config(self.url_open(f"/onlyoffice/dms/editor/{self.dms_file.id}?mode=view"))

        self.assertEqual(config["editorConfig"]["mode"], "view")
        self.assertFalse(config["document"]["permissions"]["edit"])
        self.assertNotIn("callbackUrl", config["editorConfig"])

    def test_editor_page_is_view_only_for_a_format_that_cannot_be_edited(self):
        self.dms_file.name = "test_document.odt"
        self.authenticate("oo_dms_editor", "oo_dms_editor")

        config = self._editor_config(self.url_open(f"/onlyoffice/dms/editor/{self.dms_file.id}"))

        self.assertEqual(config["editorConfig"]["mode"], "view")
        self.assertNotIn("callbackUrl", config["editorConfig"])

    def test_editor_page_is_refused_without_dms_read_access(self):
        self.authenticate("oo_dms_outsider", "oo_dms_outsider")

        with mute_logger("odoo.http"):
            response = self.url_open(f"/onlyoffice/dms/editor/{self.dms_file.id}")

        self.assertEqual(response.status_code, 403)

    def test_editor_page_is_refused_to_a_user_with_the_role_none(self):
        self.env["onlyoffice.dms.file.access.user"].create(
            {"file_id": self.dms_file.id, "user_id": self.editor.id, "role": "none"}
        )
        self.authenticate("oo_dms_editor", "oo_dms_editor")

        response = self.url_open(f"/onlyoffice/dms/editor/{self.dms_file.id}")

        self.assertEqual(response.status_code, 403)

    def test_editor_page_gives_the_permissions_of_the_role(self):
        override = self.env["onlyoffice.dms.file.access.user"].create(
            {"file_id": self.dms_file.id, "user_id": self.editor.id, "role": "view"}
        )
        self.authenticate("oo_dms_editor", "oo_dms_editor")

        for role, mode, permissions in (
            ("view", "view", {"edit": False}),
            ("commenter", "edit", {"edit": False, "comment": True}),
            ("reviewer", "edit", {"edit": False, "review": True}),
            ("form_filling", "edit", {"edit": False, "fillForms": True}),
            ("custom_filter", "edit", {"edit": True, "modifyFilter": False}),
            ("edit", "edit", {"edit": True}),
        ):
            with self.subTest(role=role):
                override.role = role
                config = self._editor_config(self.url_open(f"/onlyoffice/dms/editor/{self.dms_file.id}"))
                self.assertEqual(config["editorConfig"]["mode"], mode)
                self.assertEqual(config["document"]["permissions"], permissions)
                self.assertEqual("callbackUrl" in config["editorConfig"], role != "view")

    def test_editor_page_is_refused_while_another_user_locks_the_file(self):
        self.dms_file.locked_by = self.env.ref("base.user_admin")
        self.authenticate("oo_dms_editor", "oo_dms_editor")

        response = self.url_open(f"/onlyoffice/dms/editor/{self.dms_file.id}")

        self.assertEqual(response.status_code, 403)

    def test_editor_page_escapes_the_user_name(self):
        self.editor.name = "</script><script>alert(1)</script>"
        self.authenticate("oo_dms_editor", "oo_dms_editor")

        response = self.url_open(f"/onlyoffice/dms/editor/{self.dms_file.id}")

        self.assertNotIn("<script>alert(1)", response.text)
        self.assertEqual(self._editor_config(response)["editorConfig"]["user"]["name"], self.editor.name)

    def test_content_is_the_stored_file(self):
        response = self.url_open(self._content_url(self.editor))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, ORIGINAL)

    def test_content_is_not_found_without_dms_read_access(self):
        self.assertEqual(self.url_open(self._content_url(self.outsider)).status_code, 404)

    def test_content_needs_a_security_token(self):
        response = self.url_open(f"/onlyoffice/dms/file/content/{self.dms_file.id}")

        self.assertEqual(response.status_code, 403)

    def test_content_needs_the_docserver_signature_when_jwt_is_enabled(self):
        config_utils.set_jwt_secret(self.env, DOCSERVER_SECRET)

        with mute_logger("odoo.http", CONTROLLERS):
            unsigned = self.url_open(self._content_url(self.editor))
            forged = self.url_open(
                self._content_url(self.editor),
                headers={"Authorization": f"Bearer {jwt_utils.encode_payload(self.env, {}, INTERNAL_SECRET)}"},
            )
        signed = self.url_open(
            self._content_url(self.editor),
            headers={"Authorization": f"Bearer {jwt_utils.encode_payload(self.env, {})}"},
        )

        self.assertEqual(unsigned.status_code, 500)
        self.assertEqual(forged.status_code, 500)
        self.assertEqual((signed.status_code, signed.content), (200, ORIGINAL))

    def test_save_callback_writes_the_new_content(self):
        response, urlopen = self._post_save(self._callback_url(self.editor))

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"error": 0})
        urlopen.assert_called_once_with("http://docserver/cache/files/new.docx")
        self.assertEqual(self.dms_file.content.content, b"new content")
        self.assertEqual(self.dms_file.oo_version, 1)
        self.assertEqual(self.dms_file.write_uid, self.editor)

    def test_save_callback_keeps_its_user_as_the_author_of_every_save(self):
        for version in (1, 2):
            self._post_save(self._callback_url(self.editor))
            self.assertEqual(self.dms_file.oo_version, version)
            self.assertEqual(self.dms_file.write_uid, self.editor)

    def test_save_callback_saves_only_a_finished_document(self):
        for status in (1, 4, 6, 7):
            with self.subTest(status=status):
                response, urlopen = self._post_save(self._callback_url(self.editor), status=status)
                self.assertEqual(response.json(), {"error": 0})
                urlopen.assert_not_called()
                self.assertEqual(self.dms_file.content.content, ORIGINAL)

    def test_save_callback_is_refused_without_dms_write_access(self):
        self._assert_not_saved(self._callback_url(self.reader))
        self._assert_not_saved(self._callback_url(self.outsider))

    def test_save_callback_needs_the_docserver_signature_when_jwt_is_enabled(self):
        config_utils.set_jwt_secret(self.env, DOCSERVER_SECRET)
        saved = {"status": 2, "url": "http://docserver/cache/files/signed.docx"}

        self._assert_not_saved(self._callback_url(self.editor))
        self._assert_not_saved(
            self._callback_url(self.editor), token=jwt_utils.encode_payload(self.env, dict(saved), INTERNAL_SECRET)
        )
        response, urlopen = self._post_save(
            self._callback_url(self.editor), token=jwt_utils.encode_payload(self.env, dict(saved))
        )

        self.assertEqual(response.status_code, 200, response.text)
        urlopen.assert_called_once_with("http://docserver/cache/files/signed.docx")
        self.assertEqual(self.dms_file.content.content, b"new content")

    def test_shared_editor_gives_the_docserver_a_url_that_serves_the_file(self):
        self.directory.oo_link_access = "edit"
        access_token = self.dms_file._portal_ensure_token()

        config = self._editor_config(
            self.url_open(f"/onlyoffice/dms/share/{self.dms_file.id}/?access_token={access_token}")
        )

        self.assertEqual(config["editorConfig"]["mode"], "edit")
        self.assertEqual(self.url_open(self._path(config["document"]["url"])).content, ORIGINAL)
        response, _urlopen = self._post_save(self._path(config["editorConfig"]["callbackUrl"]))
        self.assertEqual(response.json(), {"error": 0})
        self.assertEqual(self.dms_file.content.content, b"new content")

    def test_shared_editor_needs_the_access_token_of_the_file(self):
        self.directory.oo_link_access = "edit"
        other_token = self.other_file._portal_ensure_token()

        for query in ("", "?access_token=wrong", f"?access_token={other_token}"):
            with self.subTest(query=query):
                response = self.url_open(f"/onlyoffice/dms/share/{self.dms_file.id}/{query}")
                self.assertEqual(response.status_code, 404)

    def test_shared_editor_is_refused_without_a_link_role(self):
        access_token = self.dms_file._portal_ensure_token()

        response = self.url_open(f"/onlyoffice/dms/share/{self.dms_file.id}/?access_token={access_token}")

        self.assertEqual(response.status_code, 403)

    def test_share_callback_needs_the_access_token_of_the_file(self):
        self.directory.oo_link_access = "edit"
        other_token = self.other_file._portal_ensure_token()
        callback = f"/onlyoffice/dms/share/callback/{self.dms_file.id}/{self._user_token(self.outsider)}"

        for query in ("", "?access_token=wrong", f"?access_token={other_token}"):
            with self.subTest(query=query):
                self._assert_not_saved(callback + query)

    def test_share_callback_keeps_its_user_as_the_author_of_every_save(self):
        self.directory.oo_link_access = "edit"
        access_token = self.dms_file._portal_ensure_token()
        callback = f"/onlyoffice/dms/share/callback/{self.dms_file.id}/{self._user_token(self.outsider)}"

        for version in (1, 2):
            self._post_save(f"{callback}?access_token={access_token}")
            self.assertEqual(self.dms_file.oo_version, version)
            self.assertEqual(self.dms_file.write_uid, self.outsider)

    def test_share_link_does_not_change_a_locked_file(self):
        self.directory.oo_link_access = "edit"
        query = f"?access_token={self.dms_file._portal_ensure_token()}"
        self.dms_file.locked_by = self.env.ref("base.user_admin")

        config = self._editor_config(self.url_open(f"/onlyoffice/dms/share/{self.dms_file.id}/{query}"))

        self.assertEqual(config["editorConfig"]["mode"], "view")
        self.assertNotIn("callbackUrl", config["editorConfig"])
        self._assert_not_saved(
            f"/onlyoffice/dms/share/callback/{self.dms_file.id}/{self._user_token(self.outsider)}{query}"
        )

    def test_shared_editor_is_view_only_for_a_format_that_cannot_be_edited(self):
        self.directory.oo_link_access = "edit"
        self.dms_file.name = "test_document.odt"
        access_token = self.dms_file._portal_ensure_token()

        config = self._editor_config(
            self.url_open(f"/onlyoffice/dms/share/{self.dms_file.id}/?access_token={access_token}")
        )

        self.assertEqual(config["editorConfig"]["mode"], "view")
        self.assertNotIn("callbackUrl", config["editorConfig"])

    def test_share_callback_needs_the_docserver_signature_when_jwt_is_enabled(self):
        config_utils.set_jwt_secret(self.env, DOCSERVER_SECRET)
        self.directory.oo_link_access = "edit"
        access_token = self.dms_file._portal_ensure_token()
        callback = f"/onlyoffice/dms/share/callback/{self.dms_file.id}/{self._user_token(self.outsider)}"
        saved = {"status": 2, "url": "http://docserver/cache/files/signed.docx"}

        self._assert_not_saved(f"{callback}?access_token={access_token}")
        response, urlopen = self._post_save(
            f"{callback}?access_token={access_token}", token=jwt_utils.encode_payload(self.env, saved)
        )

        self.assertEqual(response.status_code, 200, response.text)
        urlopen.assert_called_once_with("http://docserver/cache/files/signed.docx")

    def test_share_callback_is_refused_for_a_view_link(self):
        self.directory.oo_link_access = "view"
        access_token = self.dms_file._portal_ensure_token()
        callback = f"/onlyoffice/dms/share/callback/{self.dms_file.id}/{self._user_token(self.outsider)}"

        self._assert_not_saved(f"{callback}?access_token={access_token}")

    def test_create_adds_a_blank_document_that_its_creator_edits(self):
        self.authenticate("oo_dms_editor", "oo_dms_editor")

        for extension in ("docx", "xlsx"):
            with self.subTest(extension=extension):
                result = json.loads(self._create(extension))
                self.assertIsNone(result["error"])
                created = self.env["dms.file"].browse(result["file_id"])
                self.assertEqual(created.name, f"Blank.{extension}")
                self.assertEqual(created.directory_id, self.directory)
                self.assertTrue(created.content.content.startswith(b"PK"))
                self.assertEqual(created.get_oo_role_for_user(self.editor), "edit")

    def test_create_is_refused_without_dms_create_access(self):
        self.authenticate("oo_dms_reader", "oo_dms_reader")

        with mute_logger(CONTROLLERS):
            result = json.loads(self._create("docx"))

        self.assertTrue(result["error"])
        self.assertFalse(self.env["dms.file"].search_count([("name", "=", "Blank.docx")]))

    def test_create_needs_only_dms_create_access(self):
        self.editors.perm_write = False
        self.authenticate("oo_dms_editor", "oo_dms_editor")

        result = json.loads(self._create("docx"))

        self.assertIsNone(result["error"])
        self.assertTrue(self.env["dms.file"].browse(result["file_id"]).exists())

    def test_create_needs_a_session(self):
        with mute_logger("odoo.http"):
            response = self.url_open(
                "/onlyoffice/dms/file/create", method="POST", headers={"Content-Type": "application/json"}
            )

        self.assertEqual(response.json()["error"]["message"], "Odoo Session Expired")

    def _create(self, extension):
        return self.make_jsonrpc_request(
            "/onlyoffice/dms/file/create",
            {"directory_id": self.directory.id, "supported_format": extension, "title": "Blank"},
        )
