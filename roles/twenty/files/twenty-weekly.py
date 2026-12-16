"""Monday weekly: grant deadlines, organisations to follow up, deployment deals, payments, contract renewals, contact clean-up. Posts the report as a Twenty note.
Usage: python3 twenty-weekly.py [--dry-run]
Config: TWENTY_URL and TWENTY_API_KEY env vars, else a .twenty-login file next to this script.
"""
import json, os, re, sys, unicodedata, urllib.request
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).parent
if os.environ.get("TWENTY_API_KEY"):
    cfg = {k: os.environ[k] for k in ("TWENTY_URL", "TWENTY_API_KEY")}
else:
    cfg = dict(l.split("=", 1) for l in (HERE / ".twenty-login").read_text().split() if "=" in l)
HORIZON = 60  # days ahead for grant deadlines / milestones (an application takes weeks)
RELANCE_AFTER = 60  # days without contact before a "Relancer <SDIS>" task is created
DORMANT_AFTER = 365  # days without contact after which an organisation is left out of the follow-ups (list and tasks)
RENEW_BEFORE = 183  # days before a deal's contract end to start the renewal alert and task
UNPAID_AFTER = 30  # days after the invoice / request before an unpaid payment is flagged
ENTITIES = {"PYRONEAR": "Pyronear", "PYROSOLUTIONS": "Pyro Solutions"}
DEFAULT_OWNER = lambda members: next(iter(members))  # owner when the leader is not a workspace member
# days without contact before an organisation shows up as "à relancer", per CRM status (missing = never listed)
STALE_AFTER = {"A_CONTACTER": 14, "A_RELANCER": 14, "O_1ER_CONTACT": 30, "O_1ER_RDV": 30, "EN_DISCUSSION": 30,
               "RECHERCHE_POINTS_HAUTS": 30, "CONTRACTUALISATION": 21, "EN_TEST": 30, "DEPLOIEMENT": 30, "MIS_EN_PLACE": 90}


