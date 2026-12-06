"""Dedicated daily banking research replenishment. No automatic outreach."""
import hashlib
import hmac
import logging
import re
import threading
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

TARGET = 60
DAILY_MAX = 20
ATTEMPT_MAX = 2
METHOD = "automated_public_web_research"
PATH = "/_internal/growth/replenish"
LOG = logging.getLogger("uvicorn.error")
NAME = "lower(regexp_replace(person,'[^a-zA-Z0-9]','','g'))"

def name_key(value):
    return re.sub(r"[^a-zA-Z0-9]", "", value).lower()

def inventory(c):
    staged = c.execute("""SELECT count(*) AS n FROM growth_private.prospects
        WHERE industry='Banking' AND status IN ('research','qualified')""").fetchone()["n"]
    review = c.execute("""SELECT count(*) AS n FROM growth_private.assisted_discovery a
        WHERE a.candidate_sector='Banking' AND a.source_method='automated_public_web_research'
        AND a.review_state='unverified' AND a.evidence_assessment NOT IN ('conflict','insufficient')
        AND a.captured_at >= clock_timestamp()-interval '30 days'
        AND NOT EXISTS (SELECT 1 FROM growth_private.prospects p
            WHERE lower(regexp_replace(p.person,'[^a-zA-Z0-9]','','g'))=
                  lower(regexp_replace(a.person,'[^a-zA-Z0-9]','','g')))""").fetchone()["n"]
    return {"staged":staged,"source_review":review,"total":staged+review}

def eligible(row):
    """Provider evidence is preliminary, never an assertion of verified profile."""
    if not isinstance(row,dict):return False
    if not all(isinstance(row.get(k),str) and row[k].strip() for k in ("person","company","title","region","evidence","source_url")):return False
    if len(name_key(row["person"]))<3:return False
    if not row["source_url"].startswith("https://"):return False
    title=row["title"].lower()
    return any(s in title for s in ("compliance","risk","bsa","aml","bank secrecy","regulatory")) and any(
        s in title for s in ("chief","head","director","vice president","vp","officer","manager","counsel"))

def claim(c,token):
    if not isinstance(token,str) or not re.fullmatch(r"[0-9a-f]{64}",token):return None
    row=c.execute("""SELECT encode(token_hash,'hex') AS token_hash FROM growth_private.replenishment_settings
        WHERE singleton AND enabled""").fetchone()
    if not row or not hmac.compare_digest(row["token_hash"],hashlib.sha256(token.encode()).hexdigest()):return None
    result=c.execute("""INSERT INTO growth_private.replenishment_runs(run_date,state,started_at)
        VALUES((clock_timestamp() at time zone 'UTC')::date,'running',clock_timestamp())
        ON CONFLICT(run_date) DO NOTHING RETURNING run_date""").fetchone()
    return result["run_date"] if result else False

def stage(c,day,rows):
    c.execute("SELECT pg_advisory_xact_lock(5383011)")
    run=c.execute("""SELECT state,added FROM growth_private.replenishment_runs WHERE run_date=? FOR UPDATE""",(day,)).fetchone()
    if not run or run["state"]!="running":return 0
    room=min(DAILY_MAX-run["added"],max(0,TARGET-inventory(c)["total"]))
    if room<=0:return 0
    known={name_key(r["person"]) for r in c.execute("""SELECT person FROM growth_private.prospects
        UNION SELECT person FROM growth_private.assisted_discovery""")}
    added=0
    for row in rows:
        if added>=room:break
        if not eligible(row):continue
        key=name_key(row["person"])
        if key in known:continue
        saved=c.execute("""INSERT INTO growth_private.assisted_discovery(
          person,company,title,search_sector,candidate_sector,source_batch,source_method,
          notes,priority_review,evidence_assessment,review_source_url,evidence_review_note,replenishment_run_date)
          VALUES(?,?,?,'Banking','Banking',?,'automated_public_web_research',?,true,'not_reviewed',?,?,?)
          ON CONFLICT DO NOTHING RETURNING id""",
          (row["person"][:150],row["company"][:200],row["title"][:240],(day.year-2000)*366+day.timetuple().tm_yday,
           ("Automated official-source research; reported region: "+row["region"])[:1000],
           row["source_url"][:500],("AI-reported evidence; independently review source and current professional profile before staging. "+row["evidence"])[:1000],day)).fetchone()
        if saved:
            known.add(key)
            added+=1
    c.execute("""UPDATE growth_private.replenishment_runs SET added=added+?,end_inventory=?
        WHERE run_date=? AND state='running'""",(added,inventory(c)["total"],day))
    return added

