import json
from pathlib import Path
import tempfile
import unittest
from scripts.test_support import symlink_or_skip
from unittest.mock import Mock, patch

from libertarium import consul_help, help_sources


class HelpSourceTests(unittest.TestCase):
    def test_every_control_has_bounded_source_from_the_installed_build(self):
        for component in consul_help.components():
            with self.subTest(component=component):
                rows = help_sources.excerpts(component)
                self.assertEqual(len(rows), 1)
                row = rows[0]
                self.assertLessEqual(len(row['text'].encode('utf-8')), help_sources.TEXT_LIMIT)
                lines = (help_sources.ROOT / row['file']).read_text().splitlines(keepends=True)
                self.assertEqual(row['text'], ''.join(lines[row['start_line'] - 1:row['end_line']]))
                self.assertLessEqual(row['end_line'] - row['start_line'], 63)
                self.assertFalse(Path(row['file']).is_absolute())

    def test_source_requires_explicit_selection_and_does_not_read_sessions(self):
        reader = Mock()
        for selected in (False, True):
            body = {'component': 'siege-camera', 'include_source': selected}
            result = consul_help.resolve(body, reader)
            self.assertEqual(result['selection'], body)
            self.assertEqual('source' in result['context'], selected)
        reader.assert_not_called()
        message = consul_help.message_context(result['context'], 'How does dragging work?')
        self.assertIn('moveCameraGesture', message)
        self.assertIn('not execution receipts', message)
        self.assertNotIn(str(help_sources.ROOT), json.dumps(result))
        for selected in ('true', 1, None, {}):
            with self.assertRaises(consul_help.QueryError):
                consul_help.resolve({'component': 'siege-camera', 'include_source': selected}, reader)

    def test_missing_oversized_or_escaping_source_is_not_read(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'app'; root.mkdir()
            file = root / 'source.py'
            with patch.object(help_sources, 'ROOT', root), patch.object(help_sources, 'CONTROLS', {'fixture': ('source.py', 'def fixture(')}):
                self.assertEqual(help_sources.excerpts('fixture'), [])
                file.write_text('def fixture():\n' + 'x' * 100)
                with patch.object(help_sources, 'FILE_LIMIT', 40):
                    self.assertEqual(help_sources.excerpts('fixture'), [])
                file.unlink()
                private = root.parent / 'private.py'; private.write_text('def fixture():\n    PRIVATE = True\n')
                symlink_or_skip(self, file, private)
                self.assertEqual(help_sources.excerpts('fixture'), [])


if __name__ == '__main__':
    unittest.main()
