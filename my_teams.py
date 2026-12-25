#!/usr/bin/env python3
"""My Teams: run `python my_teams.py`, then keep the window open. No installs needed."""
import json, time, random, webbrowser, datetime as dt
import urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8765

# source: ("espn", sport, league) or ("squiggle",) or None (news only for now)
# games = games in a regular season (check these each new season)
TEAMS = [
    dict(name="Brighton", full="Brighton", colour="#0057b8", source=("espn", "soccer", "eng.1"), games=38, news="Brighton Hove Albion"),
    dict(name="Braves", full="Atlanta Braves", colour="#ce1141", source=("espn", "baseball", "mlb"), games=162, news="Atlanta Braves"),
    dict(name="Penguins", full="Pittsburgh Penguins", colour="#c99700", source=("espn", "hockey", "nhl"), games=84, news="Pittsburgh Penguins"),
    dict(name="Falcons", full="Atlanta Falcons", colour="#a71930", source=("espn", "football", "nfl"), games=17, news="Atlanta Falcons"),
    dict(name="Swans", full="Sydney", colour="#e1251b", source=("squiggle",), games=23, news="Sydney Swans AFL"),
    dict(name="Sharks", full="Cronulla Sharks", colour="#00a5db", source=("nrl",), games=24, news="Cronulla Sharks NRL"),
    dict(name="Doosan Bears", full="Doosan Bears", colour="#4a4a8a", source=("kbo",), games=144, news="두산 베어스", korean=True),
]
# icon, league, finals places used for the estimate
for t, extra in zip(TEAMS, [("⚽", "EPL", 4), ("⚾", "MLB", 6), ("🏒", "NHL", 8), ("🏈", "NFL", 7),
                            ("🏉", "AFL", 10), ("🏉", "NRL", 8), ("⚾", "KBO", 5)]):
    t["icon"], t["league"], t["spots"] = extra
E = "https://a.espncdn.com/i/teamlogos/"
for t, logo in zip(TEAMS, [E + "soccer/500/331.png", E + "mlb/500/atl.png", E + "nhl/500/pit.png", E + "nfl/500/atl.png",
                          "https://squiggle.com.au/wp-content/themes/squiggle/assets/images/Sydney.jpg",
                          "https://www.nrl.com/.theme/sharks/badge.svg",
                          "https://sports-phinf.pstatic.net/team/kbo/default/OB.png"]):
    t["logo"] = logo
for t, url in zip(TEAMS, ["https://www.premierleague.com/tables", "https://www.mlb.com/standings", "https://www.nhl.com/standings",
                          "https://www.nfl.com/standings", "https://www.afl.com.au/ladder", "https://www.nrl.com/ladder/",
                          "https://www.koreabaseball.com/Record/TeamRank/TeamRankDaily.aspx"]):
    t["ladder"] = url
CACHE = {}

def near(table, position):
    """The rows from three places above to three below."""
    return table[max(0, position - 4):position + 3]

def odds(rows, me, total, spots, sims=4000):
    """Rough chance of finishing in the top `spots`. rows: (id, games played, win share 0-1).
    Ignores who plays whom, injuries and tie-break rules."""
    k = total * 0.15  # pull early records towards average
    calc = [(i, sh * p, max(total - p, 0), (sh * p + 0.5 * k) / (p + k)) for i, p, sh in rows]
    hits = 0
    for _ in range(sims):
        final = [(w + sum(random.random() < q for _ in range(left)) + random.random() * 0.01, i)
                 for i, w, left, q in calc]
        hits += me in [i for _, i in sorted(final, reverse=True)[:spots]]
    return round(100 * hits / sims)

def fetch(url):
    hit = CACHE.get(url)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    req = urllib.request.Request(url, headers={"User-Agent": "MyTeamsDashboard/1.0 (personal use)"})
    with urllib.request.urlopen(req, timeout=15) as r:
        body = r.read()
    CACHE[url] = (time.time(), body)
    return body

def get_json(url):
    return json.loads(fetch(url))

