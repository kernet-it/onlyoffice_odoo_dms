# Copyright (C) 2026 Data Dance s.r.o., Ascensio System SIA
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0-standalone.html).

import base64

from odoo.exceptions import AccessError
from odoo.fields import Command
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.onlyoffice_odoo_dms.models.onlyoffice_dms_access import (
    _ROLES_ALL,
    _ROLES_READONLY,
    _filter_roles_by_file,
)


@tagged("post_install", "-at_install")
class TestFilterRolesByFile(TransactionCase):
    """Unit tests for the _filter_roles_by_file helper (pure logic, no DB)."""

    def test_no_file_name_returns_roles_unchanged(self):
        result = _filter_roles_by_file(_ROLES_ALL, None)
        self.assertEqual(result, _ROLES_ALL)

    def test_empty_file_name_returns_roles_unchanged(self):
        result = _filter_roles_by_file(_ROLES_ALL, "")
        self.assertEqual(result, _ROLES_ALL)

    def test_roles_readonly_is_subset_of_roles_all(self):
        all_keys = {key for key, _ in _ROLES_ALL}
        for key, _ in _ROLES_READONLY:
            self.assertIn(key, all_keys, msg=f"Role '{key}' in _ROLES_READONLY not found in _ROLES_ALL")

    def test_none_role_present_in_all_lists(self):
        all_keys = {key for key, _ in _ROLES_ALL}
        readonly_keys = {key for key, _ in _ROLES_READONLY}
        self.assertIn("none", all_keys)
        self.assertIn("none", readonly_keys)

    def test_edit_role_in_roles_all(self):
        all_keys = {key for key, _ in _ROLES_ALL}
        self.assertIn("edit", all_keys)

    def test_edit_role_not_in_roles_readonly(self):
        readonly_keys = {key for key, _ in _ROLES_READONLY}
        self.assertNotIn("edit", readonly_keys)

    def test_roles_all_not_empty(self):
        self.assertTrue(len(_ROLES_ALL) > 0)

    def test_roles_all_are_tuples_of_two_strings(self):
        for item in _ROLES_ALL:
            self.assertIsInstance(item, tuple)
            self.assertEqual(len(item), 2)
            self.assertIsInstance(item[0], str)
            self.assertIsInstance(item[1], str)


