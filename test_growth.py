import unittest
import json
from growth import research_results, Prospect, validate, note_for, INDUSTRIES
from fastapi import HTTPException

class GrowthTests(unittest.TestCase):
 def candidate(self,source="https://example.com/leadership"):
  return {"company":"Fictional Bank","person":"Example Person","title":"Chief Compliance Officer","region":"US","evidence":"Fictional company leadership source for test","source_url":source}
 def result(self,rows,urls,limit=5):
  return research_results(json.dumps({"candidates":rows}),urls,limit)
 def test_cited_source(self):
  self.assertEqual(len(self.result([self.candidate()],["https://example.com/leadership"])),1)
 def test_invented_source(self):
  self.assertEqual(self.result([self.candidate()],["https://example.com/other"]),[])
 def test_linkedin_excluded(self):
  url="https://www.linkedin.com/in/fictional"
  self.assertEqual(self.result([self.candidate(url)],[url]),[])
 def test_duplicate(self):
  d=self.candidate()
  self.assertEqual(len(self.result([d,d],[d["source_url"]])),1)
 def test_limit(self):
  rows=[dict(self.candidate(),person="Person "+str(i)) for i in range(8)]
  self.assertEqual(len(self.result(rows,[rows[0]["source_url"]],3)),3)
 def test_invalid_json(self):
  with self.assertRaises(ValueError):research_results("invalid",[],5)
 def test_profile_normalization(self):
  d=self.candidate();d.update(industry="Banking",profile="https://linkedin.com/in/Example-Person/")
  p=validate(Prospect(**d))
  self.assertEqual(p["profile"],"https://www.linkedin.com/in/example-person")
  self.assertEqual(p["score"],100)
 def test_reject_spoofed_profile(self):
  d=self.candidate();d.update(industry="Banking",profile="https://linkedin.com.evil.example/in/test")
  with self.assertRaises(HTTPException):validate(Prospect(**d))
 def test_invitation_limit_all_industries(self):
  for industry in INDUSTRIES:
   note=note_for({"person":"X"*100,"industry":industry},"invitation")
   self.assertLessEqual(len(note),300)
   self.assertNotIn("https://",note)
 def test_followup_industry_link(self):
  for industry in INDUSTRIES:
   self.assertIn("/industries/"+industry.lower(),note_for({"person":"Test Person","industry":industry},"followup"))

if __name__=="__main__":unittest.main()
