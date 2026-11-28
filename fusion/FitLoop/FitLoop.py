"""FitLoop add-in for Autodesk Fusion.

Two commands in Utilities > Add-ins (Solid workspace):

* FitLoop: Export fit samples. Pick a user parameter, a test body (the real contact zone,
  for example a thin slice of a lid and its rail), the values to try, and the print
  conditions. FitLoop sets the parameter to each value, exports the body as 3MF with the
  value in the file name, restores the original value, and records the run in
  fitloop-ledger.json in the chosen folder.
* FitLoop: Apply fit. Choose the sample that fit (or let FitLoop suggest one from the
  results recorded in the ledger), confirm, and FitLoop writes the value to the parameter.

Nothing changes in the model without a confirmation, and every change is one undoable step.
"""

import json
import os
import sys
import traceback

import adsk.core
import adsk.fusion

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import fit_loop  # noqa: E402

PANEL_ID = "SolidScriptsAddinsPanel"
EXPORT_ID = "traceforge_fitloop_export"
APPLY_ID = "traceforge_fitloop_apply"
SETTINGS = os.path.join(HERE, "last-settings.json")

handlers = []


def app_ui():
    app = adsk.core.Application.get()
    return app, app.userInterface


def design():
    app, _ = app_ui()
    product = adsk.fusion.Design.cast(app.activeProduct)
    if not product:
        raise fit_loop.FitLoopError("Open a Fusion design first.")
    return product


def report_errors(function):
    def wrapper(*args):
        try:
            function(*args)
        except fit_loop.FitLoopError as error:
            app_ui()[1].messageBox(str(error), "FitLoop")
        except Exception:  # Fusion swallows exceptions from handlers; show them instead.
            app_ui()[1].messageBox("FitLoop failed:\n" + traceback.format_exc(), "FitLoop")
    return wrapper


def read_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return {}


def write_settings(values):
    try:
        with open(SETTINGS, "w", encoding="utf-8") as stream:
            json.dump(values, stream, indent=2)
    except OSError:
        pass


def parameter_value_mm(param):
    """User parameters store lengths in cm internally."""
    units = design().unitsManager
    return round(units.convert(param.value, units.internalUnits, "mm"), 4)


def set_parameter_mm(param, value):
    param.expression = f"{value} mm"
    adsk.doEvents()


# ---------------------------------------------------------------- export command

class ExportCreated(adsk.core.CommandCreatedEventHandler):
    @report_errors
    def notify(self, args):
        cmd = args.command
        inputs = cmd.commandInputs
        saved = read_settings()
        params = design().userParameters
        if params.count == 0:
            raise fit_loop.FitLoopError("Add a user parameter for the clearance first (Modify > Change Parameters).")
        choice = inputs.addDropDownCommandInput("param", "Clearance parameter",
                                                adsk.core.DropDownStyles.TextListDropDownStyle)
        for index in range(params.count):
            name = params.item(index).name
            choice.listItems.add(name, name == saved.get("param", name if index == 0 else ""))
        body = inputs.addSelectionInput("body", "Test body", "Select the body that holds the contact zone")
        body.addSelectionFilter("SolidBodies")
        body.setSelectionLimits(1, 1)
        inputs.addStringValueInput("values", "Values (mm)", saved.get("values", "0.10, 0.20, 0.30"))
        inputs.addStringValueInput("printer", "Printer", saved.get("printer", ""))
        inputs.addStringValueInput("material", "Material", saved.get("material", ""))
        inputs.addStringValueInput("nozzle", "Nozzle (mm)", saved.get("nozzle", "0.4"))
        inputs.addStringValueInput("layer_height", "Layer height (mm)", saved.get("layer_height", "0.2"))
        inputs.addStringValueInput("orientation", "Orientation", saved.get("orientation", "flat"))
        on_execute = ExportExecute()
        cmd.execute.add(on_execute)
        handlers.append(on_execute)


class ExportExecute(adsk.core.CommandEventHandler):
    @report_errors
    def notify(self, args):
        _, ui = app_ui()
        inputs = args.command.commandInputs
        product = design()
        name = inputs.itemById("param").selectedItem.name
        param = product.userParameters.itemByName(name)
        body = adsk.fusion.BRepBody.cast(inputs.itemById("body").selection(0).entity)
        values = fit_loop.parse_values(inputs.itemById("values").value)
        conditions = {key: inputs.itemById(key).value.strip() for key in fit_loop.CONDITIONS}
        write_settings({"param": name, "values": inputs.itemById("values").value, **conditions})

        dialog = ui.createFolderDialog()
        dialog.title = "Folder for the 3MF samples and the ledger"
        if dialog.showDialog() != adsk.core.DialogResults.DialogOK:
            return
        folder = dialog.folder
        ledger_path = os.path.join(folder, fit_loop.LEDGER_NAME)
        part = product.rootComponent.name or "part"
        if os.path.exists(ledger_path):
            ledger = fit_loop.load(ledger_path)
            if ledger["parameter"] != name:
                raise fit_loop.FitLoopError(f"{ledger_path} tracks '{ledger['parameter']}'. Pick another folder.")
        else:
            ledger = fit_loop.new_ledger(part, name)

        original_expression = param.expression
        original = parameter_value_mm(param)
        exporter = product.exportManager
        files = []
        progress = ui.createProgressDialog()
        progress.show("FitLoop", "Exporting %v of %m samples", 0, len(values), 0)
        try:
            for index, value in enumerate(values):
                set_parameter_mm(param, value)
                product.computeAll()
                file_name = fit_loop.sample_name(ledger["part"], name, value)
                options = exporter.createC3MFExportOptions(body, os.path.join(folder, file_name))
                if not exporter.execute(options):
                    raise fit_loop.FitLoopError(f"Export failed for {file_name}.")
                files.append(file_name)
                progress.progressValue = index + 1
        finally:
            param.expression = original_expression
            product.computeAll()
            progress.hide()
        run = fit_loop.add_run(ledger, values, original, conditions, files)
        fit_loop.save(ledger_path, ledger)
        ui.messageBox(
            f"Exported {len(files)} samples to\n{folder}\n\nRun {run['id']}: {', '.join(files)}\n\n"
            f"Print them, then record each result with Apply fit or with\n"
            f"fit-loop record \"{ledger_path}\" --value 0.2 --result good",
            "FitLoop")


