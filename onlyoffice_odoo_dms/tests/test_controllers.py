# Copyright (C) 2026 Data Dance s.r.o., Ascensio System SIA
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0-standalone.html).

import base64
import io
import json
import re
from unittest.mock import patch
from urllib.parse import urlsplit

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.onlyoffice_odoo.utils import config_constants, config_utils, jwt_utils

CONTROLLERS = "odoo.addons.onlyoffice_odoo_dms.controllers.controllers"
URLOPEN = f"{CONTROLLERS}.onlyoffice_urlopen"
INTERNAL_SECRET = "test-internal-secret"
ORIGINAL = b"PK\x03\x04"


@tagged("post_install", "-at_install")
class TestDmsControllers(HttpCase):
    """The DMS routes on the editor page and the connector of onlyoffice_odoo."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        config_utils.set_jwt_secret(cls.env, "")
        # A preset secret: get_internal_jwt_secret otherwise generates one and commits the test transaction.
        cls.env["ir.config_parameter"].sudo().set_param(config_constants.INTERNAL_JWT_SECRET, INTERNAL_SECRET)
        cls.editor = new_test_user(cls.env, login="oo_dms_editor", groups="base.group_user,dms.group_dms_user")
        cls.access_group = cls.env["dms.access.group"].create(
            {
                "name": "Test OO Editors",
                "perm_create": True,
                "perm_write": True,
                "oo_role": "edit",
                "explicit_user_ids": [(6, 0, cls.editor.ids)],
            }
        )
        storage = cls.env["dms.storage"].create({"name": "Test OO Storage", "save_type": "database"})
        cls.directory = cls.env["dms.directory"].create(
            {
                "name": "Test OO Directory",
                "is_root_directory": True,
                "storage_id": storage.id,
                "group_ids": [(6, 0, cls.access_group.ids)],
            }
        )
        cls.dms_file, cls.other_file = cls.env["dms.file"].create(
            [
                {"name": name, "directory_id": cls.directory.id, "content": base64.b64encode(ORIGINAL)}
                for name in ("test_document.docx", "other_document.docx")
            ]
        )

    @staticmethod
    def _path(url):
        return urlsplit(url)._replace(scheme="", netloc="").geturl()

    def _editor_config(self, response):
        self.assertEqual(response.status_code, 200)
        return json.loads(re.search(r"var config = (.*);\n", response.text).group(1))

    def _shared_editor_url(self):
        return f"/onlyoffice/dms/share/{self.dms_file.id}/?access_token={self.dms_file._portal_ensure_token()}"

    def _share_callback_url(self, access_token=None):
        token = jwt_utils.encode_payload(self.env, {"id": self.editor.id}, INTERNAL_SECRET)
        query = f"?access_token={access_token}" if access_token else ""
        return f"/onlyoffice/dms/share/callback/{self.dms_file.id}/{token}{query}"

    def _post_save(self, url):
        body = {"status": 2, "url": "http://docserver/cache/files/new.docx"}
        with patch(URLOPEN, side_effect=lambda url: io.BytesIO(b"new content")):
            response = self.url_open(url, data=json.dumps(body), headers={"Content-Type": "application/json"})
        self.dms_file.invalidate_recordset()
        return response

    def _assert_not_saved(self, url):
        with mute_logger(CONTROLLERS):
            response = self._post_save(url)
        self.assertEqual(response.json()["error"], 1)
        self.assertEqual(base64.b64decode(self.dms_file.content), ORIGINAL)

    def test_editor_page_renders_the_dms_config(self):
        self.authenticate("oo_dms_editor", "oo_dms_editor")

        response = self.url_open(f"/onlyoffice/dms/editor/{self.dms_file.id}")

        self.assertEqual(response.status_code, 200)
        config = json.loads(re.search(r"var config = (.*);\n", response.text).group(1))
        self.assertEqual(config["document"]["title"], "test_document.docx")
        self.assertIn(f"onlyoffice/dms/file/content/{self.dms_file.id}?", config["document"]["url"])
        self.assertIn(f"onlyoffice/dms/editor/callback/{self.dms_file.id}?", config["editorConfig"]["callbackUrl"])
        self.assertEqual(config["editorConfig"]["mode"], "edit")
        self.assertRegex(response.text, r"odoo_custom_functions_init\.js\?v=\w+")

    def test_save_callback_writes_the_new_content(self):
        token = jwt_utils.encode_payload(self.env, {"id": self.editor.id}, INTERNAL_SECRET)
        body = {"status": 2, "url": "http://docserver/cache/files/new.docx"}

        with patch(URLOPEN, return_value=io.BytesIO(b"new content")) as urlopen:
            response = self.url_open(
                f"/onlyoffice/dms/editor/callback/{self.dms_file.id}?oo_security_token={token}",
                data=json.dumps(body),
                headers={"Content-Type": "application/json"},
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"error": 0})
        urlopen.assert_called_once_with(body["url"])
        self.dms_file.invalidate_recordset()
        self.assertEqual(base64.b64decode(self.dms_file.content), b"new content")
        self.assertEqual(self.dms_file.oo_version, 1)

    def test_editor_pages_escape_the_user_name(self):
        self.directory.oo_link_access = "edit"
        self.editor.name = "Test <b>Editor</b>"
        self.authenticate("oo_dms_editor", "oo_dms_editor")

        for url in (f"/onlyoffice/dms/editor/{self.dms_file.id}", self._shared_editor_url()):
            with self.subTest(url=url):
                response = self.url_open(url)
                self.assertNotIn("<b>Editor", response.text)
                self.assertEqual(self._editor_config(response)["editorConfig"]["user"]["name"], self.editor.name)

    def test_shared_editor_opens_the_content_of_the_file_for_a_visitor(self):
        for link_access in ("view", "edit"):
            with self.subTest(link_access=link_access):
                self.directory.oo_link_access = link_access
                config = self._editor_config(self.url_open(self._shared_editor_url()))
                self.assertEqual(self.url_open(self._path(config["document"]["url"])).content, ORIGINAL)

    def test_shared_editor_saves_with_the_access_token_of_the_file(self):
        self.directory.oo_link_access = "edit"

        config = self._editor_config(self.url_open(self._shared_editor_url()))
        response = self._post_save(self._path(config["editorConfig"]["callbackUrl"]))

        self.assertEqual(response.json(), {"error": 0})
        self.assertEqual(base64.b64decode(self.dms_file.content), b"new content")

    def test_share_callback_needs_the_access_token_of_the_file(self):
        self.directory.oo_link_access = "edit"

        for access_token in (None, "wrong", self.other_file._portal_ensure_token()):
            with self.subTest(access_token=access_token):
                self._assert_not_saved(self._share_callback_url(access_token))

    def test_share_link_does_not_change_a_locked_file(self):
        self.directory.oo_link_access = "edit"
        self.dms_file.locked_by = self.env.ref("base.user_admin")

        config = self._editor_config(self.url_open(self._shared_editor_url()))

        self.assertEqual(config["editorConfig"]["mode"], "view")
        self.assertNotIn("callbackUrl", config["editorConfig"])
        self._assert_not_saved(self._share_callback_url(self.dms_file.access_token))

    def test_share_link_does_not_change_a_format_that_cannot_be_edited(self):
        self.directory.oo_link_access = "edit"
        self.dms_file.name = "test_document.odt"

        config = self._editor_config(self.url_open(self._shared_editor_url()))

        self.assertEqual(config["editorConfig"]["mode"], "view")
        self.assertNotIn("callbackUrl", config["editorConfig"])
        self._assert_not_saved(self._share_callback_url(self.dms_file.access_token))

    def test_the_creator_of_a_document_gets_the_editor_role(self):
        self.authenticate("oo_dms_editor", "oo_dms_editor")

        for can_write in (True, False):
            with self.subTest(can_write=can_write):
                self.access_group.perm_write = can_write
                response = self.make_jsonrpc_request(
                    "/onlyoffice/dms/file/create",
                    {"directory_id": self.directory.id, "supported_format": "docx", "title": f"New {can_write}"},
                )
                result = json.loads(response)
                self.assertIsNone(result["error"])
                role = self.env["dms.file"].browse(result["file_id"]).oo_user_access_ids
                self.assertEqual((role.user_id, role.role), (self.editor, "edit"))
