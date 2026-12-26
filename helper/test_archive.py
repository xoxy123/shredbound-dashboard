import json
import io
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import archive, test_bridge
else:
    import archive, test_bridge


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pair = {"source":"publicfolder1", "recovery":"privatefolder2"}
        (self.root/"archive.json").write_text(json.dumps({"line":self.pair}))
        self.payload = b"original" * 200000
        self.md5 = hashlib.md5(self.payload).hexdigest()

    def store(self):
        return archive.store(self.root, "line", self.pair, "Camera 1.mov",
                             len(self.payload),io.BytesIO(self.payload), "e"*32)

    def check(self, key):
        return json.dumps({"ID":key,"Size":len(self.payload),"Hashes":{"md5":self.md5}})

    def test_verified_only_after_two_hashes_and_different_ids(self):
        for broken in [self.check('a'),self.check('b').replace(self.md5, '0'),b'{}']:
            with patch.object(archive,"transfer",return_value=self.md5), patch.object(
                    archive, "run",side_effect=[self.check('a'), b'', broken]):
                with self.assertRaises(OSError):
                    self.store()
            self.assertEqual(archive.count(self.root,"line"),0)
        with patch.object(archive,"transfer",return_value=self.md5) as upload, patch.object(
                archive, "run",side_effect=[self.check('a'), b'', self.check('b')]):
            self.assertEqual(self.store()['count'],1)
            self.assertTrue(upload.call_args.args[-1])
        self.assertNotIn("privatefolder",json.dumps(archive.listing(self.root)))

    def test_no_truncation_or_reading_another_path(self):
        with self.assertRaises(EOFError):
            archive.transfer('unused',1024,io.BytesIO(b'ab'),True)
        for name in ['..%2Ftest.mov','test.txt','%zz.wav','a%00a.mp4']:
            with self.assertRaises(ValueError):
                archive.filename(name)
        self.assertEqual(archive.filename('%C3%85k.MOV'),'Åk.MOV')
        self.assertEqual(archive.transfer('unused',len(self.payload),io.BytesIO(self.payload),True),self.md5)

    def test_server_blocks_public_origin(self):
        fixture=test_bridge.BridgeTest('test_cross_origin_access')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.root.joinpath('archive.json').write_text(json.dumps({'line':self.pair}))
        headers={**test_bridge.API,"X-File-Name":"take.mov","X-Upload-Id":"f"*32,
                 "Content-Type":"application/octet-stream"}
        self.assertEqual(fixture.request('/archive')[0],403)
        self.assertEqual(fixture.request('/archive/line', headers,method="POST",body=b'abc')[0],403)
        headers["Origin"]=fixture.server.local
        self.assertEqual(fixture.request('/archive',headers)[0],200)
        with patch.object(archive,'store',return_value={'count':1,'name':'take.mov'}) as store:
            self.assertEqual(fixture.request('/archive/other',headers,method="POST",body=b'a')[0],404)
            self.assertEqual(fixture.request('/archive/line',headers,method="POST",body=b'a')[0],200)
            store.assert_called_once()
            fixture.editor.assert_not_called()