# ----------------------------------------------------------------- apply command

class ApplyCreated(adsk.core.CommandCreatedEventHandler):
    @report_errors
    def notify(self, args):
        _, ui = app_ui()
        dialog = ui.createFileDialog()
        dialog.title = "Open the FitLoop ledger"
        dialog.filter = "FitLoop ledger (*.json)"
        if dialog.showOpen() != adsk.core.DialogResults.DialogOK:
            return
        ledger_path = dialog.filename
        ledger = fit_loop.load(ledger_path)
        run = fit_loop.find_run(ledger)
        cmd = args.command
        inputs = cmd.commandInputs
        inputs.addTextBoxCommandInput("info", "", f"Run {run['id']} · {ledger['parameter']} · "
                                      f"{run.get('printer', '?')} / {run.get('material', '?')} / "
                                      f"{run.get('orientation', '?')}", 2, True)
        for sample in run["samples"]:
            dropdown = inputs.addDropDownCommandInput(f"s_{sample['value']}", f"{sample['value']:.2f} mm",
                                                      adsk.core.DropDownStyles.TextListDropDownStyle)
            for option in ("not tested",) + fit_loop.RESULTS:
                dropdown.listItems.add(option, option == (sample["result"] or "not tested"))
        on_execute = ApplyExecute(ledger_path)
        cmd.execute.add(on_execute)
        handlers.append(on_execute)


class ApplyExecute(adsk.core.CommandEventHandler):
    def __init__(self, ledger_path):
        super().__init__()
        self.ledger_path = ledger_path

    @report_errors
    def notify(self, args):
        _, ui = app_ui()
        ledger = fit_loop.load(self.ledger_path)
        run = fit_loop.find_run(ledger)
        inputs = args.command.commandInputs
        for sample in run["samples"]:
            choice = inputs.itemById(f"s_{sample['value']}").selectedItem.name
            if choice in fit_loop.RESULTS and choice != sample["result"]:
                fit_loop.record(ledger, sample["value"], choice, run["id"])
        fit_loop.save(self.ledger_path, ledger)
        conditions = {key: run.get(key) for key in fit_loop.CONDITIONS}
        advice = fit_loop.recommend(ledger, **conditions)
        if "value" not in advice:
            ui.messageBox(advice["message"] + "\n\nThe model was not changed.", "FitLoop")
            return
        param = design().userParameters.itemByName(ledger["parameter"])
        if not param:
            raise fit_loop.FitLoopError(f"This design has no parameter '{ledger['parameter']}'.")
        current = parameter_value_mm(param)
        answer = ui.messageBox(
            f"{advice['message']}\n\nSet {ledger['parameter']} from {current} mm to {advice['value']} mm?",
            "FitLoop", adsk.core.MessageBoxButtonTypes.YesNoButtonType)
        if answer != adsk.core.DialogResults.DialogYes:
            return
        set_parameter_mm(param, advice["value"])
        fit_loop.mark_applied(ledger, advice["value"], current, run["id"])
        fit_loop.save(self.ledger_path, ledger)


# ----------------------------------------------------------------- registration

def add_command(ui, command_id, name, tooltip, created):
    definition = ui.commandDefinitions.itemById(command_id)
    if not definition:
        definition = ui.commandDefinitions.addButtonDefinition(command_id, name, tooltip)
    definition.commandCreated.add(created)
    handlers.append(created)
    panel = ui.allToolbarPanels.itemById(PANEL_ID)
    if panel and not panel.controls.itemById(command_id):
        panel.controls.addCommand(definition)


def run(context):
    try:
        _, ui = app_ui()
        add_command(ui, EXPORT_ID, "FitLoop: Export fit samples",
                    "Export one 3MF per clearance value and record the run.", ExportCreated())
        add_command(ui, APPLY_ID, "FitLoop: Apply fit",
                    "Record printed results and apply the clearance that fit.", ApplyCreated())
    except Exception:
        app_ui()[1].messageBox("FitLoop failed to start:\n" + traceback.format_exc(), "FitLoop")


def stop(context):
    try:
        _, ui = app_ui()
        panel = ui.allToolbarPanels.itemById(PANEL_ID)
        for command_id in (EXPORT_ID, APPLY_ID):
            control = panel.controls.itemById(command_id) if panel else None
            if control:
                control.deleteMe()
            definition = ui.commandDefinitions.itemById(command_id)
            if definition:
                definition.deleteMe()
        handlers.clear()
    except Exception:
        pass
