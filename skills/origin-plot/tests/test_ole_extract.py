"""合成 Office 包和内存复合文档，不启动 Office 或 Origin。"""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import ole_extract


class ExtractionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / '输出目录'
        self.out.mkdir()

    def extract(self, docx=False):
        if docx:
            src = self.root / 'sample.docx'
            part, target = 'word/document.xml', 'embeddings/obj.bin'
            tag = '<o:OLEObject ProgID="Origin.Graph" r:id="rId1"/>'
        else:
            src = self.root / 'sample.pptx'
            part, target = 'ppt/slides/slide1.xml', '../embeddings/obj.bin'
            tag = '<p:oleObj progId="Origin.Graph" r:id="rId1"/>'
        folder, name = part.rsplit('/', 1)
        with zipfile.ZipFile(src, 'w') as z:
            z.writestr(part, tag * 2)  # 同一对象重复引用，只提取一份
            z.writestr(f'{folder}/_rels/{name}.rels', f'<Relationship Id="rId1" Target="{target}"/>')
            z.writestr(part.split('/')[0] + '/embeddings/obj.bin', b'embedded object')
        output = io.StringIO()
        with patch.object(sys, 'argv', ['ole_extract.py', str(src), str(self.out)]), \
                contextlib.redirect_stdout(output):
            ole_extract.main()
        return output.getvalue()

    def test_keep_existing_files_and_report_actual_name(self):
        originals = {'slide1_obj.bin': b'old binary', 'slide1_obj.opj': b'old project',
                     'slide1_obj_2.opj': b'older project'}
        for name, data in originals.items():
            (self.out / name).write_bytes(data)
        with patch.object(ole_extract, 'read_contents', return_value=b'CPYA new') as read:
            report = self.extract()
        read.assert_called_once_with(b'embedded object')
        self.assertIn('slide1_obj_3.opj', report)
        self.assertEqual({p.name: p.read_bytes() for p in self.out.iterdir()},
                         {**originals, 'slide1_obj_3.opj': b'CPYA new'})

    def test_docx_uses_original_name_without_intermediate_file(self):
        def read(blob):
            self.assertEqual(list(self.out.iterdir()), [])
            self.assertEqual(blob, b'embedded object')
            return b'CPYUA content'

        with patch.object(ole_extract, 'read_contents', side_effect=read):
            self.extract(docx=True)
        self.assertEqual((self.out / 'document_obj.opj').read_bytes(), b'CPYUA content')

    def test_missing_or_broken_storage_leaves_user_binary_alone(self):
        original = self.out / 'slide1_obj.bin'
        original.write_bytes(b'user binary')
        with patch.object(ole_extract, 'read_contents', return_value=None):
            self.assertIn('无 Contents 流', self.extract())
        with patch.object(ole_extract, 'read_contents', side_effect=OSError('broken storage')):
            with self.assertRaisesRegex(OSError, 'broken storage'):
                self.extract()
        self.assertEqual(list(self.out.iterdir()), [original])
        self.assertEqual(original.read_bytes(), b'user binary')

    def test_reject_embedded_path_components(self):
        with self.assertRaises(ValueError):
            ole_extract.save_project(self.out, r'slide1_..\other', b'project')
        self.assertEqual(list(self.out.iterdir()), [])


class MemoryStorageTests(unittest.TestCase):
    def test_real_in_memory_ole_streams(self):
        try:
            import pythoncom
            from win32com.storagecon import STGM_CREATE, STGM_READWRITE, STGM_SHARE_EXCLUSIVE
        except ImportError:
            self.skipTest('内存复合文档测试需要 pywin32')

        mode = STGM_CREATE | STGM_READWRITE | STGM_SHARE_EXCLUSIVE
        payload = b'CPYA' + b'z' * (1 << 20)
        for stream_name in ('Contents', 'Other'):
            with self.subTest(stream=stream_name):
                memory = pythoncom.CreateILockBytesOnHGlobal(0, True)
                storage = pythoncom.StgCreateDocfileOnILockBytes(memory, mode, 0)
                stream = storage.CreateStream(stream_name, mode, 0, 0)
                stream.Write(payload)
                stream.Commit(0)
                del stream
                storage.Commit(0)
                del storage
                blob = memory.ReadAt(0, memory.Stat(1)[2])
                result = ole_extract.read_contents(blob)
                self.assertEqual(result, payload if stream_name == 'Contents' else None)


if __name__ == '__main__':
    unittest.main()
