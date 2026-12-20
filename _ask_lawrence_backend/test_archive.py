import json,tempfile,unittest
from pathlib import Path
from archive import discover,build,stats,search
from service import check
class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name);self.root=self.base/"transcripts";self.root.mkdir()
        (self.root/"lesson.txt").write_text("A compass illustrates a starting point. Small changes matter.")
        (self.root/"private.txt").write_text("private participant disclosure")
        self.man=self.base/"manifest.json";self.db=self.base/"index.db"
    def tearDown(self):self.tmp.cleanup()
    def entries(self):
        rows=discover(self.root);self.assertTrue(all(r["access"]=="quarantine" for r in rows))
        row=next(x for x in rows if x["path"]=="lesson.txt")
        row.update(course="Fixture course",lesson="Fixture lesson",speaker="Lawrence Lanoff",owner_reviewed=True,rights_cleared=True,access="owner_preview")
        return rows
    def write(self,r):self.man.write_text(json.dumps(r))
    def test_retrieval_and_private_exclusion(self):
        self.write(self.entries());self.assertEqual(build(self.root,self.man,self.db)["sources"],1);self.assertEqual(stats(self.db)["courses"],1);self.assertIn("compass",search(self.db,"What is a compass?")[0]["excerpt"]);self.assertEqual(search(self.db,"participant disclosure"),[])
    def test_no_approved_sources(self):
        self.write(discover(self.root));self.assertRaises(ValueError,build,self.root,self.man,self.db);self.assertFalse(self.db.exists())
    def test_revision_failure_preserves_index(self):
        self.write(self.entries());build(self.root,self.man,self.db);before=self.db.read_bytes();(self.root/"lesson.txt").write_text("changed");self.assertRaises(ValueError,build,self.root,self.man,self.db);self.assertEqual(before,self.db.read_bytes())
    def test_path_escape(self):
        rows=self.entries();r=next(x for x in rows if x["path"]=="lesson.txt");r["path"]="../outside.txt";(self.base/"outside.txt").write_text("outside");self.write(rows);self.assertRaises(ValueError,build,self.root,self.man,self.db)
    def test_guards(self):
        self.assertTrue(check("use Astra"));self.assertTrue(check("stop my medication"));self.assertIsNone(check("What is the compass metaphor?"))
if __name__=="__main__":unittest.main()