@tagged("post_install", "-at_install")
class TestOnlyofficeDmsFileAccessUser(TransactionCase):
    """Integration tests for the onlyoffice.dms.file.access.user model."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.storage = cls.env["dms.storage"].create(
            {
                "name": "Test OO Storage",
                "save_type": "database",
            }
        )
        cls.directory = cls.env["dms.directory"].create(
            {
                "name": "Test OO Directory",
                "is_root_directory": True,
                "storage_id": cls.storage.id,
            }
        )
        cls.dms_file = cls.env["dms.file"].create(
            {
                "name": "test_document.docx",
                "directory_id": cls.directory.id,
                "content": base64.b64encode(b"PK\x03\x04"),
            }
        )

    def test_create_user_access_record_view_role(self):
        access = self.env["onlyoffice.dms.file.access.user"].create(
            {
                "file_id": self.dms_file.id,
                "user_id": self.env.user.id,
                "role": "view",
            }
        )
        self.assertEqual(access.role, "view")
        self.assertEqual(access.file_id, self.dms_file)
        self.assertEqual(access.user_id, self.env.user)

    def test_create_user_access_record_edit_role(self):
        user2 = self.env["res.users"].create({"name": "OO Editor", "login": "oo_editor"})
        access = self.env["onlyoffice.dms.file.access.user"].create(
            {
                "file_id": self.dms_file.id,
                "user_id": user2.id,
                "role": "edit",
            }
        )
        self.assertEqual(access.role, "edit")

    def test_unique_user_file_constraint_raises(self):
        file2 = self.env["dms.file"].create(
            {
                "name": "unique_test.docx",
                "directory_id": self.directory.id,
                "content": base64.b64encode(b"PK\x03\x04"),
            }
        )
        self.env["onlyoffice.dms.file.access.user"].create(
            {
                "file_id": file2.id,
                "user_id": self.env.user.id,
                "role": "view",
            }
        )
        with self.assertRaises(Exception):  # noqa: B017
            self.env["onlyoffice.dms.file.access.user"].create(
                {
                    "file_id": file2.id,
                    "user_id": self.env.user.id,
                    "role": "edit",
                }
            )

    def test_oo_is_viewable_for_docx(self):
        self.assertTrue(self.dms_file.oo_is_viewable)

    def test_oo_is_editable_for_docx(self):
        self.assertTrue(self.dms_file.oo_is_editable)

    def test_oo_is_not_editable_for_unknown_ext(self):
        unknown_file = self.env["dms.file"].create(
            {
                "name": "archive.xyz_not_supported",
                "directory_id": self.directory.id,
                "content": base64.b64encode(b"data"),
            }
        )
        self.assertFalse(unknown_file.oo_is_editable)

    def test_directory_link_access_default_none(self):
        self.assertEqual(self.directory.oo_link_access, "none")

    def test_directory_link_access_set(self):
        self.directory.oo_link_access = "view"
        self.assertEqual(self.directory.oo_link_access, "view")

    def test_get_oo_effective_link_access_inherits_from_parent(self):
        sub_dir = self.env["dms.directory"].create(
            {
                "name": "Sub OO Directory",
                "parent_id": self.directory.id,
            }
        )
        self.directory.oo_link_access = "commenter"
        effective = sub_dir._get_oo_effective_link_access()
        self.assertEqual(effective, "commenter")

    def test_get_oo_effective_link_access_child_overrides_parent(self):
        sub_dir = self.env["dms.directory"].create(
            {
                "name": "Sub OO Dir Override",
                "parent_id": self.directory.id,
            }
        )
        self.directory.oo_link_access = "view"
        sub_dir.oo_link_access = "edit"
        effective = sub_dir._get_oo_effective_link_access()
        self.assertEqual(effective, "edit")


@tagged("post_install", "-at_install")
class TestOnlyofficeDmsRoleAccess(TransactionCase):
    """Who sees and changes the ONLYOFFICE roles of a DMS file."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        dms_user = "base.group_user,dms.group_dms_user"
        cls.writer, cls.reader, cls.outsider = (
            new_test_user(cls.env, login=f"oo_role_{name}", groups=dms_user)
            for name in ("writer", "reader", "outsider")
        )
        groups = cls.env["dms.access.group"].create(
            [
                {
                    "name": "Test OO Writers",
                    "perm_create": True,
                    "perm_write": True,
                    "explicit_user_ids": [(6, 0, cls.writer.ids)],
                },
                {"name": "Test OO Readers", "explicit_user_ids": [(6, 0, cls.reader.ids)]},
            ]
        )
        storage = cls.env["dms.storage"].create({"name": "Test OO Role Storage", "save_type": "database"})
        directory, private_directory = cls.env["dms.directory"].create(
            [
                {"name": name, "is_root_directory": True, "storage_id": storage.id, "group_ids": [(6, 0, group_ids)]}
                for name, group_ids in (("Test OO Role Directory", groups.ids), ("Test OO Private Directory", []))
            ]
        )
        cls.dms_file, cls.private_file = cls.env["dms.file"].create(
            [
                {"name": "roles.docx", "directory_id": folder.id, "content": base64.b64encode(b"PK\x03\x04")}
                for folder in (directory, private_directory)
            ]
        )
        cls.role = cls.env["onlyoffice.dms.file.access.user"].create(
            {"file_id": cls.dms_file.id, "user_id": cls.writer.id, "role": "view"}
        )

    def setUp(self):
        super().setUp()
        self.env.invalidate_all()

    def _roles_as(self, user):
        roles = self.env["onlyoffice.dms.file.access.user"].with_user(user)
        return roles.search([("file_id", "=", self.dms_file.id)])

    def _assert_cannot_change_roles(self, user):
        role = self.role.with_user(user)
        with self.assertRaises(AccessError):
            role.create({"file_id": self.dms_file.id, "user_id": self.outsider.id, "role": "none"})
        with self.assertRaises(AccessError):
            role.role = "none"
        with self.assertRaises(AccessError):
            role.unlink()

    def test_a_user_who_can_write_the_file_changes_its_roles(self):
        self._roles_as(self.writer).role = "commenter"
        self.assertEqual(self.role.role, "commenter")

        self.role.with_user(self.writer).create(
            {"file_id": self.dms_file.id, "user_id": self.reader.id, "role": "view"}
        )
        self.assertEqual(self.dms_file.oo_user_access_ids.user_id, self.writer | self.reader)

        self._roles_as(self.writer).unlink()
        self.assertFalse(self.dms_file.oo_user_access_ids)

    def test_a_user_who_can_read_the_file_only_sees_its_roles(self):
        self.assertEqual(self._roles_as(self.reader).role, "view")
        self._assert_cannot_change_roles(self.reader)

    def test_a_user_without_access_to_the_file_does_not_see_its_roles(self):
        self.assertFalse(self._roles_as(self.outsider))
        with self.assertRaises(AccessError):
            self.role.with_user(self.outsider).read(["role"])
        self._assert_cannot_change_roles(self.outsider)

    def test_an_internal_user_without_the_dms_group_only_sees_the_roles(self):
        self.writer.groups_id = self.env.ref("base.group_user")

        self.assertEqual(self._roles_as(self.writer).role, "view")
        self._assert_cannot_change_roles(self.writer)

    def test_a_user_of_another_company_does_not_see_the_roles(self):
        self.dms_file.storage_id.company_id = self.env["res.company"].create({"name": "Test OO Company"})
        self.env.invalidate_all()

        self.assertFalse(self._roles_as(self.writer))
        self._assert_cannot_change_roles(self.writer)

    def test_the_roles_of_a_locked_file_are_changed_only_by_its_lock_owner(self):
        self.dms_file.locked_by = self.env.ref("base.user_admin")
        self._assert_cannot_change_roles(self.writer)

        self.dms_file.locked_by = self.writer
        self._roles_as(self.writer).role = "commenter"
        self.assertEqual(self.role.role, "commenter")

    def test_a_role_does_not_move_to_a_file_that_the_user_cannot_write(self):
        with self.assertRaises(AccessError):
            self.role.with_user(self.writer).file_id = self.private_file.id

    def _create_file_with_role_lines(self, name, commands):
        return self.env["dms.file"].create(
            {
                "name": name,
                "directory_id": self.dms_file.directory_id.id,
                "content": base64.b64encode(b"PK\x03\x04"),
                "oo_user_access_ids": commands,
            }
        )

    def test_a_user_who_can_write_the_folder_creates_a_file_with_role_lines(self):
        roles = [(self.writer, "edit"), (self.outsider, "none")]

        with self.with_user(self.writer.login):
            new_file = self._create_file_with_role_lines(
                "new.docx",
                [Command.create({"user_id": user.id, "role": role}) for user, role in roles],
            )

        self.assertRecordValues(
            new_file.oo_user_access_ids,
            [{"user_id": user.id, "role": role, "create_uid": self.writer.id} for user, role in roles],
        )

    def test_a_new_file_writes_role_lines_with_the_rights_of_the_user(self):
        commands = {
            "update": lambda role: Command.update(role.id, {"role": "edit"}),
            "delete": lambda role: Command.delete(role.id),
            "unlink": lambda role: Command.unlink(role.id),
            "link": lambda role: Command.link(role.id),
            "set": lambda role: Command.set(role.ids),
        }
        for name, command in commands.items():
            role = self.role.copy({"file_id": self.private_file.copy().id})
            with self.subTest(command=name), self.with_user(self.writer.login), self.assertRaises(AccessError):
                self._create_file_with_role_lines(f"{name}.docx", [command(role)])
