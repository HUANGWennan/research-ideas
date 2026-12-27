"""Run against temporary files only."""
import os
import tempfile
import unittest
import zipfile
from pathlib import Path


class Workbench(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state, share, cache, base = [root/x for x in ('state','share','cache','base')]
            for folder in (state,share,cache,base):
                folder.mkdir()
            os.environ.update(RESEARCH_IDEAS_STATE=str(state), RESEARCH_IDEAS_ROOT=str(root/'src'))
            import db, quick_capture, research_radar as radar, bridge_delta as delta, web
            self.assertEqual(db.STATE,state)
            with db.connect() as conn:
                a = quick_capture.record(conn,'Sample question?', 'x'*20)
                self.assertEqual(a, quick_capture.record(conn,'Sample question?', 'x'*20))
                self.assertTrue(web.capture_panel(conn,'guard','x'*20,a))
            self.assertEqual(radar.classify('How large is the sample size?', radar.DEFAULT),'question')
            archive = share/'snapshot.zip'
            with zipfile.ZipFile(archive,'w') as z:
                z.writestr('info','baseline')
            (base/'info').write_bytes(b'baseline')
            (state/'info').write_bytes(b'baseline')
            delta.dump(share/'snapshot.json',{'sha256':delta.sha(archive.read_bytes())})
            delta.publish_delta(state,share,cache,[],[])
            self.assertTrue(delta.publish_delta(state,share,cache,[],[])['unchanged'])
            output = delta.hydrate(delta.read(share/'incremental.json'),share,cache,base)
            self.assertEqual((output/'research.sqlite3').read_bytes(),(state/'research.sqlite3').read_bytes())
            with self.assertRaises(ValueError):
                delta.safe('../outside')