def call(path, body=None, method=None):
    r = urllib.request.Request(cfg["TWENTY_URL"] + "/rest/" + path, data=json.dumps(body).encode() if body else None, method=method,
                               headers={"Authorization": "Bearer " + cfg["TWENTY_API_KEY"], "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r).read())


def records(obj):
    out, cursor = [], None
    while True:
        d = call(f"{obj}?limit=200" + (f"&starting_after={cursor}" if cursor else ""))
        out += d["data"][obj]
        if not d["pageInfo"]["hasNextPage"]:
            return out
        cursor = d["pageInfo"]["endCursor"]


def labels(obj, field):
    o = next(o for o in call("metadata/objects?limit=200")["data"] if o["nameSingular"] == obj)
    opts = next(f for f in o["fields"] if f["name"] == field)["options"]
    return {x["value"]: x["label"] for x in sorted(opts, key=lambda x: x["position"])}


def link(obj, r, label=None):
    """Markdown link to a record page in Twenty."""
    text = (label or r.get("name") or r.get("title") or "(sans nom)").strip().replace("[", "(").replace("]", ")")
    return f"[{text}]({cfg['TWENTY_URL']}/object/{obj}/{r['id']})"


def d(s):
    return date.fromisoformat(s[:10]) if s else None


def fr(x):
    return x.strftime("%d/%m") if x else "—"


def eur(c):
    return f"{c['amountMicros'] / 1e6:,.0f} €".replace(",", " ") if c and c.get("amountMicros") else ""


today = date.today()
end = today + timedelta(days=HORIZON)
DASHBOARD = cfg["TWENTY_URL"] + "/object/dashboard/e1735863-5f9c-4aa7-a152-0bac8924d777"
# views opened by the link under each section title (ids of this workspace's views)
VIEWS = {"projects": "opportunities?viewId=0633dde4-5df1-4942-864d-abca002c9289", "grants": "grants?viewId=b22d1f4c-ab5d-4706-a8a8-3caf602d546b",
         "companies": "companies?viewId=93830533-67c9-4b8a-bbb1-5e886833397a", "deals": "opportunities", "payments": "payments?viewId=7169b479-ca8b-4428-b1aa-6bc45e1f56b9", "tasks": "tasks?viewId=45a1ffe7-457e-442b-9c8d-9b4ecfe9a60a",
         "volunteers": "volunteers?viewId=a87736b3-1a23-4861-aecb-81c674b582ba"}


def section(title, view, label):
    return [title, f"→ [{label}]({cfg['TWENTY_URL']}/objects/{VIEWS[view]})"]
TIMESHEET = "https://docs.google.com/spreadsheets/d/1pEWsHjaBgcgh48f9luFrSjdWsa76-dsN18MrxjqIoNU/edit?gid=763913210#gid=763913210"
L = [f"Généré le {today.strftime('%d/%m/%Y')}. Vue en direct : [À faire bientôt]({DASHBOARD})", "",
     "## ⏱️ Temps passé", f"→ [Feuille des temps]({TIMESHEET})", "- Chacun a bien rempli son temps passé de la semaine ?", ""]
HEADER = len(L)  # projects are moved right after these lines

# --- Subventions
grants = [g for g in records("grants") if g.get("stage") not in ("REFUSEE", "TERMINEE", "ABANDONNEE")]
stage = labels("grant", "stage")
items = []
for g in grants:
    for key, what in [("deadline", "Deadline"), ("nextMilestone", "Échéance"), ("answerAt", "Réponse attendue")]:
        x = d(g.get(key))
        if x and x <= end and (x >= today - timedelta(days=7) or key == "nextMilestone"):
            items.append((x, what, g))
L += section(f"## 💰 Subventions — dates à venir ({HORIZON // 30} mois)", "grants", "Toutes les subventions")
if items:
    for x, what, g in sorted(items, key=lambda t: t[0]):
        late = " ⚠️ dépassée" if x < today else ""
        meta = ", ".join(v for v in [stage.get(g.get("stage"), "sans statut"), g.get("internalLead"), eur(g.get("amountRequested"))] if v)
        L.append(f"- **{fr(x)}** — {what}{late} : {link('grant', g)} ({meta})")
else:
    L.append(f"- Rien dans les {HORIZON} prochains jours.")
todo = [g for g in grants if g.get("stage") in (None, "A_ETUDIER", "EN_LECTURE", "A_CANDIDATER") and not d(g.get("deadline"))]
if todo:
    L.append(f"- {len(todo)} subvention(s) à étudier ou sans statut, sans deadline : " + ", ".join(link("grant", g, g["name"][:40]) for g in todo))
L.append("")

# --- Relances CRM
crm = labels("company", "crmStatus")
stale, never, dormant = [], [], []
companies = records("companies")
followed = [c for c in companies if not c.get("onHold")]  # "En pause": no relance, no default next action, no auto task
for c in followed:
    limit = STALE_AFTER.get(c.get("crmStatus"))
    if not c.get("isCrm") or limit is None:
        continue
    last = d(c.get("lastContactAt"))
    if last is None:
        never.append(c)
    elif (today - last).days > DORMANT_AFTER:
        dormant.append(c)
    elif (today - last).days > limit:
        stale.append(((today - last).days, c))
# default next action for followed partners: a dated "Relancer (auto)" the team overwrites with a real next step
AUTO = "Relancer (auto)"
for c in followed:
    limit = STALE_AFTER.get(c.get("crmStatus"))
    if not c.get("isCrm") or limit is None or (c.get("nextAction") or AUTO) != AUTO:
        continue
    last = d(c.get("lastContactAt"))
    due = (last + timedelta(days=limit) if last else today).isoformat()
    if (c.get("nextActionAt") or "")[:10] != due and "--dry-run" not in sys.argv:
        call(f"companies/{c['id']}", {"nextAction": AUTO, "nextActionAt": due}, "PATCH")
L += section("## 📞 À relancer", "companies", "Tous les partenaires")
for days, c in sorted(stale, key=lambda t: -t[0]):
    meta = ", ".join(v for v in [crm.get(c.get("crmStatus")), c.get("leader")] if v)
    L.append(f"- **{link('company', c)}** — dernier contact il y a {days} j ({meta})")
if not stale:
    L.append("- Personne en retard de relance 🎉")
if never:
    L.append(f"- Sans aucune date de contact ({len(never)}) : " + ", ".join(link("company", c) for c in never))
if dormant:
    L.append(f"- Ignorés, sans contact depuis plus d'un an ({len(dormant)}) : " + ", ".join(link("company", c) for c in dormant))
L.append("")

# --- Projets
all_deals = records("opportunities")
dstage = labels("opportunity", "stage")
cos = {c["id"]: c for c in companies}
COUNTS = [("stationsAssembled", "assemblées"), ("stationsShipped", "expédiées"), ("stationsInstalled", "installées"), ("stationsLive", "opérationnelles")]
p_start = len(L)
L += section("## 📡 Projets", "projects", "Tous les projets")
for value, label in dstage.items():
    group = [o for o in all_deals if o.get("stage") == value]
    if value == "EN_SERVICE":
        if group:
            L.append(f"- **{label}** ({len(group)}) : " + ", ".join(link("opportunity", o) for o in group))
        continue
    if not group:
        continue
    L.append(f"### {label} ({len(group)})")
    for o in sorted(group, key=lambda o: o.get("closeDate") or "9999"):
        planned = o.get("stationsPlanned")
        counts = ", ".join(f"{o.get(k) or 0}/{planned} {w}" for k, w in COUNTS if o.get(k)) if planned else ""
        meta = ", ".join(v for v in [f"{planned} sites prévus" if planned else "", counts,
                                     ("cible " + fr(d(o.get("closeDate")))) if o.get("closeDate") else ""] if v)
        co = cos.get(o.get("companyId"))
        L.append(f"- {link('opportunity', o)}" + (f" — {link('company', co)}" if co else "") + (f" ({meta})" if meta else ""))
if not all_deals:
    L.append("- Aucun projet.")
L.append("")

# --- Bénévoles : qui fait quoi, par statut ; inactifs et fiches sans statut seulement comptés
L += section("## 🙋 Bénévoles", "volunteers", "Tous les bénévoles")
vols = records("volunteers")
for value, label in labels("volunteer", "status").items():
    group = [v for v in vols if v.get("status") == value]
    if value == "INACTIVE":
        if group:
            L.append(f"- **{label}** : {len(group)}")
        continue
    if not group:
        continue
    L.append(f"### {label} ({len(group)})")
    for v in sorted(group, key=lambda v: v.get("lastDiscussionAt") or ""):
        last = d(v.get("lastDiscussionAt"))
        talk = f"vu le {fr(last)}" + (" ⚠️" if (today - last).days > RELANCE_AFTER else "") if last else "jamais vu"
        meta = ", ".join(x for x in [v.get("mentor"), talk] if x)
        task = (v.get("task") or "").split("\n")[0].strip()
        L.append(f"- {link('volunteer', v)}" + (f" — {task[:90]}" if task else "") + f" ({meta})")
if any(not v.get("status") for v in vols):
    L.append(f"- **Sans statut** (formulaire Tally) : {sum(not v.get('status') for v in vols)}")
L.append("")
# Projects and volunteers come first in the note, right after the header
projects = L[p_start:]
del L[p_start:]
L[HEADER:HEADER] = projects

# --- Paiements : une section par entité, avec ce qui est attendu (en retard signalé) et ce qui est reçu cette année
payments = records("payments")
dkind = labels("payment", "kind")


def total(ps):
    return eur({"amountMicros": sum((p.get("amount") or {}).get("amountMicros") or 0 for p in ps)}) or "0 €"


# Account state from the Qonto copy (qonto_sync.py): balance, and this year's money out / in, transfers between our two entities left out
cash = {c.get("entity"): c for c in records("cashPositions")}
bank = [t for t in records("bankTransactions") if (t.get("date") or "")[:4] == str(today.year)
        and re.sub(r"[^a-z]", "", (t.get("counterparty") or "").lower()) not in ("pyronear", "pyrosolutions")]


def flow(ent, side):
    return abs(sum((t.get("amount") or {}).get("amountMicros") or 0 for t in bank if t.get("entity") == ent and t.get("side") == side))


for ent, ent_label in ENTITIES.items():
    mine = [p for p in payments if p.get("entity") == ent]
    pending = sorted((p for p in mine if p.get("status") != "RECU"), key=lambda p: p.get("expectedAt") or "9999")
    got = sorted((p for p in mine if p.get("status") == "RECU" and d(p.get("receivedAt")) and d(p.get("receivedAt")).year == today.year),
                 key=lambda p: p["receivedAt"], reverse=True)
    L += section(f"## 💶 {ent_label}", "payments", "Tous les paiements en attente")
    c = cash.get(ent)
    if c:
        L.append(f"**Compte** : solde {eur(c.get('balance')) or '0 €'} au {fr(d(c.get('computedAt')))}"
                 f" · dépenses {today.year} {eur({'amountMicros': flow(ent, 'DEBIT')}) or '0 €'}"
                 f" · recettes {today.year} {eur({'amountMicros': flow(ent, 'CREDIT')}) or '0 €'}")
    L.append(f"### En attente ({total(pending)})" if pending else "### En attente")
    for p in pending:
        exp, req = d(p.get("expectedAt")), d(p.get("requestedAt"))
        late = p.get("status") == "EN_RETARD" or (exp and exp < today) or (req and (today - req).days > UNPAID_AFTER)
        when = ", ".join(x for x in [f"prévu le {fr(exp)}" if exp else "sans date prévue",
                                     f"demandé le {fr(req)}" if req else ""] if x)
        L.append(f"- {'⚠️ ' if late else ''}{link('payment', p)} — {eur(p.get('amount')) or 'montant ?'}"
                 f" ({dkind.get(p.get('kind'), '?')}, {when})")
    if not pending:
        L.append("- Rien en attente.")
    L.append(f"### Reçu en {today.year} ({total(got)})")
    for p in got:
        new = " 🆕" if d(p["receivedAt"]) >= today - timedelta(days=7) else ""
        L.append(f"- {fr(d(p['receivedAt']))} — {link('payment', p)} — {eur(p.get('amount'))}{new}")
    if not got:
        L.append("- Rien de reçu cette année.")
    L.append("")

# --- Renouvellements : contrats qui se terminent dans moins de RENEW_BEFORE jours
renew = sorted(((d(o.get("contractEndDate")), o) for o in all_deals
                if d(o.get("contractEndDate")) and d(o.get("contractEndDate")) <= today + timedelta(days=RENEW_BEFORE)), key=lambda t: t[0])
L += section("## 🔁 Contrats à renouveler (6 mois)", "deals", "Tous les projets (liste)")
for x, o in renew:
    L.append(f"- **{x.strftime('%d/%m/%Y')}** — {link('opportunity', o)}" + (" ⚠️ terminé" if x < today else f" (dans {(x - today).days} j)"))
if not renew:
    L.append("- Aucun contrat ne se termine dans les 6 prochains mois.")
L.append("")

# --- Relances automatiques : une tâche par SDIS en cours sans contact depuis RELANCE_AFTER jours
members = {m["id"]: f"{m['name']['firstName']} {m['name']['lastName']}".strip() for m in records("workspaceMembers")}
by_name = {v.lower(): k for k, v in members.items()}
tasks = records("tasks")
open_titles = {t.get("title") for t in tasks if t.get("status") != "DONE"}
created = []
for c in followed:
    last = d(c.get("lastContactAt"))
    if (c.get("isCrm") and c.get("orgType") == "SDIS" and c.get("crmStatus") not in (None, "NOGO", "MIS_EN_PLACE")
            and last and RELANCE_AFTER < (today - last).days <= DORMANT_AFTER):
        title = f"Relancer {c['name'].strip()}"
        if title in open_titles:
            continue
        owner = by_name.get((c.get("leader") or "").split(",")[0].strip().lower(), DEFAULT_OWNER(members))
        if "--dry-run" in sys.argv:
            created.append((title, members.get(owner, "?"), None))
            continue
        t = call("tasks", {"title": title, "status": "TODO", "dueAt": today.isoformat() + "T08:00:00.000Z", "assigneeId": owner,
                           "bodyV2": {"markdown": f"Pas de contact depuis le {fr(last)} ({(today - last).days} jours)."}})
        tid = next(iter(t["data"].values()))["id"]
        call("taskTargets", {"taskId": tid, "targetCompanyId": c["id"]})
        created.append((title, members.get(owner, "?"), tid))
# one renewal task per contract end date (title carries the date, so a renewed contract gets a new task next cycle)
all_titles = {t.get("title") for t in tasks}
leaders = {c["id"]: c.get("leader") or "" for c in companies}
for x, o in renew:
    title = f"Renouveler le contrat {o['name']} (fin {x.strftime('%d/%m/%Y')})"
    if title in all_titles:
        continue
    owner = by_name.get(leaders.get(o.get("companyId"), "").split(",")[0].strip().lower(), DEFAULT_OWNER(members))
    if "--dry-run" in sys.argv:
        created.append((title, members.get(owner, "?"), None))
        continue
    t = call("tasks", {"title": title, "status": "TODO", "dueAt": today.isoformat() + "T08:00:00.000Z", "assigneeId": owner,
                       "bodyV2": {"markdown": f"Le contrat se termine le {x.strftime('%d/%m/%Y')} : préparer le renouvellement."}})
    tid = next(iter(t["data"].values()))["id"]
    call("taskTargets", {"taskId": tid, "targetOpportunityId": o["id"]})
    created.append((title, members.get(owner, "?"), tid))
if created:
    L += section("## 🔔 Relances créées automatiquement", "tasks", "Toutes les tâches")
    L += [f"- {link('task', {'id': tid}, title) if tid else title} ({who})" for title, who, tid in created]
    L.append("")
    tasks = records("tasks")

# --- Tâches
who = lambda t: members.get(t.get("assigneeId"), "non assignée")
OPEN = (None, "TODO", "IN_PROGRESS")  # ON_HOLD / CANCELLED / DONE tasks are neither late nor due
late = [t for t in tasks if t.get("status") in OPEN and d(t.get("dueAt")) and d(t.get("dueAt")) < today]
soon = [t for t in tasks if t.get("status") in OPEN and d(t.get("dueAt")) and today <= d(t.get("dueAt")) <= today + timedelta(days=7)]
done = [t for t in tasks if t.get("status") == "DONE" and d(t.get("updatedAt")) and d(t.get("updatedAt")) >= today - timedelta(days=7)]
L += section("## ✅ Tâches", "tasks", "Toutes les tâches")
for label, group in [("⚠️ En retard", late), ("Cette semaine", soon)]:
    for t in sorted(group, key=lambda t: t["dueAt"]):
        L.append(f"- {label} — **{fr(d(t['dueAt']))}** : {link('task', t, t.get('title') or '(sans titre)')} ({who(t)})")
if done:
    L.append(f"- Faites cette semaine ({len(done)}) : " + ", ".join(f"{link('task', t, t.get('title') or '(sans titre)')} ({who(t)})" for t in done))
if not (late or soon or done):
    L.append("- Aucune tâche en retard, à venir ou faite cette semaine.")

L.append("")

# --- Contacts : remet les noms "NOM Prénom" de la synchro mail à l'endroit, rattache par domaine, liste les doublons probables
def n(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower().strip()


def nkey(s):
    return re.sub(r"[^a-z0-9]", "", n(s))


def domain(c):
    return re.sub(r"^https?://", "", n((c.get("domainName") or {}).get("primaryLinkUrl"))).split("/")[0].removeprefix("www.")


ROLE = re.compile(r"foundation|direction|exposants|challenge|readiness|marches|mecenat|centralvert|contact|^s26$|^sp$|sales|copernic|gestion")


def fixed_name(first, last, mail):
    """'NOM', 'Prénom ...' -> ('Prénom', 'NOM'); None when the name looks right or is a shared mailbox."""
    if not (first.isupper() and len(nkey(first)) >= 3 and nkey(last)) or ROLE.search(mail.split("@")[0]):
        return None
    local = nkey(mail.split("@")[0])
    if local and (local.startswith(nkey(first) + nkey(last)[:1]) or local.startswith(nkey(first)[0] + nkey(last))):
        return (first.title(), last)  # "RENZO ZANCA" / "JEAN Dupont" with renzo.zanca@: already first-last
    given = re.split(r"\s+-\s+|\s+", last.strip())[0]  # drop service suffixes: "FREDERIC - SIC"
    return (given.title() if given.isupper() else given, first)


assert fixed_name("COMELERA", "Simon", "simon.comelera@axa.com") == ("Simon", "COMELERA")
assert fixed_name("PETERMANN", "FREDERIC - SIC", "frederic.petermann@sdis07.fr") == ("Frederic", "PETERMANN")
assert fixed_name("RENZO", "ZANCA", "renzo.zanca@ug.uchile.cl") == ("Renzo", "ZANCA")
assert fixed_name("JEAN", "Dupont", "jean.dupont@example.org") == ("Jean", "Dupont")
assert fixed_name("DUPONT", "Jean", "dupont@example.org") == ("Jean", "DUPONT")
assert fixed_name("JF", "Dechamp", "") is None and fixed_name("Jean", "Dupont", "jean.dupont@x.fr") is None

people = records("people")
by_dom = {}
for c in companies:
    if domain(c):
        by_dom.setdefault(domain(c), []).append(c)
for p in people:
    first, last = p["name"]["firstName"] or "", p["name"]["lastName"] or ""
    mail = n((p.get("emails") or {}).get("primaryEmail"))
    patch = {}
    if fn := fixed_name(first, last, mail):
        patch["name"] = {"firstName": fn[0], "lastName": fn[1]}
    if not p.get("companyId") and "@" in mail and len(by_dom.get(mail.split("@")[1], [])) == 1:
        patch["companyId"] = by_dom[mail.split("@")[1]][0]["id"]
    if patch and "--dry-run" not in sys.argv:
        call(f"people/{p['id']}", patch, "PATCH")
title = f"Weekly du {today.strftime('%d/%m/%Y')}"
md = "\n".join(L)
print(title, "\n\n" + md)
if "--dry-run" not in sys.argv:
    call("notes", {"title": title, "bodyV2": {"markdown": md}})
    print("\n→ note créée dans Twenty")
