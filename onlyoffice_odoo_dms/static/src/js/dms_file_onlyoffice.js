/** @odoo-module **/
/**
 * Copyright (C) 2026 Data Dance s.r.o.
 * License LGPL-3.0 or later (https://www.gnuorg/licenses/agpl.html).
 */

import { FileKanbanController } from "@dms/js/views/file_kanban_controller.esm"
import { FileKanbanView } from "@dms/js/views/file_kanban_view.esm"
import { FileListController } from "@dms/js/views/file_list_controller.esm"
import { FileListView } from "@dms/js/views/file_list_view.esm"
import { Component, proxy, signal, t, useOnChange, useProps } from "@odoo/owl"
import { Dialog } from "@web/core/dialog/dialog"
import { _t } from "@web/core/l10n/translation"
import { rpc } from "@web/core/network/rpc"
import { registry } from "@web/core/registry"
import { KeepLast } from "@web/core/utils/concurrency"
import { useService } from "@web/core/utils/hooks"
import { patch } from "@web/core/utils/patch"

const FORMATS = [
  {
    ext: "docx",
    icon: "docx.svg",
    label: _t("Document"),
  },
  {
    ext: "xlsx",
    icon: "xlsx.svg",
    label: _t("Spreadsheet"),
  },
  {
    ext: "pptx",
    icon: "pptx.svg",
    label: _t("Presentation"),
  },
  {
    ext: "pdf",
    icon: "pdf.svg",
    label: _t("PDF Form"),
  },
]

/**
 * Dialog that lets a user create a blank ONLYOFFICE document inside a DMS directory.
 */
export class DmsCreateOnlyofficeDialog extends Component {
  static template = "onlyoffice_odoo_dms.DmsCreateOnlyofficeDialog"

  static components = { Dialog }

  props = useProps({
    close: t.function(),
    directoryId: t.number(),
    onCreated: t.function().optional(),
  })

  setup() {
    this.notification = useService("notification")
    this.state = proxy({
      format: "docx",
      loading: false,
      title: _t("New Document"),
    })
  }

  get dialogTitle() {
    return _t("New ONLYOFFICE Document")
  }

  get formats() {
    return FORMATS
  }

  async onCreate() {
    if (!this.state.title.trim()) {
      this.notification.add(_t("Please enter a Document name."), { type: "warning" })
      return
    }
    this.state.loading = true
    try {
      const raw = await rpc("/onlyoffice/dms/file/create", {
        directory_id: this.props.directoryId,
        supported_format: this.state.format,
        title: this.state.title.trim(),
      })
      const result = JSON.parse(raw)
      if (result.error) {
        this.notification.add(result.error, { type: "danger" })
      } else {
        if (this.props.onCreated) {
          this.props.onCreated(result.file_id)
        }
        this.props.close()
      }
    } catch {
      this.notification.add(_t("An unexpected error occurred while creating the document."), { type: "danger" })
    } finally {
      this.state.loading = false
    }
  }
}

registry.category("dialogs").add("onlyoffice_dms_create_dialog", DmsCreateOnlyofficeDialog)

// ── Patch the DMS list + kanban controllers to expose openCreateOnlyofficeDialog ──

function createOnlyofficeCreateExtension() {
  return {
    _ooGetDirectoryId() {
      if (!this.props.domain) {
        return false
      }
      for (const item of this.props.domain) {
        if (
          Array.isArray(item) &&
          item.length === 3 &&
          item[0] === "directory_id" &&
          ["=", "child_of"].includes(item[1])
        ) {
          return item[2]
        }
      }
      return false
    },

    openCreateOnlyofficeDialog() {
      const directoryId = this._ooGetDirectoryId()
      if (directoryId === false) {
        return
      }

      const controllerID = this.actionService.currentController.jsId
      this.dialogService.add(DmsCreateOnlyofficeDialog, {
        directoryId,
        onCreated: (fileId) => {
          this.actionService.restore(controllerID)
          this.actionService.doAction({
            context: {
              file_id: fileId,
              mode: "edit",
            },
            name: "Edit in ONLYOFFICE",
            tag: "onlyoffice_dms.editor",
            type: "ir.actions.client",
          })
        },
      })
    },

    setup() {
      super.setup()
      this.dialogService = useService("dialog")
      this.ooCanCreate = signal(false)
      const keepLast = new KeepLast()

      const readCanCreate = async (directoryId) => {
        if (directoryId === false) {
          return false
        }
        const [directory] = await this.orm.read("dms.directory", [directoryId], ["permission_create"])
        return directory?.permission_create || false
      }

      useOnChange(
        () => [this._ooGetDirectoryId()],
        async (directoryId) => {
          this.ooCanCreate.set(await keepLast.add(readCanCreate(directoryId)))
        },
      )
    },
  }
}

patch(FileListController.prototype, createOnlyofficeCreateExtension())
patch(FileKanbanController.prototype, createOnlyofficeCreateExtension())

// Point the DMS views at our extended button templates
FileListView.buttonTemplate = "onlyoffice_odoo_dms.ListButtonsExtension"
FileKanbanView.buttonTemplate = "onlyoffice_odoo_dms.KanbanButtonsExtension"