def espn(team):
    _, sport, league = team["source"]
    base = f"https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}"
    listing = get_json(base + "/teams?limit=100")["sports"][0]["leagues"][0]["teams"]
    tid = next(t["team"]["id"] for t in listing if team["full"].lower() in t["team"]["displayName"].lower())
    events = {}
    for extra in ([""] if sport != "soccer" else ["", "?fixture=true"]):
        for e in get_json(f"{base}/teams/{tid}/schedule{extra}").get("events", []):
            events[e["id"]] = e
    years = [e.get("season", {}).get("year") for e in events.values()]
    year = max((y for y in years if y), default=None)
    if year:
        for y in (year - 1, year - 2):
            try:
                for e in get_json(f"{base}/teams/{tid}/schedule?season={y}").get("events", []):
                    events[e["id"]] = e
            except Exception:
                pass  # history is a bonus
    games = []
    for e in events.values():
        comp = e["competitions"][0]
        sides = comp["competitors"]
        us = next(c for c in sides if str(c["team"]["id"]) == str(tid))
        them = next(c for c in sides if c is not us)
        def score(c):
            s = c.get("score")
            return s.get("displayValue") if isinstance(s, dict) else s
        done = comp.get("status", {}).get("type", {}).get("completed", False)
        games.append(dict(when=e["date"], opponent=them["team"]["displayName"], home=us.get("homeAway") == "home",
                          opp=str(them["team"]["id"]), playoff=sport != "soccer" and e.get("seasonType", {}).get("type") == 3, logo=(them["team"].get("logos") or [{}])[0].get("href") or (f"{E}soccer/500/{them['team']['id']}.png" if sport == "soccer" else None), done=done, score=f"{score(us)}-{score(them)}" if done else None))
    return games, espn_standing(sport, league, tid)

def espn_standing(sport, league, tid):
    data = get_json(f"https://site.api.espn.com/apis/v2/sports/{sport}/{league}/standings")
    mine, ranks = None, {}
    for group in data.get("children", [data]):
        rows = []
        for entry in group.get("standings", {}).get("entries", []):
            st = {x["name"]: x.get("value") for x in entry["stats"] if "name" in x}
            played = int(st.get("gamesPlayed") or sum(st.get(x) or 0 for x in ("wins", "losses", "ties")))
            if sport in ("soccer", "hockey"):
                share = (st.get("points") or 0) / ((3 if sport == "soccer" else 2) * max(played, 1))
            else:
                share = st.get("winPercent") or 0
            value = f"{int(st.get('points') or 0)} pts" if sport in ("soccer", "hockey") else f"{int(st.get('wins') or 0)}-{int(st.get('losses') or 0)}" + (f"-{int(st['ties'])}" if st.get("ties") else "")
            info = entry["team"]
            logo = (info.get("logos") or [{}])[0].get("href")
            rows.append((str(info["id"]), played, share, st, dict(name=info.get("displayName", ""), logo=logo, value=value)))
        if sport == "soccer":
            rows.sort(key=lambda r: r[3].get("rank") or 999)
        else:
            rows.sort(key=lambda r: r[3].get("points" if sport == "hockey" else "winPercent") or 0, reverse=True)
        for pos, r in enumerate(rows, 1):
            ranks[r[0]] = f"#{pos} in {group.get('name', 'table')}"
            if r[0] == str(tid):
                mine = dict(position=pos, group=group.get("name", ""), played=r[1], me=r[0],
                            rows=[x[:3] for x in rows],
                            near=near([dict(x[4], pos=n, me=x[0] == str(tid)) for n, x in enumerate(rows, 1)], pos))
    if mine:
        mine["ranks"] = ranks
    return mine

