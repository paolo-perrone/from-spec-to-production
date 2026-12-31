"""Draws the 120 cases of rules.txt and saves each as one text file. Seed 20261230. Uses gh and curl, reads only."""
import calendar, json, os, random, re, subprocess, sys, html, time
K=os.path.dirname(os.path.abspath(__file__)); C=os.path.join(K,"cases"); os.makedirs(C,exist_ok=True)
rnd=random.Random(20261230)
def gh(*a):
    for i in range(6):
        r=subprocess.run(["gh","api",*a],capture_output=True,text=True)
        if r.returncode==0: return json.loads(r.stdout)
        time.sleep(20 if "rate" in r.stderr.lower() or "secondary" in r.stderr.lower() else 5)
    raise SystemExit("gh failed: "+" ".join(a)+" "+r.stderr[:200])
def page(url):
    try:
        r=subprocess.run(["curl","-sL","-m","45","-A","Mozilla/5.0","-w","\n%{http_code}",url],capture_output=True)
        t=r.stdout.decode("utf-8","ignore"); t,code=t.rsplit("\n",1)
    except Exception as e: return "", "failed"
    t=re.sub(r"(?s)<(script|style|svg|noscript|head)\b.*?</\1>"," ",t); t=re.sub(r"(?i)</?(p|div|li|h\d|br|tr|pre)[^>]*>","\n",t)
    t=html.unescape(re.sub(r"<[^>]+>"," ",t)); t=re.sub(r"[ \t]+"," ",t); t=re.sub(r"\n\s*\n+","\n",t).strip()
    return t, code
# A
md=open(os.path.join(K,"post-mortems-readme-2026-12-30.md"),encoding="utf-8").read()
body=md[md.index("## Config Errors"):md.index("## Other lists of postmortems")]
entries=[e.strip() for e in re.split(r"\n\s*\n",body) if e.strip().startswith("[")]
A=rnd.sample(entries,60); out=[]
for i,e in enumerate(A,1):
    m=re.match(r"\[([^\]]+)\]\((\S+?)\)",e); url=m.group(2) if m else ""
    t,code=page(url) if url else ("","none"); ok=code=="200" and len(t)>600
    f="A%02d"%i; open(os.path.join(C,f+".txt"),"w",encoding="utf-8").write("CASE %s\nLIST A, outages\nWHAT THE LIST SAYS: %s\nSOURCE: %s (opened: %s, %s)\n\n%s"%(f,e,url,"yes" if ok else "no",code,t[:16000] if ok else ""))
    out.append({"id":f,"name":m.group(1) if m else "","url":url,"opened":ok})
# B
repos=["open-webui/open-webui","langgenius/dify","langchain-ai/langchain","BerriAI/litellm","run-llama/llama_index"]; pool={}
for r in repos:
    nums=set()
    for mo in range(1,13):
        last=calendar.monthrange(2026,mo)[1]
        for a,b in ((1,15),(16,last)):
            p=1
            while True:
                d=gh("-X","GET","search/issues","-f","q=repo:%s is:issue is:closed reason:completed label:bug created:2026-%02d-%02d..2026-%02d-%02d"%(r,mo,a,mo,b),"-f","per_page=100","-f","page=%d"%p)
                nums|={x["number"] for x in d["items"]}; time.sleep(2.2)
                if len(d["items"])<100 or p>=10: break
                p+=1
    pool[r]=sorted(nums); print(r,len(nums),flush=True)
n=0
for r in repos:
    for num in rnd.sample(pool[r],12):
        n+=1; f="B%02d"%n; x=gh("repos/%s/issues/%d"%(r,num)); cs=gh("repos/%s/issues/%d/comments?per_page=30"%(r,num))
        txt="\n\n".join("-- %s: %s"%(c["user"]["login"],(c["body"] or "")[:2500]) for c in cs)
        open(os.path.join(C,f+".txt"),"w",encoding="utf-8").write("CASE %s\nLIST B, bugs in AI apps\nPROJECT: %s\nSOURCE: %s\nTITLE: %s\n\n%s\n\nCOMMENTS\n%s"%(f,r,x["html_url"],x["title"],(x["body"] or "")[:9000],txt[:9000]))
        out.append({"id":f,"name":r+"#"+str(num),"url":x["html_url"],"opened":True})
json.dump({"entries_in_A":len(entries),"pool_B":{r:len(v) for r,v in pool.items()},"cases":out},open(os.path.join(K,"drawn.json"),"w"),indent=1)
print("entries in A",len(entries),"| pages that opened",sum(c["opened"] for c in out[:60]),"of 60")
