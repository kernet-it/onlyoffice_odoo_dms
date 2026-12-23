/** @odoo-module **/
/**
 * Copyright (C) 2026 Data Dance s.r.o., Ascensio System SIA
 * License LGPL-3.0 or later (https://www.gnuorg/licenses/agpl.html).
 */

import { Component, useProps } from "@odoo/owl"
import { _t } from "@web/core/l10n/translation"
import { registry } from "@web/core/registry"
import { Layout } from "@web/search/layout"
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin"

/**
 * Client action that embeds the ONLYOFFICE DMS editor in an iframe
 * inside the Odoo shell so the top bar, menu and breadcrumbs remain visible.
 *
 * Registered as tag: "onlyoffice_dms.editor"
 *
 * Expected action context:
 *   - file_id  {Number}  — dms.file record id
 *   - mode     {String}  — "edit" (default) or "view"
 */
export class OnlyofficeDmsEditorAction extends Component {
  static template = "onlyoffice_odoo_dms.EditorAction"

  static components = { Layout }

  props = useProps(standardActionServiceProps)

  setup() {
    const { file_id: fileId, mode } = this.props.action.context || {}
    const isPreview = mode === "view"
    this.editorUrl = `/onlyoffice/dms/editor/${fileId}${isPreview ? "?mode=view" : ""}`
    this.env.config.setDisplayName(isPreview ? _t("Preview in ONLYOFFICE") : _t("Edit in ONLYOFFICE"))
  }
}

registry.category("actions").add("onlyoffice_dms.editor", OnlyofficeDmsEditorAction)
