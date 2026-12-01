"""Automated unit & offscreen Qt integration tests for 小鲸女仆 frosted-glass Pi terminal."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP_DIR = Path(__file__).resolve().parent.parent / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication

from agent_controller import (
    PET_DOCK_GAP_X,
    PET_DOCK_OFFSET_Y,
    AgentController,
    compute_locked_pet_pos,
)
from agent_models import AgentConfig, PermissionMode
from pi_client import PERM_GATE_EXTENSION_PATH, build_pi_tui_args
from session_store import delete_pi_session, parse_pi_session_file, scan_pi_sessions
from terminal_widget import TERMINAL_HTML_PATH, quote_dropped_paths
from whale_pet import PetState, WhalePetWindow

_APP = QApplication.instance() or QApplication([])


class TestSessionStoreAndTerminalConfig(unittest.TestCase):
    def test_scan_parse_and_delete_pi_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj_a = root / "--proj-a--"
            proj_b = root / "--proj-b--"
            proj_a.mkdir()
            proj_b.mkdir()

            f1 = proj_a / "s1.jsonl"
            f1.write_text(
                "\n".join([
                    json.dumps({"type": "session", "id": "id-1", "cwd": r"E:\proj\alpha"}),
                    json.dumps({"type": "message", "message": {"role": "user", "content": [{"type": "text", "text": "帮我排查连接池报错"}]}}),
                ]) + "\n",
                encoding="utf-8",
            )
            f2 = proj_b / "s2.jsonl"
            f2.write_text(
                "\n".join([
                    json.dumps({"type": "session", "id": "id-2", "cwd": r"E:\proj\beta"}),
                    json.dumps({"type": "session_info", "name": "自定义标题会话"}),
                    json.dumps({"type": "message", "message": {"role": "user", "content": "hello"}}),
                ]) + "\n",
                encoding="utf-8",
            )
            f_empty = proj_a / "empty.jsonl"
            f_empty.write_text(
                json.dumps({"type": "session", "id": "id-empty", "cwd": r"E:\proj\alpha"}) + "\n",
                encoding="utf-8",
            )

            all_entries = scan_pi_sessions(sessions_root=root)
            self.assertEqual(len(all_entries), 2)
            titles = {e.session_id: e.title for e in all_entries}
            self.assertEqual(titles["id-1"], "帮我排查连接池报错")
            self.assertEqual(titles["id-2"], "自定义标题会话")

            filtered = scan_pi_sessions(sessions_root=root, cwd_filter=r"E:\proj\alpha")
            self.assertEqual([e.session_id for e in filtered], ["id-1"])

            parsed = parse_pi_session_file(f1)
            self.assertIsNotNone(parsed)
            self.assertEqual(parsed.folder_name, "alpha")

            self.assertTrue(delete_pi_session(str(f1)))
            self.assertFalse(f1.exists())

    def test_tui_args_and_terminal_assets(self) -> None:
        self.assertTrue(PERM_GATE_EXTENSION_PATH.exists())
        term_dir = TERMINAL_HTML_PATH.parent
        self.assertTrue(TERMINAL_HTML_PATH.exists())
        self.assertTrue((term_dir / "xterm.js").exists())
        self.assertTrue((term_dir / "xterm.css").exists())
        self.assertTrue((term_dir / "addon-fit.js").exists())

        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "sess.jsonl"
            sess.write_text("{}\n", encoding="utf-8")
            tui_dark = build_pi_tui_args(
                PermissionMode.ASK_CONFIRM,
                session_file=str(sess),
                terminal_theme="dark",
            )
            self.assertIn("--use-theme", tui_dark)
            self.assertIn("dark", tui_dark)
            self.assertIn("--session", tui_dark)
            self.assertIn(str(sess), tui_dark)
            self.assertIn("-e", tui_dark)

        quoted = quote_dropped_paths([r"D:\VPet-WhalePet\README.md", r"C:\My Folder\test file.py"])
        self.assertEqual(quoted, r'D:\VPet-WhalePet\README.md "C:\My Folder\test file.py"')


class TestRigidLockedTerminalPair(unittest.TestCase):
    def test_rigid_pair_lock_drag_max_min_close(self) -> None:
        cfg = AgentConfig(cwd=str(Path.home()), permission_mode=PermissionMode.ASK_CONFIRM.value)
        pet = WhalePetWindow(initial_size=240, enable_tray=False)
        ctrl = AgentController(pet, config=cfg, enable_terminal=False)
        try:
            self.assertEqual(pet._state, PetState.IDLE)

            # Double-click pet -> opens frosted glass terminal with pet rigidly locked beside bottom-right
            pet.double_clicked.emit()
            self.assertEqual(pet._state, PetState.THOUGHT_EXPANDED)
            self.assertTrue(ctrl.thought_window.isVisible())
            self.assertTrue(ctrl.thought_window.sidebar.isVisible())
            self.assertTrue(ctrl.thought_tail.isVisible())
            self.assertTrue(pet._locked_pair_mode)

            expected_pet = compute_locked_pet_pos(ctrl.thought_window.geometry(), pet.pet_size)
            self.assertEqual(pet.pos(), expected_pet)

            # Synchronized drag (from either pet or title bar) preserves EXACT relative offset
            ctrl.move_locked_pair_by(QPoint(-60, -40))
            win_geo = ctrl.thought_window.geometry()
            self.assertEqual(pet.x() - (win_geo.left() + win_geo.width()), PET_DOCK_GAP_X)
            self.assertEqual(pet.y() - (win_geo.top() + win_geo.height() - pet.pet_size), PET_DOCK_OFFSET_Y)

            # Maximize -> hides pet & glass pointer for uninterrupted full-screen terminal
            ctrl.thought_window.toggle_maximize()
            self.assertTrue(ctrl.thought_window.is_maximized_custom)
            self.assertFalse(pet.isVisible())
            self.assertFalse(ctrl.thought_tail.isVisible())

            # Restore -> pet & pointer return at exact locked offset
            ctrl.thought_window.toggle_maximize()
            self.assertFalse(ctrl.thought_window.is_maximized_custom)
            self.assertTrue(pet.isVisible())
            self.assertTrue(ctrl.thought_tail.isVisible())
            self.assertEqual(pet.pos(), compute_locked_pet_pos(ctrl.thought_window.geometry(), pet.pet_size))

            # Minimize -> hides terminal, unlocks pet back to free desktop mode
            ctrl.thought_window.minimize_window()
            self.assertFalse(ctrl.thought_window.isVisible())
            self.assertTrue(ctrl.is_minimized)
            self.assertFalse(pet._locked_pair_mode)
            self.assertEqual(pet._state, PetState.IDLE)

            # Double-click again -> restores cleanly and re-locks
            pet.double_clicked.emit()
            self.assertTrue(ctrl.thought_window.isVisible())
            self.assertTrue(pet._locked_pair_mode)

            # Close -> stops & releases pet
            ctrl.thought_window.close_window()
            self.assertFalse(ctrl.thought_window.isVisible())
            self.assertFalse(ctrl.thought_tail.isVisible())
            self.assertFalse(pet._locked_pair_mode)
            self.assertEqual(pet._state, PetState.IDLE)
        finally:
            ctrl.shutdown()
            pet.close()


if __name__ == "__main__":
    unittest.main()
