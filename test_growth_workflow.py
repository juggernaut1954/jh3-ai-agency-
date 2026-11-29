import os
import sqlite3
import tempfile
import unittest
from uuid import uuid4, UUID
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from growth import install_growth

# This fixture is intentionally isolated from the live PostgreSQL database.
# It exercises HTTP routing, authentication, CSRF and business transitions.
os.environ["SESSION_SECRET"]="test-only-session-secret-not-for-deployment"
os.environ["ADMIN_PASSWORD"]="test-only-password-not-for-deployment"
from security import install_security

class TestConnection:
 pg=True
 def __init__(self,path):
  self.conn=sqlite3.connect(path)
  self.conn.row_factory=sqlite3.Row
  self.conn.create_function("new_uuid",0,lambda:str(uuid4()))
  self.conn.execute("PRAGMA foreign_keys=ON")
 def execute(self,sql,params=()):
  sql=sql.replace("growth_private.","").replace(" FOR UPDATE","")
  return self.conn.execute(sql,tuple(str(p) if isinstance(p,UUID) else p for p in params))
 def __enter__(self):return self
 def __exit__(self,typ,value,tb):
  try:
   if typ:self.conn.rollback()
   else:self.conn.commit()
  finally:self.conn.close()

class WorkflowTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory()
  self.path=self.temp.name+"/workflow.db"
  with TestConnection(self.path) as c:
   c.conn.executescript("""
CREATE TABLE prospects(id TEXT PRIMARY KEY DEFAULT (new_uuid()),company TEXT,industry TEXT,region TEXT,person TEXT,title TEXT,profile TEXT UNIQUE,source_url TEXT,evidence TEXT,score INTEGER,status TEXT DEFAULT 'research',created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE drafts(id TEXT PRIMARY KEY DEFAULT (new_uuid()),prospect_id TEXT REFERENCES prospects(id),kind TEXT,body TEXT,status TEXT DEFAULT 'pending',created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE events(id INTEGER PRIMARY KEY,prospect_id TEXT REFERENCES prospects(id),event TEXT,detail TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
""")
  app=FastAPI()
  install_growth(app,lambda:TestConnection(self.path),lambda *a: "Fixture draft only; no external AI request.")
  install_security(app)
  self.client=TestClient(app,base_url="https://testserver",follow_redirects=False)
  self.addCleanup(self.client.close)
  self.addCleanup(self.temp.cleanup)
  self.payload={"company":"Fictional Bank","industry":"Banking","region":"US","person":"Test Person","title":"Chief Compliance Officer","profile":"https://www.linkedin.com/in/fictional-test","source_url":"https://example.com/leadership","evidence":"Synthetic fixture evidence for testing only"}
 def login(self):
  response=self.client.post("/login",data={"password":"test-only-password-not-for-deployment"})
  self.assertEqual(response.status_code,303)
  self.headers={"X-CSRF-Token":self.client.cookies.get("jh3_csrf"),"Origin":"https://testserver"}
 def post(self,path,payload,code=200):
  r=self.client.post(path,json=payload,headers=self.headers)
  self.assertEqual(r.status_code,code,r.text)
  return r.json()
 def decision(self,path,status,code=200):
  return self.post(path,{"status":status,"reason":"Synthetic workflow test confirmation"},code)
 def stage(self):
  return self.post("/api/growth/prospects",self.payload)["id"]
 def test_authentication_and_csrf(self):
  self.assertEqual(self.client.get("/api/growth/prospects").status_code,401)
  self.assertEqual(self.client.get("/growth").status_code,303)
  self.login()
  self.assertEqual(self.client.get("/growth").status_code,200)
  self.assertEqual(self.client.post("/api/growth/prospects",json=self.payload).status_code,403)
  self.assertEqual(self.client.post("/api/growth/prospects",json=self.payload,headers={**self.headers,"Origin":"https://other.example"}).status_code,403)
 def test_full_invitation_workflow(self):
  self.login()
  pid=self.stage()
  base="/api/growth/prospects/"+pid
  self.post("/api/growth/prospects",self.payload,409)
  self.post(base+"/draft",{"kind":"invitation"},409)
  self.decision(base+"/decision","connected",409)
  self.decision(base+"/decision","qualified")
  d=self.post(base+"/draft",{"kind":"invitation"})
  self.assertLessEqual(len(d["body"]),300)
  self.post(base+"/draft",{"kind":"invitation"},409)
  dp="/api/growth/drafts/"+d["id"]+"/decision"
  self.decision(dp,"sent_manual",409)
  self.decision(dp,"approved")
  self.decision(dp,"sent_manual")
  self.decision(dp,"sent_manual",409)
  self.assertEqual(self.client.get("/api/growth/prospects").json()[0]["status"],"invited")
  self.post(base+"/draft",{"kind":"followup"},409)
  self.decision(base+"/decision","connected")
  follow=self.post(base+"/draft",{"kind":"followup"})
  self.assertIn("/industries/banking",follow["body"])
  fp="/api/growth/drafts/"+follow["id"]+"/decision"
  self.decision(fp,"approved")
  self.decision(base+"/decision","do_not_contact")
  self.decision(fp,"sent_manual",409)
  self.decision(base+"/decision","qualified",409)
  self.post(base+"/draft",{"kind":"followup"},409)
  drafts=self.client.get("/api/growth/drafts").json()
  self.assertEqual(next(x for x in drafts if x["id"]==follow["id"])["status"],"cancelled")
  self.assertTrue(any(x["event"]=="do_not_contact" for x in self.client.get("/api/growth/events").json()))
 def test_discovery_requires_authorization(self):
  self.login()
  self.post("/api/growth/research",{"industry":"Banking","region":"US","limit":3,"authorize_api_usage":False},400)

if __name__=="__main__":unittest.main()
