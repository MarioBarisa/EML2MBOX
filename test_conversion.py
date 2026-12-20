import mailbox
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from EML2MBOX import eml_to_mbox


class ConversionTest(unittest.TestCase):
    def test_unique_subject_still_renames(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'first.eml'
            data = b'Subject: Unique\n\nBody\n'
            source.write_bytes(data)
            with patch('builtins.input', return_value='y'):
                eml_to_mbox(str(root), str(root / 'out.mbox'))
            self.assertFalse(source.exists())
            self.assertEqual((root / 'Unique.eml').read_bytes(), data)

    def test_duplicate_subjects_preserve_sources_and_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / 'output.mbox'
            sources = {}
            for name in ('first.eml', 'second.EML', 'third.EmL', 'Shared.eml'):
                data = f'Subject: Shared\nMessage-ID: <{Path(name).stem}@example.org>\n\n{name}\n'.encode()
                path = root / name
                path.write_bytes(data)
                sources[path] = data

            with patch('builtins.input', return_value='y'):
                eml_to_mbox(str(root), str(archive))

            for path, data in sources.items():
                self.assertEqual(path.read_bytes(), data)
            box = mailbox.mbox(str(archive), create=False)
            try:
                self.assertCountEqual(
                    [msg['Message-ID'] for msg in box],
                    [f'<{path.stem}@example.org>' for path in sources],
                )
            finally:
                box.close()


if __name__ == '__main__':
    unittest.main()
