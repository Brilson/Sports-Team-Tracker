"""Builds a static copy of the dashboard into ./site (run by GitHub)."""
import json, os
from concurrent.futures import ThreadPoolExecutor
import my_teams as app

os.makedirs("site/api", exist_ok=True)
with ThreadPoolExecutor(7) as pool:
    for i, data in enumerate(pool.map(app.team_data, range(len(app.TEAMS)))):
        with open(f"site/api/{i}.json", "w") as f:
            json.dump(data, f)
        print(app.TEAMS[i]["name"], data["errors"] or "ok")

page = app.PAGE.replace("__TEAMS__", json.dumps(app.TEAMS))
for old, new in [
    ("fetch('/api/'+i)", "fetch('api/'+i+'.json',{cache:'no-store'})"),
    ("minmax(340px,1fr)", "minmax(min(340px,100%),1fr)"),  # fits narrow phones
    ("padding:24px;", "padding:12px;"),
    ("Check Terminal is still running, then refresh.", "Try refreshing."),
    ("<title>", '<meta name="apple-mobile-web-app-title" content="My Teams"><title>'),
]:
    assert old in page, old
    page = page.replace(old, new)
with open("site/index.html", "w") as f:
    f.write(page)
