# Copyright (C) 2026 Data Dance s.r.o., Ascensio System SIA
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0-standalone.html).

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError
from odoo.fields import Command
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger
from odoo.tools.binary import BinaryBytes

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
                "content": BinaryBytes(b"PK\x03\x04"),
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
                "content": BinaryBytes(b"PK\x03\x04"),
            }
        )
        self.env["onlyoffice.dms.file.access.user"].create(
            {
                "file_id": file2.id,
                "user_id": self.env.user.id,
                "role": "view",
            }
        )
        with mute_logger("odoo.sql_db"), self.assertRaises(IntegrityError):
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
                "content": BinaryBytes(b"data"),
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
class TestOnlyofficeDmsRoleResolution(TransactionCase):
    """The ONLYOFFICE role that a user gets on a DMS file."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        dms_user = "base.group_user,dms.group_dms_user"
        cls.member = new_test_user(cls.env, login="oo_role_member", groups=dms_user)
        cls.outsider = new_test_user(cls.env, login="oo_role_outsider", groups=dms_user)
        cls.commenters, cls.viewers = cls.env["dms.access.group"].create(
            [
                {
                    "name": "Test OO Commenters",
                    "perm_create": True,
                    "perm_write": True,
                    "oo_role": "commenter",
                    "explicit_user_ids": [(6, 0, cls.member.ids)],
                },
                {"name": "Test OO Viewers", "oo_role": "view", "explicit_user_ids": [(6, 0, cls.member.ids)]},
            ]
        )
        storage = cls.env["dms.storage"].create({"name": "Test OO Role Storage", "save_type": "database"})
        directory = cls.env["dms.directory"].create(
            {
                "name": "Test OO Role Directory",
                "is_root_directory": True,
                "storage_id": storage.id,
                "group_ids": [(6, 0, (cls.commenters | cls.viewers).ids)],
            }
        )
        cls.dms_file = cls.env["dms.file"].create(
            {"name": "roles.docx", "directory_id": directory.id, "content": BinaryBytes(b"PK\x03\x04")}
        )

    def _override(self, role):
        return self.env["onlyoffice.dms.file.access.user"].create(
            {"file_id": self.dms_file.id, "user_id": self.member.id, "role": role}
        )

    def _create_private_file(self):
        private_directory = self.dms_file.directory_id.copy({"name": "Test OO Private Directory", "group_ids": False})
        return self.dms_file.copy({"directory_id": private_directory.id})

    def test_the_most_permissive_group_role_wins(self):
        self.assertEqual(self.dms_file.get_oo_role_for_user(self.member), "commenter")

        self.viewers.oo_role = "edit"

        self.assertEqual(self.dms_file.get_oo_role_for_user(self.member), "edit")

    def test_the_override_of_the_user_wins_over_the_groups(self):
        override = self._override("view")

        self.assertEqual(self.dms_file.get_oo_role_for_user(self.member), "view")
        self.assertEqual(override.oo_dir_role, "commenter")

    def test_the_override_applies_while_the_file_is_edited_in_a_form(self):
        self._override("view")

        self.assertEqual(self.dms_file.new(origin=self.dms_file).get_oo_role_for_user(self.member), "view")

    def test_only_a_user_who_can_write_the_file_changes_its_roles(self):
        self._override("view")
        reader = new_test_user(self.env, login="oo_role_reader", groups="base.group_user,dms.group_dms_user")
        self.viewers.explicit_user_ids = reader
        self.env.invalidate_all()

        def roles_as(user):
            roles = self.env["onlyoffice.dms.file.access.user"].with_user(user)
            return roles.search([("file_id", "=", self.dms_file.id)])

        self.assertFalse(roles_as(self.outsider))
        for user in (self.outsider, reader):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                roles_as(user).create({"file_id": self.dms_file.id, "user_id": user.id, "role": "none"})
        self.assertEqual(roles_as(reader).role, "view")
        with self.assertRaises(AccessError):
            roles_as(reader).role = "none"
        with self.assertRaises(AccessError):
            roles_as(reader).unlink()
        roles_as(self.member).role = "commenter"
        self.assertEqual(self.dms_file.get_oo_role_for_user(self.member), "commenter")

    def test_a_role_does_not_move_to_a_file_that_the_user_cannot_write(self):
        private_file = self._create_private_file()
        role = self._override("none").with_user(self.member)
        self.env.invalidate_all()

        with self.assertRaises(AccessError):
            role.file_id = private_file.id

    def _create_file_with_role_lines(self, name, commands):
        return self.env["dms.file"].create(
            {
                "name": name,
                "directory_id": self.dms_file.directory_id.id,
                "content": BinaryBytes(b"PK\x03\x04"),
                "oo_user_access_ids": commands,
            }
        )

    def test_a_user_who_can_write_the_folder_creates_a_file_with_role_lines(self):
        roles = [(self.member, "edit"), (self.outsider, "none")]

        with self.with_user(self.member.login):
            new_file = self._create_file_with_role_lines(
                "new.docx",
                [Command.create({"user_id": user.id, "role": role}) for user, role in roles],
            )

        self.assertRecordValues(
            new_file.oo_user_access_ids,
            [{"user_id": user.id, "role": role, "create_uid": self.member.id} for user, role in roles],
        )

    def test_a_new_file_writes_role_lines_with_the_rights_of_the_user(self):
        commands = {
            "update": lambda role: Command.update(role.id, {"role": "edit"}),
            "delete": lambda role: Command.delete(role.id),
            "unlink": lambda role: Command.unlink(role.id),
            "link": lambda role: Command.link(role.id),
            "set": lambda role: Command.set(role.ids),
        }
        own_role, private_file = self._override("none"), self._create_private_file()

        for name, command in commands.items():
            role = own_role.copy({"file_id": private_file.copy().id})
            with self.subTest(command=name), self.with_user(self.member.login), self.assertRaises(AccessError):
                self._create_file_with_role_lines(f"{name}.docx", [command(role)])

    def test_a_user_without_dms_access_has_no_role(self):
        self.assertEqual(self.dms_file.get_oo_role_for_user(self.outsider), "none")

    def test_the_offered_roles_depend_on_the_dms_access_and_the_format(self):
        def offered(level, name):
            model = self.env["onlyoffice.dms.file.access.user"].with_context(depending_on=level, file_name=name)
            return [role for role, _label in model.oo_role_dynamic_values()]

        self.assertEqual(offered("write", "a.docx"), ["none", "view", "commenter", "reviewer", "edit"])
        self.assertEqual(offered("write", "a.xlsx"), ["none", "view", "commenter", "custom_filter", "edit"])
        self.assertEqual(offered("read", "a.docx"), ["none", "view"])
        self.assertEqual(offered("none", "a.docx"), ["none"])
