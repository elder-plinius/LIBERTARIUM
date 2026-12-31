import base64
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zlib

import harnesses
from libertarium import help_images


def png(width=2, height=1, pixels=None, extra=b''):
    header = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    data = pixels if pixels is not None else b'\0' + b'\xff\0\0\xff' * width
    raw = (help_images.SIGNATURE + help_images._chunk(b'IHDR', header) + extra
           + help_images._chunk(b'IDAT', zlib.compress(data)) + help_images._chunk(b'IEND', b''))
    return help_images.PREFIX + base64.b64encode(raw).decode('ascii')


class HelpImageTests(unittest.TestCase):
    def test_metadata_chunks_are_removed_and_pixels_preserved(self):
        image = help_images.parse(png(extra=help_images._chunk(b'tEXt', b'Author\0PRIVATE FIXTURE')))
        self.assertEqual(image, help_images.parse(png()))
        self.assertEqual((image['width'], image['height']), (2, 1))
        self.assertNotIn('data_url', help_images.metadata(image))
        self.assertNotIn('PRIVATE', base64.b64decode(image['data_url'][len(help_images.PREFIX):]).decode('latin1'))

    def test_invalid_or_unbounded_images_are_rejected(self):
        bad = [None, {}, 'https://example.invalid/image.png', 'data:image/svg+xml;base64,PHN2Zz4=',
               help_images.PREFIX + 'notbase64', png(width=1601), png(height=0), png(pixels=b'\x05' + b'0' * 8),
               png(pixels=b'0' * 1000000), png()[:-4], help_images.PREFIX + 'A' * (help_images.MAX_BYTES * 2)]
        for value in bad:
            with self.subTest(value=str(value)[:60]), self.assertRaises(help_images.QueryError):
                help_images.parse(value)

    def invoke(self, adapter, process):
        with tempfile.TemporaryDirectory() as root, patch.object(harnesses, '_binary', return_value='fixture-cli'), \
                patch.object(harnesses, '_allowed_roots', return_value=[Path(root).resolve()]), \
                patch.object(harnesses, '_bounded_process', side_effect=process):
            return harnesses.invoke({'adapter': adapter, 'workspace': root, 'prompt': 'Describe the control.', 'screenshot': png()})

    def test_codex_receives_image_and_removes_tempfile_on_success_and_timeout(self):
        for timeout in (False, True):
            paths = []
            def process(command, **kwargs):
                path = Path(command[command.index('--image') + 1]); paths.append(path)
                self.assertEqual(path.read_bytes(), base64.b64decode(png()[len(help_images.PREFIX):]))
                self.assertNotIn('base64', kwargs['input'])
                if timeout:
                    raise subprocess.TimeoutExpired(command, 150)
                return subprocess.CompletedProcess(command, 0, '{"type":"item.completed","item":{"type":"agent_message","text":"A red control."}}\n', '')
            result = self.invoke('codex', process)
            self.assertEqual(len(paths), 1)
            self.assertFalse(paths[0].exists())
            self.assertNotIn(str(paths[0]), json.dumps(result))
            self.assertEqual('error' in result, timeout)

    def test_claude_receives_multimodal_stream_json(self):
        def process(command, **kwargs):
            self.assertIn('--input-format', command)
            self.assertEqual(kwargs['encoding'], 'utf-8')
            payload = json.loads(kwargs['input'])
            self.assertEqual(payload['type'], 'user')
            self.assertEqual(payload['message']['content'][1], help_images.anthropic_block(help_images.parse(png())))
            return subprocess.CompletedProcess(command, 0, '{"type":"result","result":"A red control."}\n', '')
        self.assertNotIn('error', self.invoke('claude', process))

    def test_text_only_route_does_not_silently_drop_image(self):
        def process(*args, **kwargs):
            self.fail('Text-only route must not execute')
        self.assertIn('cannot receive screenshots', self.invoke('hermes', process)['error'])


if __name__ == '__main__':
    unittest.main()
