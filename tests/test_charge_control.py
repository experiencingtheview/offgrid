from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import termux_charge


class ChargeControlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.switch = self.root / "switch.py"
        self.switch.write_text(
            "import pathlib, sys\n"
            "with pathlib.Path(sys.argv[1]).open('a', encoding='utf-8') as handle:\n"
            "    handle.write(sys.argv[2] + '\\n')\n",
            encoding="utf-8",
        )
        self.actions = self.root / "actions.txt"
        self.state = self.root / "state" / "charge-state"
        self.log = self.root / "state" / "charge.log"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def command(self, action: str) -> str:
        return (
            f'"{sys.executable}" "{self.switch}" '
            f'"{self.actions}" {action}'
        )

    def config(self, **changes):
        values = {
            "stop": 80,
            "resume": 75,
            "off_command": self.command("off"),
            "on_command": self.command("on"),
            "state_path": self.state,
            "log_path": self.log,
            "timeout": 5,
        }
        values.update(changes)
        return termux_charge.ChargeConfig(**values)

    def taken(self) -> list[str]:
        if not self.actions.exists():
            return []
        return self.actions.read_text(encoding="utf-8").splitlines()

    def saved(self) -> dict:
        return json.loads(self.state.read_text(encoding="utf-8"))

    def test_switches_off_at_the_stop_level_and_writes_private_state(self) -> None:
        result = termux_charge.apply(
            self.config(), 85, "CHARGING", "PLUGGED_AC"
        )

        self.assertEqual(result.state, "off")
        self.assertTrue(result.changed)
        self.assertEqual(self.taken(), ["off"])
        self.assertEqual(self.saved()["state"], "off")
        self.assertEqual(self.saved()["battery"], 85)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o600)

    def test_keeps_the_switch_off_until_the_resume_level(self) -> None:
        config = self.config()
        termux_charge.apply(config, 85, "CHARGING", "PLUGGED_AC")
        termux_charge.apply(config, 81, "CHARGING", "PLUGGED_AC")
        termux_charge.apply(config, 76, "CHARGING", "PLUGGED_AC")

        self.assertEqual(self.taken(), ["off"])

        result = termux_charge.apply(config, 75, "CHARGING", "PLUGGED_AC")
        self.assertEqual(result.state, "on")
        self.assertEqual(self.taken(), ["off", "on"])
        self.assertEqual(self.saved()["state"], "on")

    def test_does_not_switch_off_when_unplugged(self) -> None:
        result = termux_charge.apply(
            self.config(), 90, "DISCHARGING", "UNPLUGGED"
        )

        self.assertEqual(result.state, "on")
        self.assertEqual(self.taken(), [])

    def test_does_not_switch_off_below_the_stop_level(self) -> None:
        result = termux_charge.apply(
            self.config(), 79, "CHARGING", "PLUGGED_USB"
        )

        self.assertEqual(result.state, "on")
        self.assertEqual(self.taken(), [])

    def test_reports_a_failed_switch_command_without_claiming_it_off(self) -> None:
        config = self.config(off_command="exit 7")
        result = termux_charge.apply(config, 85, "CHARGING", "PLUGGED_AC")

        self.assertTrue(result.failed)
        self.assertEqual(result.state, "failed")
        self.assertIn("exit 7", result.message)
        self.assertEqual(termux_charge.status(self.state).state, "on")
        self.assertTrue(self.log.is_file())

    def test_restores_power_if_the_state_file_cannot_be_written(self) -> None:
        self.state.mkdir(parents=True)
        result = termux_charge.apply(
            self.config(), 85, "CHARGING", "PLUGGED_AC"
        )

        self.assertTrue(result.failed)
        self.assertEqual(self.taken(), ["off", "on"])

    def test_warns_when_the_phone_still_reports_charging_after_switch_off(self) -> None:
        config = self.config()
        termux_charge.apply(config, 100, "CHARGING", "PLUGGED_USB")

        result = termux_charge.apply(config, 100, "CHARGING", "PLUGGED_USB")
        self.assertEqual(result.state, "off-unconfirmed")
        self.assertIn("still reports CHARGING", result.message)

    def test_warns_when_the_phone_reports_full_after_switch_off(self) -> None:
        config = self.config()
        termux_charge.apply(config, 100, "FULL", "PLUGGED_USB")

        result = termux_charge.apply(config, 100, "FULL", "PLUGGED_USB")
        self.assertEqual(result.state, "off-unconfirmed")
        self.assertIn("still reports FULL", result.message)

    def test_config_round_trip_is_private_and_does_not_expose_commands(self) -> None:
        config_path = self.root / "config" / "charge-config.json"
        termux_charge.save_config(config_path, self.config())

        loaded = termux_charge.load_config(config_path, self.state, self.log)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.stop, 80)
        self.assertEqual(loaded.resume, 75)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(config_path.stat().st_mode), 0o600)

        from contextlib import redirect_stdout
        from io import StringIO

        output = StringIO()
        with redirect_stdout(output):
            code = termux_charge.main(["load-config", "--config", str(config_path)])
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(output.getvalue().strip(), "configured|80|75|1")
        self.assertNotIn("switch.py", output.getvalue())

    def test_cli_run_reads_the_saved_config(self) -> None:
        from contextlib import redirect_stdout
        from io import StringIO

        config_path = self.root / "config" / "charge-config.json"
        termux_charge.save_config(config_path, self.config())
        output = StringIO()
        with redirect_stdout(output):
            code = termux_charge.main(
                [
                    "run",
                    "--config",
                    str(config_path),
                    "--state",
                    str(self.state),
                    "--log",
                    str(self.log),
                    "--percent",
                    "85",
                    "--status",
                    "CHARGING",
                    "--plugged",
                    "PLUGGED_AC",
                ]
            )
        self.assertEqual(code, 0, output.getvalue())
        self.assertTrue(output.getvalue().startswith("off|"), output.getvalue())
        self.assertEqual(self.saved()["state"], "off")

    def test_cli_restore_reads_the_saved_config_without_the_environment(self) -> None:
        from contextlib import redirect_stdout
        from io import StringIO

        config_path = self.root / "config" / "charge-config.json"
        termux_charge.save_config(config_path, self.config())
        termux_charge.apply(self.config(), 85, "CHARGING", "PLUGGED_AC")
        output = StringIO()
        with patch.dict(
            os.environ,
            {"OFFGRID_HUB_CHARGE_OFF": "", "OFFGRID_HUB_CHARGE_ON": ""},
            clear=False,
        ):
            with redirect_stdout(output):
                code = termux_charge.main(
                    [
                        "restore",
                        "--config",
                        str(config_path),
                        "--state",
                        str(self.state),
                        "--log",
                        str(self.log),
                    ]
                )
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(self.saved()["state"], "on")
        self.assertEqual(self.taken(), ["off", "on"])

    def test_restore_turns_power_back_on(self) -> None:
        config = self.config()
        termux_charge.apply(config, 85, "CHARGING", "PLUGGED_AC")
        result = termux_charge.restore(config)

        self.assertEqual(result.state, "on")
        self.assertEqual(self.taken(), ["off", "on"])
        self.assertEqual(self.saved()["state"], "on")

    def test_status_does_not_run_a_command(self) -> None:
        termux_charge.apply(self.config(), 85, "CHARGING", "PLUGGED_AC")
        before = self.taken()

        state = termux_charge.status(self.state)

        self.assertEqual(state.state, "off")
        self.assertEqual(self.taken(), before)

    def test_rejects_a_resume_level_at_or_above_stop(self) -> None:
        config = self.config(resume=80)
        with self.assertRaises(termux_charge.ChargeError):
            termux_charge.apply(config, 85, "CHARGING", "PLUGGED_AC")

    def test_rejects_a_missing_switch_command(self) -> None:
        config = self.config(off_command="")
        with self.assertRaises(termux_charge.ChargeError):
            termux_charge.apply(config, 85, "CHARGING", "PLUGGED_AC")

    def test_cli_restore_reads_the_on_command_from_the_environment(self) -> None:
        from contextlib import redirect_stdout
        from io import StringIO

        config = self.config()
        termux_charge.apply(config, 85, "CHARGING", "PLUGGED_AC")
        output = StringIO()
        with patch.dict(
            os.environ,
            {"OFFGRID_HUB_CHARGE_ON": self.command("on")},
            clear=False,
        ):
            with redirect_stdout(output):
                code = termux_charge.main(
                    [
                        "restore",
                        "--state",
                        str(self.state),
                        "--log",
                        str(self.log),
                    ]
                )
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(self.saved()["state"], "on")
        self.assertEqual(self.taken(), ["off", "on"])

    def test_cli_run_prints_the_result_and_exit_status(self) -> None:
        from contextlib import redirect_stdout
        from io import StringIO

        output = StringIO()
        with redirect_stdout(output):
            code = termux_charge.main(
                [
                    "run",
                    "--stop",
                    "80",
                    "--resume",
                    "75",
                    "--off",
                    self.command("off"),
                    "--on",
                    self.command("on"),
                    "--state",
                    str(self.state),
                    "--log",
                    str(self.log),
                    "--percent",
                    "85",
                    "--status",
                    "CHARGING",
                    "--plugged",
                    "PLUGGED_AC",
                ]
            )
        self.assertEqual(code, 0, output.getvalue())
        self.assertTrue(output.getvalue().startswith("off|"), output.getvalue())
        self.assertEqual(self.saved()["state"], "off")


if __name__ == "__main__":
    unittest.main()