def squiggle(team):
    year = dt.date.today().year
    try:
        logos = {x["name"]: "https://squiggle.com.au" + x["logo"] for x in get_json("https://api.squiggle.com.au/?q=teams")["teams"]}
    except Exception:
        logos = {}
    games = []
    for y in (year - 2, year - 1, year, year + 1):
        for g in get_json(f"https://api.squiggle.com.au/?q=games;year={y}").get("games", []):
            if team["full"] not in (g.get("hteam"), g.get("ateam")) or not g.get("unixtime"):
                continue
            home = g["hteam"] == team["full"]
            done = g.get("complete") == 100
            ours, theirs = (g["hscore"], g["ascore"]) if home else (g["ascore"], g["hscore"])
            when = dt.datetime.fromtimestamp(g["unixtime"], dt.timezone.utc).isoformat()
            games.append(dict(when=when, opponent=(g["ateam"] if home else g["hteam"]) or "To be decided",
                              opp=g["ateam"] if home else g["hteam"], logo=logos.get(g["ateam"] if home else g["hteam"]), home=home, done=done, score=f"{ours}-{theirs}" if done else None))
    table = get_json(f"https://api.squiggle.com.au/?q=standings;year={year}").get("standings", [])
    row = next((r for r in table if r["name"] == team["full"]), None)
    standing = row and dict(position=row["rank"], group="AFL ladder", played=row["played"], me=team["full"],
        near=near([dict(pos=r["rank"], name=r["name"], logo=logos.get(r["name"]), value=f"{r.get('pts', 0)} pts", me=r["name"] == team["full"])
                   for r in sorted(table, key=lambda r: r["rank"])], row["rank"]),
        ranks={r["name"]: f"#{r['rank']} on the AFL ladder" for r in table},
        rows=[(r["name"], r["played"], (r["wins"] + r["draws"] / 2) / max(r["played"], 1)) for r in table])
    return games, standing

def nrl(team):
    year = dt.date.today().year
    def rnd(args):
        try:
            return get_json("https://www.nrl.com/draw/data?competition=111&season=%d&round=%d" % args).get("fixtures", [])
        except Exception as e:
            return e
    games, failures, seen = [], [], set()
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(rnd, [(y, r) for y in (year - 1, year, year + 1) for r in range(1, 32)]))
    for fixtures in results:
        if isinstance(fixtures, Exception):
            failures.append(fixtures)
            continue
        for f in fixtures:
            h, a = f.get("homeTeam") or {}, f.get("awayTeam") or {}
            when = (f.get("clock") or {}).get("kickOffTimeLong")
            if not when or "Sharks" not in (h.get("nickName"), a.get("nickName")) or when in seen:
                continue
            seen.add(when)
            home = h.get("nickName") == "Sharks"
            us, them = (h, a) if home else (a, h)
            done = f.get("matchState") == "FullTime"
            games.append(dict(when=when, opponent=them.get("nickName", "To be decided"), home=home, opp=them.get("nickName"), logo="https://www.nrl.com/.theme/%s/badge.svg" % (them.get("theme") or {}).get("key"),
                              done=done, score=f"{us.get('score')}-{them.get('score')}" if done else None))
    if not games and failures:
        raise failures[0]
    standing = None
    try:
        rows = get_json(f"https://www.nrl.com/ladder/data?competition=111&season={year}")["positions"]
        for pos, r in enumerate(rows, 1):
            if r.get("teamNickname") == "Sharks":
                standing = dict(position=pos, group="NRL ladder", played=r["stats"]["played"], me="Sharks",
                    near=near([dict(pos=n, name=x["teamNickname"], value=f"{x['stats'].get('points', 0)} pts", me=x["teamNickname"] == "Sharks",
                                    logo="https://www.nrl.com/.theme/%s/badge.svg" % (x.get("theme") or {}).get("key"))
                               for n, x in enumerate(rows, 1)], pos),
                    ranks={x["teamNickname"]: f"#{n} on the NRL ladder" for n, x in enumerate(rows, 1)},
                    rows=[(x["teamNickname"], x["stats"]["played"],
                           (x["stats"]["wins"] + x["stats"].get("drawn", 0) / 2) / max(x["stats"]["played"], 1)) for x in rows])
    except Exception:
        pass
    return games, standing

