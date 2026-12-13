import socket
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from rtsp_manager import RtspManager


class RtspOwnershipTests(unittest.TestCase):
    def test_foreign_listener_is_not_our_engine(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            manager = RtspManager(Path('.'))
            manager.port = listener.getsockname()[1]
            self.assertFalse(manager.running())
            with patch.object(manager, 'ensure_binary') as build:
                with self.assertRaisesRegex(RuntimeError, 'already in use'):
                    manager.start(manager.port)
                build.assert_not_called()
            self.assertIsNone(manager.proc)

    def test_exited_engine_is_not_running(self):
        manager = RtspManager(Path('.'))
        manager.proc = Mock()
        manager.proc.poll.return_value = 1
        self.assertFalse(manager.running())

    def test_live_owned_engine_is_running(self):
        manager = RtspManager(Path('.'))
        manager.proc = Mock()
        manager.proc.poll.return_value = None
        self.assertTrue(manager.running())
