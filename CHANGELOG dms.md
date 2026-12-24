# Change Log

## 1.0.0

## Added

- creation files
- editing files
- viewing files
- collaboration editing
- sharing permissions
- compatible with Odoo 20

## Fixed

- any internal user could read, change and delete the ONLYOFFICE roles of every file
- the editor of a shared link could not load the file, and a save through a shared link did not check the access token
  of the file
- a shared link could change a file that a user had locked, and opened formats that cannot be edited, such as ODT or
  CSV, in edit mode
- a user name with HTML could break out of the script of the editor page
- the last author of a file became the public user after two saves in a row by the same user
- the ONLYOFFICE role of a user was ignored while the form of the file had unsaved changes
- the create dialog and the ONLYOFFICE role lists were in English for every user
