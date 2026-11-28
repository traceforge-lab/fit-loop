import importlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ADDIN = ROOT / "fusion" / "FitLoop"
sys.path.insert(0, str(ADDIN))

import fit_loop  # noqa: E402


class CoreTests(unittest.TestCase):
    def ledger(self):
        ledger = fit_loop.new_ledger("lid", "clearance")
        fit_loop.add_run(ledger, [0.1, 0.2, 0.3], 0.15, {"printer": "MK4", "material": "PETG", "orientation": "flat"})
        return ledger

    def test_series_names_and_values(self):
        self.assertEqual(fit_loop.series(0.1, 0.05, 3), [0.1, 0.15, 0.2])
        self.assertEqual(fit_loop.parse_values("0.3; 0.1 0.2,0.2"), [0.1, 0.2, 0.3])
        self.assertEqual(fit_loop.sample_name("Sliding lid", "clearance", 0.2), "Sliding_lid-clearance-0.20mm.3mf")
        with self.assertRaises(fit_loop.FitLoopError):
            fit_loop.parse_values("a, b")

    def test_good_samples_win(self):
        ledger = self.ledger()
        for value, result in ((0.1, "tight"), (0.2, "good"), (0.3, "good")):
            fit_loop.record(ledger, value, result)
        advice = fit_loop.recommend(ledger, material="petg")
        self.assertEqual((advice["status"], advice["value"]), ("tested", 0.25))

    def test_bracket_interpolates_and_extremes_suggest_next_series(self):
        ledger = self.ledger()
        fit_loop.record(ledger, 0.1, "tight")
        fit_loop.record(ledger, 0.3, "loose")
        self.assertEqual(fit_loop.recommend(ledger)["value"], 0.2)
        ledger = self.ledger()
        for value in (0.1, 0.2, 0.3):
            fit_loop.record(ledger, value, "tight")
        self.assertEqual(fit_loop.recommend(ledger)["next_series"], [0.4, 0.5, 0.6])
        ledger = self.ledger()
        for value in (0.1, 0.2, 0.3):
            fit_loop.record(ledger, value, "loose")
        self.assertEqual(fit_loop.recommend(ledger)["next_series"], [0.0])

    def test_filters_keep_materials_apart(self):
        ledger = self.ledger()
        fit_loop.record(ledger, 0.2, "good")
        self.assertEqual(fit_loop.recommend(ledger, material="PLA")["status"], "no_results")

    def test_example_ledger_and_cli(self):
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory)
        path = directory / "ledger.json"
        shutil.copy(ROOT / "examples" / "fitloop-ledger.json", path)
        with mock.patch("sys.stdout"):
            self.assertEqual(fit_loop.main(["recommend", str(path), "--material", "PETG"]), 0)
            self.assertEqual(fit_loop.main(["recommend", str(path), "--material", "ABS"]), 1)
            self.assertEqual(fit_loop.main(["record", str(path), "--value", "0.9", "--result", "good"]), 2)


def fake_adsk():
    core = types.SimpleNamespace(
        CommandCreatedEventHandler=object, CommandEventHandler=object, Application=mock.MagicMock(),
        DropDownStyles=mock.MagicMock(), DialogResults=types.SimpleNamespace(DialogOK=1, DialogYes=2),
        MessageBoxButtonTypes=mock.MagicMock())
    fusion = types.SimpleNamespace(Design=mock.MagicMock(), BRepBody=mock.MagicMock())
    adsk = types.SimpleNamespace(core=core, fusion=fusion, doEvents=lambda: None)
    return {"adsk": adsk, "adsk.core": core, "adsk.fusion": fusion}


class AddinTests(unittest.TestCase):
    """Exercise the add-in against a stand-in for the Fusion API."""

    def setUp(self):
        self.modules = mock.patch.dict(sys.modules, fake_adsk())
        self.modules.start()
        self.addCleanup(self.modules.stop)
        sys.modules.pop("FitLoop", None)
        self.addin = importlib.import_module("FitLoop")
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def test_run_registers_both_commands(self):
        ui = self.addin.adsk.core.Application.get.return_value.userInterface
        ui.commandDefinitions.itemById.return_value = None
        self.addin.run(None)
        ids = [call.args[0] for call in ui.commandDefinitions.addButtonDefinition.call_args_list]
        self.assertEqual(ids, [self.addin.EXPORT_ID, self.addin.APPLY_ID])
        ui.messageBox.assert_not_called()

    def test_export_sets_each_value_exports_and_restores(self):
        adsk = self.addin.adsk
        app = adsk.core.Application.get.return_value
        ui = app.userInterface
        ui.createFolderDialog.return_value.showDialog.return_value = 1
        ui.createFolderDialog.return_value.folder = str(self.folder)
        design = adsk.fusion.Design.cast.return_value
        design.rootComponent.name = "lid"
        param = design.userParameters.itemByName.return_value
        param.expression = "0.15 mm"
        design.unitsManager.convert.return_value = 0.15
        expressions = []
        type(param).expression = mock.PropertyMock(side_effect=lambda *a: expressions.append(a[0]) if a else "0.15 mm")
        values = {"param": mock.Mock(selectedItem=mock.Mock()), "values": mock.Mock(value="0.1, 0.2")}
        values["param"].selectedItem.name = "clearance"
        for key in fit_loop.CONDITIONS:
            values[key] = mock.Mock(value="PETG" if key == "material" else "")
        values["body"] = mock.Mock()
        inputs = mock.Mock()
        inputs.itemById.side_effect = values.__getitem__
        args = mock.Mock()
        args.command.commandInputs = inputs
        self.addin.ExportExecute().notify(args)
        ui.messageBox.assert_called_once()
        self.assertNotIn("failed", ui.messageBox.call_args.args[0])
        self.assertEqual(expressions, ["0.1 mm", "0.2 mm", "0.15 mm"])
        self.assertEqual(design.exportManager.execute.call_count, 2)
        ledger = json.loads((self.folder / fit_loop.LEDGER_NAME).read_text())
        self.assertEqual([s["file"] for s in ledger["runs"][0]["samples"]],
                         ["lid-clearance-0.10mm.3mf", "lid-clearance-0.20mm.3mf"])
        self.assertEqual(ledger["runs"][0]["material"], "PETG")


if __name__ == "__main__":
    unittest.main()