def kbo(team):
    today = dt.date.today()
    api = "https://api-gw.sports.naver.com/"
    games = []
    for year in (today.year - 1, today.year, today.year + 1):
        for month in range(3, 12):
            last = 31 if month in (3, 5, 7, 8, 10) else 30
            data = get_json(api + "schedule/games?fields=basic&upperCategoryId=kbaseball&categoryId=kbo"
                            f"&fromDate={year}-{month:02}-01&toDate={year}-{month:02}-{last}&size=500")
            for g in data["result"]["games"]:
                if "OB" not in (g.get("homeTeamCode"), g.get("awayTeamCode")) or g.get("cancel") or g.get("roundCode") == "kbo_e":
                    continue
                home = g["homeTeamCode"] == "OB"
                done = g.get("statusCode") == "RESULT"
                ours, theirs = g.get("homeTeamScore"), g.get("awayTeamScore")
                if not home:
                    ours, theirs = theirs, ours
                games.append(dict(when=g["gameDateTime"] + "+09:00", opponent=g["awayTeamName" if home else "homeTeamName"],
                                  home=home, opp=g.get("awayTeamCode" if home else "homeTeamCode"), logo="https://sports-phinf.pstatic.net/team/kbo/default/%s.png" % g.get("awayTeamCode" if home else "homeTeamCode"), done=done, score=f"{ours}-{theirs}" if done else None))
    standing = None
    try:
        rows = get_json(api + f"statistics/categories/kbo/seasons/{today.year}/teams")["result"]["seasonTeamStats"]
        r = next(r for r in rows if r.get("teamId") == "OB")
        standing = dict(position=r["ranking"], group="KBO", played=r["gameCount"], me="OB",
                        ranks={x["teamId"]: f"#{x['ranking']} in the KBO" for x in rows})
        standing["near"] = near([dict(pos=x["ranking"], name=x.get("teamName") or x["teamId"], me=x["teamId"] == "OB",
                                      logo="https://sports-phinf.pstatic.net/team/kbo/default/%s.png" % x["teamId"],
                                      value=f"{x.get('winGameCount', '?')}-{x.get('loseGameCount', '?')}")
                                 for x in sorted(rows, key=lambda x: x["ranking"])], r["ranking"])
        standing["rows"] = [(x["teamId"], x["gameCount"], x["winGameCount"] / max(x["winGameCount"] + x["loseGameCount"], 1)) for x in rows]
    except Exception:
        pass
    return games, standing

def news(query, korean=False):
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": query + " when:14d", **({"hl": "ko", "gl": "KR", "ceid": "KR:ko"} if korean else {"hl": "en-AU", "gl": "AU", "ceid": "AU:en"})})
    items = ET.fromstring(fetch(url)).findall("./channel/item")[:5]
    return [dict(title=i.findtext("title"), link=i.findtext("link")) for i in items]

def team_data(i):
    team = TEAMS[i]
    out = dict(games=[], standing=None, news=[], errors=[])
    if team["source"]:
        try:
            loader = dict(espn=espn, squiggle=squiggle, nrl=nrl, kbo=kbo)[team["source"][0]]
            games, out["standing"] = loader(team)
            games.sort(key=lambda g: g["when"])
            now = dt.datetime.now(dt.timezone.utc)
            nxt = next((g for g in games if not g["done"] and
                        dt.datetime.fromisoformat(g["when"].replace("Z", "+00:00")) > now), None)
            st = out["standing"]
            out["ends"] = max((g["when"] for g in games if not g["done"]), default=None)
            if nxt:
                out["h2h"] = [g for g in games if g["done"] and g["opp"] == nxt["opp"]][-5:]
                out["opponent_rank"] = st and st.get("ranks", {}).get(nxt["opp"])
            for g in games:
                g["rank"] = ((st or {}).get("ranks", {}).get(g["opp"]) or "").split(" ")[0]
            if st and st.get("rows") and st["played"] < team["games"]:
                out["odds"] = odds(st["rows"], st["me"], team["games"], team["spots"])
            out["games"] = [g for g in games if g["done"]][-5:] + [g for g in games if not g["done"]][:5]
        except Exception as e:
            out["errors"].append(f"Scores didn't load ({type(e).__name__}: {e})")
    try:
        out["news"] = news(team["news"], team.get("korean", False))
    except Exception as e:
        out["errors"].append(f"News didn't load ({type(e).__name__}: {e})")
    return out

PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>My Teams</title><style>
:root{--bg:#e9eef2;--card:#fff;--ink:#14202b;--soft:#5b6875;color-scheme:light}
@media(prefers-color-scheme:dark){:root{--bg:#101820;--card:#1b2630;--ink:#e8edf2;--soft:#9aa8b5;color-scheme:dark}}
body{margin:0 auto;max-width:1200px;padding:24px;background:var(--bg);color:var(--ink);font:14px/1.4 system-ui,sans-serif}
h1,h2{margin:0}a{color:inherit}.soft{color:var(--soft)}
.logo{width:var(--s);height:var(--s);flex:none;border-radius:50%;background:#fff;color:#222;display:grid;place-items:center;font-weight:800;overflow:hidden}
.logo img{width:80%;height:80%;object-fit:contain}
.top{background:#0b3552;color:#fff;border-radius:14px;padding:14px;margin:12px 0 28px}.top .soft{color:#c5d5e2}
#next{display:flex;gap:10px;overflow-x:auto;padding-top:10px}
#next>div{flex:0 0 140px;background:var(--card);color:var(--ink);border:3px solid;border-radius:10px;overflow:hidden;text-align:center;padding-bottom:8px}
#next .soft{color:var(--soft)}.tag{color:#fff;font-weight:700;padding:5px;margin-bottom:6px;text-shadow:0 1px 3px #000c}
.pair,.row{display:flex;align-items:center;justify-content:center;gap:8px;flex-wrap:wrap}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:16px;align-items:start}
section{background:var(--card);border-radius:12px;overflow:hidden}
header{display:flex;align-items:center;gap:12px;padding:14px;color:#fff;text-shadow:0 1px 3px #000a}
header h2{flex:1}header .logo{text-shadow:none}.pos{font-size:36px;font-weight:800}
.body{padding:14px;text-align:center}
.bar{height:20px;background:#8884;position:relative}.bar i{display:block;height:100%}
.bar span{position:absolute;inset:0;font-size:12px;font-weight:700;line-height:20px;text-align:center;color:#fff;text-shadow:0 0 3px #000,0 0 3px #000}
.panel{border:1px solid #8885;border-radius:10px;padding:10px;margin-bottom:12px}h3{font-size:15px;margin:0 0 8px;text-align:left}
table{width:100%;border-collapse:collapse;text-align:left;margin-bottom:8px}td{padding:3px 4px}tr.me{background:#8884;font-weight:800}
.off{opacity:.55;filter:grayscale(.85)}.off:hover,.off:focus-within{opacity:1;filter:none}
.badge{font-size:12px;font-weight:700;border:1px solid #fff;border-radius:20px;padding:3px 8px}
.mini{width:10px;height:10px;border-radius:50%;display:inline-block}
.rings{display:flex;justify-content:space-around;margin-bottom:12px}
.ring{width:92px;height:92px;border-radius:50%;display:grid;place-items:center;margin:auto}
.ring b{width:70px;height:70px;border-radius:50%;background:var(--card);display:grid;place-items:center;font-size:20px}
.match{border-block:1px solid #8884;padding:12px 0;margin:10px 0}.big{font-size:18px;font-weight:700}
.dot{width:26px;height:26px;border-radius:50%;display:grid;place-items:center;color:#fff;font-weight:700}
.W{background:#1c7c43}.L{background:#b3261e}.D{background:#6b7280}
summary{cursor:pointer;margin-top:10px}ul{text-align:left;padding-left:18px}li{margin:6px 0}
</style><h1>My Teams</h1><div class="soft" id="tz"></div><div class="top"><h2>📅 Next up across all sports</h2><div id="next">Loading…</div></div><main></main>
<script>
const TEAMS=__TEAMS__, upcoming=[];
const el=(tag,text,parent,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;parent&&parent.append(e);return e};
const logo=(url,name,size,p)=>{const box=el('span',null,p,'logo');box.style.setProperty('--s',size+'px');box.title=name;
  const short=()=>box.textContent=name.slice(0,2);
  if(url){const i=el('img',null,box);i.alt=name;i.onerror=short;i.src=url}else short();return box};
const day=s=>new Date(s).toLocaleDateString([], {weekday:'short',day:'numeric',month:'short'});
const clock=s=>new Date(s).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'});
const away=s=>{const n=Math.round((new Date(s).setHours(0,0,0,0)-new Date().setHours(0,0,0,0))/864e5);return n<=0?'Today':n==1?'Tomorrow':'In '+n+' days'};
const versus=g=>(g.home?'vs ':'at ')+g.opponent+(g.rank?' ('+g.rank+')':'');
const dots=(games,p)=>{const row=el('div',null,p,'row');games.forEach(g=>{const [a,b]=g.score.split('-').map(Number),r=a>b?'W':a<b?'L':'D';
  el('span',r,row,'dot '+r).title=day(g.when)+' '+new Date(g.when).getFullYear()+', '+(g.home?'home ':'away ')+g.opponent+', '+g.score})};
const ring=(p,value,text,label,colour)=>{const w=el('div',null,p),r=el('div',null,w,'ring');
  r.style.background=`conic-gradient(${colour} ${value}%, #8884 0)`;el('b',text,r);el('div',label,w)};
document.getElementById('tz').textContent='Times shown in '+Intl.DateTimeFormat().resolvedOptions().timeZone;
TEAMS.forEach(async(t,i)=>{
  const s=el('section',null,document.querySelector('main')),head=el('header',null,s);s.style.order=1500;
  head.style.background=`linear-gradient(120deg, ${t.colour} 55%, #101820)`;
  logo(t.logo,t.name,64,head);const title=el('h2',t.name,head);el('div',t.icon+' '+t.league,title).style.fontSize='14px';
  const bar=el('div',null,s,'bar');const body=el('div','Loading…',s,'body');
  try{
    const d=await (await fetch('/api/'+i)).json();body.textContent='';
    d.errors.forEach(x=>el('div',x,body,'soft'));
    const st=d.standing;
    const done=d.games.filter(g=>g.done), next=d.games.filter(g=>!g.done&&new Date(g.when)>Date.now());
    const status=el('div',null,body,'panel');el('h3','📊 Current status',status);
    if(st){el('div','#'+st.position,head,'pos').title=st.group;
      const pct=Math.min(100,Math.round(100*st.played/t.games));
      el('i',null,bar).style.cssText=`width:${pct}%;background:${t.colour}`;el('span','Season '+pct+'% · '+st.played+'/'+t.games+' games',bar);
      const table=el('table',null,status);(st.near||[]).forEach(r=>{const tr=el('tr',null,table,r.me?'me':'');
        el('td',r.pos,tr);logo(r.logo,r.name,22,el('td',null,tr));el('td',r.name,tr);el('td',r.value,tr)});
      if(d.odds!=null)ring(status,d.odds,(d.odds>99?'>99':d.odds<1?'<1':d.odds)+'%',t.league=='EPL'?'Top 4 chance (est.)':'Playoff chance (est.)','#1c9c55');
      else if(st.played>=t.games)el('div','Regular season over',status,'soft')}
    else el('div','Ladder not available',status,'soft');
    if(done.length){el('div','Recent form',status,'soft');dots(done,status)}
    const link=el('a','Full '+t.league+' ladder',status);link.href=t.ladder;link.target='_blank';link.rel='noopener';
    // highest progress first; finished or dormant seasons last
    const soon=next.length&&new Date(next[0].when)-Date.now()<45*864e5;
    const share=st?st.played/t.games:null;
    const off=!soon&&!d.errors.length&&(st?share>=0.95:done.length>0);
    const last=done[done.length-1];
    const playoffs=soon&&(next[0].playoff||(share>=1&&last&&Date.now()-new Date(last.when)<30*864e5&&new Date(next[0].when)-Date.now()<14*864e5));
    const days=x=>Math.max(0,Math.round((new Date(x)-Date.now())/864e5));
    // playoffs first, then the season ending soonest, then unknown, then finished
    s.style.order=playoffs?days(next[0].when):off?2000:d.ends&&share!=null&&share<1?100+days(d.ends):1500;
    if(playoffs)el('span','🏆 Playoffs',head,'badge');
    else if(!off&&share!=null&&share<1)el('span',(t.games-st.played)+' games left',head,'badge');
    if(off){s.classList.add('off');el('span','💤 Season complete',head,'badge')}
    const coming=el('div',null,body,'panel');el('h3','🗓️ Upcoming matches',coming);
    const m=el('div',null,coming);
    if(next.length){const g=next[0],pair=el('div',null,m,'pair');
      logo(t.logo,t.name,52,pair);el('span',g.home?'vs':'at',pair,'soft');logo(g.logo,g.opponent,52,pair);
      el('div',g.opponent+(g.rank?' ('+g.rank+')':''),m,'big');
      el('div',away(g.when)+', '+day(g.when)+' '+clock(g.when),m);
      if(d.h2h&&d.h2h.length){const row=el('div',null,m,'row');el('span','Past meetings',row,'soft');
        d.h2h.forEach(x=>{const [a,b]=x.score.split('-').map(Number);el('span',null,row,'mini '+(a>b?'W':a<b?'L':'D')).title=day(x.when)+' '+new Date(x.when).getFullYear()+', '+x.score})}
      if(next.length>1){const more=el('div',null,coming,'row');more.style.marginTop='10px';next.slice(1).forEach(x=>{const c=el('div',null,more);
        logo(x.logo,x.opponent,34,c).title=versus(x)+', '+day(x.when)+' '+clock(x.when);el('div',new Date(x.when).getDate()+'/'+(new Date(x.when).getMonth()+1),c,'soft')})}
    }else el('div','No upcoming games listed',m,'soft');
    const h=el('details',null,body);el('summary','📰 Headlines ('+d.news.length+')',h);const list=el('ul',null,h);
    d.news.forEach(n=>{const a=el('a',n.title,el('li',null,list));if(/^https?:/.test(n.link)){a.href=n.link;a.target='_blank';a.rel='noopener'}});
    next.forEach(g=>upcoming.push({...g,team:t}));
  }catch(e){body.textContent='Could not load. Check Terminal is still running, then refresh.'}
  const strip=document.getElementById('next');strip.textContent='';
  upcoming.sort((a,b)=>new Date(a.when)-new Date(b.when));
  upcoming.slice(0,10).forEach(g=>{const c=el('div',null,strip);c.style.borderColor=g.team.colour;c.title=g.team.name+' '+versus(g);
    const tag=el('div',g.team.icon+' '+g.team.league,c,'tag');tag.style.background=g.team.colour;el('div',away(g.when),c,'soft');const pair=el('div',null,c,'pair');logo(g.team.logo,g.team.name,36,pair);logo(g.logo,g.opponent,36,pair);
    el('div',day(g.when),c);el('b',clock(g.when),c)});
});
</script>"""

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            body, kind = PAGE.replace("__TEAMS__", json.dumps(TEAMS)).encode(), "text/html"
        elif self.path.startswith("/api/") and self.path[5:] in map(str, range(len(TEAMS))):
            body, kind = json.dumps(team_data(int(self.path[5:]))).encode(), "application/json"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"My Teams is running at http://localhost:{PORT}  (Ctrl+C to stop)")
    webbrowser.open(f"http://localhost:{PORT}")
    server.serve_forever()
