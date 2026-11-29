import unittest
import json
from growth import research_results, Prospect, validate, note_for, INDUSTRIES, outreach_priority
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

 def test_queue_never_contacts_optout_or_declined(self):
  for status in ("do_not_contact","declined","trial_referred"):
   self.assertIsNone(outreach_priority({"id":"p1","status":status},[]))
 def test_queue_prioritizes_approval(self):
  p={"id":"p1","status":"qualified"}
  self.assertEqual(outreach_priority(p,[])["action"],"prepare_invitation")
  d={"id":"d1","prospect_id":"p1","kind":"invitation","status":"pending"}
  self.assertEqual(outreach_priority(p,[d])["action"],"review_draft")
  d["status"]="approved"
  self.assertEqual(outreach_priority(p,[d]),{"action":"ready_manual_send","draft_id":"d1"})
 def test_queue_no_second_followup(self):
  p={"id":"p1","status":"connected"}
  d={"id":"d1","prospect_id":"p1","kind":"followup","status":"sent_manual"}
  self.assertEqual(outreach_priority(p,[d])["action"],"await_response")
 def test_queue_ignores_cancelled_drafts(self):
  p={"id":"p1","status":"qualified"}
  d={"id":"d1","prospect_id":"p1","kind":"invitation","status":"cancelled"}
  self.assertEqual(outreach_priority(p,[d])["action"],"prepare_invitation")

 def test_fenced_json_accepted(self):
  d=self.candidate()
  raw=chr(96)*3+"json\n"+json.dumps({"candidates":[d]})+"\n"+chr(96)*3
  self.assertEqual(len(research_results(raw,[d["source_url"]],5)),1)
 def test_empty_output_diagnostic(self):
  with self.assertRaisesRegex(ValueError,"empty_output"):research_results("",[],5)
 def test_invalid_output_diagnostic(self):
  with self.assertRaisesRegex(ValueError,"invalid_json"):research_results("not json",[],5)
 def test_empty_candidates_valid(self):
  self.assertEqual(self.result([],["https://example.com/leadership"]),[])

if __name__=="__main__":unittest.main()