def finish(c,day,state,error=None):
    c.execute("""UPDATE growth_private.replenishment_runs SET state=?,error_code=?,end_inventory=?,
        finished_at=clock_timestamp() WHERE run_date=? AND state='running'""",(state,error,inventory(c)["total"],day))

def run_daily(db,run_research,request_type,day):
    error=None
    try:
        with db() as c:
            start=inventory(c)["total"]
            c.execute("UPDATE growth_private.replenishment_runs SET start_inventory=?,end_inventory=? WHERE run_date=? AND state='running'",(start,start,day))
            if start>=TARGET:
                finish(c,day,"reserve_full")
                return
        for attempt in range(1,ATTEMPT_MAX+1):
            with db() as c:
                current=c.execute("SELECT state,added,attempts FROM growth_private.replenishment_runs WHERE run_date=? FOR UPDATE",(day,)).fetchone()
                if not current or current["state"]!="running":return
                room=min(10,DAILY_MAX-current["added"],max(0,TARGET-inventory(c)["total"]))
                if room<=0:break
                if current["attempts"]!=attempt-1:return
                c.execute("UPDATE growth_private.replenishment_runs SET attempts=? WHERE run_date=?",(attempt,day))
            try:
                result=run_research(request_type(industry="Banking",region="United States",limit=room,authorize_api_usage=True),scheduled=(day,attempt))
                with db() as c:stage(c,day,result.get("results",[]))
            except HTTPException as exc:
                error="research_http_"+str(exc.status_code)
                if exc.status_code in (429,503):break
            except Exception as exc:
                error=type(exc).__name__[:80]
                break
        with db() as c:
            run=c.execute("SELECT added FROM growth_private.replenishment_runs WHERE run_date=?",(day,)).fetchone()
            n=inventory(c)["total"]
            state="complete" if run["added"]>=DAILY_MAX or n>=TARGET else "failed" if error and not run["added"] else "partial"
            finish(c,day,state,error)
            LOG.info("Growth replenishment %s: %s, saved=%d, reserve=%d",day,state,run["added"],n)
    except Exception as exc:
        LOG.warning("Growth replenishment worker failed: %s",type(exc).__name__)
        try:
            with db() as c:finish(c,day,"failed",type(exc).__name__[:80])
        except Exception:
            LOG.error("Growth replenishment audit update failed; scheduler will mark stale run")

def install_replenishment(app,db,run_research,request_type):
    @app.post(PATH,include_in_schema=False)
    def trigger(request:Request):
        token=request.headers.get("x-growth-run-token","")
        if not re.fullmatch(r"[0-9a-f]{64}",token):raise HTTPException(401,"Unauthorized")
        with db() as c:day=claim(c,token)
        if day is None:raise HTTPException(401,"Unauthorized")
        if day is False:return {"status":"already_handled"}
        try:
            threading.Thread(target=run_daily,args=(db,run_research,request_type,day),daemon=True,name="growth-daily-replenishment").start()
        except Exception:
            with db() as c:finish(c,day,"failed","worker_start_failed")
            raise HTTPException(503,"Worker unavailable")
        return JSONResponse({"status":"accepted"},status_code=202)

    @app.get("/api/growth/replenishment")
    def status():
        with db() as c:
            enabled=c.execute("SELECT enabled FROM growth_private.replenishment_settings WHERE singleton").fetchone()
            counts=inventory(c)
            latest=c.execute("""SELECT run_date,state,attempts,added,start_inventory,end_inventory,started_at,finished_at,error_code
                FROM growth_private.replenishment_runs ORDER BY run_date DESC LIMIT 1""").fetchone()
            delivery=c.execute("""SELECT dispatched_at,http_status,outcome FROM growth_private.replenishment_dispatch_log
                ORDER BY id DESC LIMIT 1""").fetchone()
            return {"enabled":bool(enabled and enabled["enabled"]),"target":TARGET,"daily_max":DAILY_MAX,"inventory":counts,
                    "latest":dict(latest) if latest else None,"delivery":dict(delivery) if delivery else None,
                    "notice":"Automated names require source and profile review. No outreach is sent."}
