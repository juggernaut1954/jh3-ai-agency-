import hashlib
import unittest
from datetime import date
from unittest.mock import Mock
from growth_replenishment import claim, eligible, name_key, stage, run_daily

class Result:
    def __init__(self,row=None,rows=()):
        self.row=row
        self.rows=rows
    def fetchone(self):return self.row
    def __iter__(self):return iter(self.rows)

class FakeConnection:
    def __init__(self,token="a"*64,existing=None,inventory=18,added=0,claimed=False):
        self.token=token
        self.existing=existing or []
        self.inventory=inventory
        self.added=added
        self.claimed=claimed
        self.insertions=[]
        self.state="running"
        self.calls=[]
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def execute(self,sql,params=()):
        self.calls.append((sql,params))
        if "encode(token_hash" in sql:return Result({"token_hash":hashlib.sha256(self.token.encode()).hexdigest()})
        if "INSERT INTO growth_private.replenishment_runs" in sql:
            if self.claimed:return Result()
            self.claimed=True
            return Result({"run_date":date(2026,12,6)})
        if "SELECT state,added FROM" in sql:return Result({"state":self.state,"added":self.added})
        if "SELECT count(*) AS n FROM growth_private.prospects" in sql:return Result({"n":self.inventory})
        if "SELECT count(*) AS n FROM growth_private.assisted_discovery" in sql:return Result({"n":len(self.insertions)})
        if "UNION SELECT person" in sql:return Result(rows=[{"person":p} for p in self.existing])
        if "INSERT INTO growth_private.assisted_discovery" in sql:
            self.insertions.append(params)
            return Result({"id":len(self.insertions)})
        if "SET added=added+" in sql:self.added+=params[0]
        if "SET state=?" in sql:self.state=params[0]
        return Result()

def candidate(person="Example Person",title="Chief Risk Officer"):
    return {"person":person,"company":"Fictional Bank","title":title,"region":"US","source_url":"https://example.com/leadership","evidence":"Fictional evidence, not a real person."}

class WorkerTests(unittest.TestCase):
    def test_auth_and_daily_claim(self):
        c=FakeConnection()
        self.assertIsNone(claim(c,"invalid"))
        self.assertEqual(c.calls,[])
        self.assertIsNone(claim(c,"b"*64))
        self.assertEqual(claim(c,"a"*64),date(2026,12,6))
        self.assertIs(claim(c,"a"*64),False)
    def test_eligibility(self):
        self.assertTrue(eligible(candidate()))
        self.assertFalse(eligible(candidate(title="Branch Teller")))
        self.assertFalse(eligible(dict(candidate(),source_url="http://example.com")))
        self.assertEqual(name_key("Example J. Person"),"examplejperson")
    def test_known_duplicate_and_new_duplicate(self):
        c=FakeConnection(existing=["Existing Name"])
        rows=[candidate("Existing-Name"),candidate("New Person"),candidate("New-Person"),candidate("Branch Staff","Teller")]
        self.assertEqual(stage(c,date(2026,12,6),rows),1)
        self.assertEqual(c.added,1)
        self.assertEqual(len(c.insertions),1)
    def test_daily_and_inventory_caps(self):
        c=FakeConnection(inventory=59,added=19)
        self.assertEqual(stage(c,date(2026,12,6),[candidate("New One"),candidate("New Two")]),1)
        self.assertEqual(c.added,20)
        self.assertEqual(stage(c,date(2026,12,6),[candidate("Third Name")]),0)
    def test_full_reserve_skips_api(self):
        c=FakeConnection(inventory=60)
        research=Mock()
        run_daily(lambda:c,research,Mock(),date(2026,12,6))
        research.assert_not_called()
        self.assertEqual(c.state,"reserve_full")

if __name__=="__main__":unittest.main()
