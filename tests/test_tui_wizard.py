"""Keyboard-driven tests for the persistent full-screen wizard."""

import asyncio
import unittest

import click
from prompt_toolkit.input import create_pipe_input

from gamdl.cli.tui.components import MenuChoice
from gamdl.cli.tui.wizard import FullScreenWizard, WizardBack
from tests.test_tui_menus import AlternateScreenOutput


class WizardTuiTests(unittest.IsolatedAsyncioTestCase):
    async def test_choice_entry_status_and_success_use_one_alternate_screen(self):
        output = AlternateScreenOutput()
        with create_pipe_input() as pipe:
            wizard = FullScreenWizard(input=pipe, output=output)

            async def flow(ui):
                method = await ui.choose(
                    "Welcome to Gamdl!",
                    [MenuChoice("Account", 0), MenuChoice("Device", 1)],
                )
                address = await ui.ask(
                    "Account setup", "Device directory", default="/default/device"
                )
                ui.status("Authenticating", "Connecting...")
                await asyncio.sleep(0.03)
                await ui.choose(
                    "Authentication successful", [MenuChoice("Continue", 0)]
                )
                return method, address

            task = asyncio.create_task(wizard.run(flow))
            await asyncio.wait_for(output.started.wait(), 2)
            self.assertEqual(wizard.title, "Welcome to Gamdl!")
            pipe.send_text("\x1b[B\r")
            await asyncio.sleep(0.06)
            self.assertEqual(wizard.title, "Account setup")
            self.assertEqual(wizard.buffer.text, "/default/device")
            pipe.send_text("\x15/saved/device\r")  # Ctrl+U clears default
            await asyncio.sleep(0.07)
            self.assertIn(wizard.title, {"Authenticating", "Authentication successful"})
            pipe.send_text("\r")
            self.assertEqual(await asyncio.wait_for(task, 2), (1, "/saved/device"))
        self.assertEqual((output.entered, output.left), (1, 1))

    async def test_backspace_edits_text_and_escape_returns_to_choices(self):
        output = AlternateScreenOutput()
        with create_pipe_input() as pipe:
            wizard = FullScreenWizard(input=pipe, output=output)

            async def flow(ui):
                attempts = 0
                while True:
                    await ui.choose("Choose method", [MenuChoice("Account", 0)])
                    attempts += 1
                    try:
                        value = await ui.ask("Account", "URL", default="old")
                        return attempts, value
                    except WizardBack:
                        continue

            task = asyncio.create_task(wizard.run(flow))
            await asyncio.wait_for(output.started.wait(), 2)
            pipe.send_text("\r")
            await asyncio.sleep(0.05)
            pipe.send_text("\x7f")
            await asyncio.sleep(0.05)
            self.assertEqual(wizard.buffer.text, "ol")
            pipe.send_text("\x1b")
            await asyncio.sleep(0.45)
            self.assertEqual(wizard.title, "Choose method")
            pipe.send_text("\r")
            await asyncio.sleep(0.05)
            pipe.send_text("\x15new\r")
            self.assertEqual(await asyncio.wait_for(task, 2), (2, "new"))
        self.assertEqual((output.entered, output.left), (1, 1))

    async def test_masked_token_and_control_c_restore_terminal(self):
        output = AlternateScreenOutput()
        with create_pipe_input() as pipe:
            wizard = FullScreenWizard(input=pipe, output=output)

            async def flow(ui):
                await ui.ask("Device", "Token", password=True)
                return "unexpected"

            task = asyncio.create_task(wizard.run(flow))
            await asyncio.wait_for(output.started.wait(), 2)
            self.assertTrue(wizard.secret)
            pipe.send_text("do-not-print-this")
            await asyncio.sleep(0.05)
            pipe.send_text("\x03")
            with self.assertRaises(click.Abort):
                await asyncio.wait_for(task, 2)
        self.assertEqual((output.entered, output.left), (1, 1))
