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
HORIZON = 14  # days ahead for deadlines / milestones
RELANCE_AFTER = 60  # days without contact before a "Relancer <SDIS>" task is created
DORMANT_AFTER = 365  # days without contact after which an organisation is left out of the follow-ups (list and tasks)
RENEW_BEFORE = 183  # days before a deal's contract end to start the renewal alert and task
UNPAID_AFTER = 30  # days after the invoice before an unpaid deal is flagged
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
L = [f"Généré le {today.strftime('%d/%m/%Y')} — horizon {HORIZON} jours. Vue en direct : [À faire bientôt]({DASHBOARD})", ""]

# --- Subventions
grants = [g for g in records("grants") if g.get("stage") not in ("REFUSEE", "TERMINEE", "ABANDONNEE")]
stage = labels("grant", "stage")
items = []
for g in grants:
    for key, what in [("deadline", "Deadline"), ("nextMilestone", "Échéance"), ("answerAt", "Réponse attendue")]:
        x = d(g.get(key))
        if x and x <= end and (x >= today - timedelta(days=7) or key == "nextMilestone"):
            items.append((x, what, g))
L.append("## 💰 Subventions — dates à venir")
if items:
    for x, what, g in sorted(items, key=lambda t: t[0]):
        late = " ⚠️ dépassée" if x < today else ""
        meta = ", ".join(v for v in [stage.get(g.get("stage"), "sans statut"), g.get("internalLead"), eur(g.get("amountRequested"))] if v)
        L.append(f"- **{fr(x)}** — {what}{late} : {link('grant', g)} ({meta})")
else:
    L.append("- Rien dans les 14 prochains jours.")
todo = [g for g in grants if g.get("stage") in (None, "A_ETUDIER", "EN_LECTURE", "A_CANDIDATER") and not d(g.get("deadline"))]
if todo:
    L.append(f"- {len(todo)} subvention(s) à étudier ou sans statut, sans deadline : " + ", ".join(link("grant", g, g["name"][:40]) for g in todo))
L.append("")

# --- Relances CRM
crm = labels("company", "crmStatus")
stale, never, dormant = [], [], []
companies = records("companies")
for c in companies:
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
for c in companies:
    limit = STALE_AFTER.get(c.get("crmStatus"))
    if not c.get("isCrm") or limit is None or (c.get("nextAction") or AUTO) != AUTO:
        continue
    last = d(c.get("lastContactAt"))
    due = (last + timedelta(days=limit) if last else today).isoformat()
    if (c.get("nextActionAt") or "")[:10] != due and "--dry-run" not in sys.argv:
        call(f"companies/{c['id']}", {"nextAction": AUTO, "nextActionAt": due}, "PATCH")
L.append("## 📞 À relancer")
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
L.append("## 📡 Projets")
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

# --- Paiements : deals facturés pas encore payés, deals en service pas encore facturés
L.append("## 💶 Paiements")
pay = []
for o in all_deals:
    inv = d(o.get("invoicedAt"))
    if o.get("paymentStatus") == "FACTURE":
        days = (today - inv).days if inv else None
        late = " ⚠️ impayé" if days is not None and days > UNPAID_AFTER else ""
        pay.append(f"- {link('opportunity', o)} — facturé le {fr(inv)}" + (f", il y a {days} j" if days is not None else "") + f"{late} {eur(o.get('amount'))}".rstrip())
    elif o.get("stage") == "EN_SERVICE" and o.get("paymentStatus") != "PAYE":
        pay.append(f"- {link('opportunity', o)} — en service, pas encore facturé {eur(o.get('amount'))}".rstrip())
L += pay or ["- Rien en attente de paiement."]
L.append("")

# --- Renouvellements : contrats qui se terminent dans moins de RENEW_BEFORE jours
renew = sorted(((d(o.get("contractEndDate")), o) for o in all_deals
                if d(o.get("contractEndDate")) and d(o.get("contractEndDate")) <= today + timedelta(days=RENEW_BEFORE)), key=lambda t: t[0])
L.append("## 🔁 Contrats à renouveler (6 mois)")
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
for c in companies:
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
    L.append("## 🔔 Relances créées automatiquement")
    L += [f"- {link('task', {'id': tid}, title) if tid else title} ({who})" for title, who, tid in created]
    L.append("")
    tasks = records("tasks")

# --- Tâches
who = lambda t: members.get(t.get("assigneeId"), "non assignée")
late = [t for t in tasks if t.get("status") != "DONE" and d(t.get("dueAt")) and d(t.get("dueAt")) < today]
soon = [t for t in tasks if t.get("status") != "DONE" and d(t.get("dueAt")) and today <= d(t.get("dueAt")) <= today + timedelta(days=7)]
done = [t for t in tasks if t.get("status") == "DONE" and d(t.get("updatedAt")) and d(t.get("updatedAt")) >= today - timedelta(days=7)]
L.append("## ✅ Tâches")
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
renamed = linked = 0
for p in people:
    first, last = p["name"]["firstName"] or "", p["name"]["lastName"] or ""
    mail = n((p.get("emails") or {}).get("primaryEmail"))
    patch = {}
    if fn := fixed_name(first, last, mail):
        patch["name"] = {"firstName": fn[0], "lastName": fn[1]}
        renamed += 1
    if not p.get("companyId") and "@" in mail and len(by_dom.get(mail.split("@")[1], [])) == 1:
        patch["companyId"] = by_dom[mail.split("@")[1]][0]["id"]
        linked += 1
    if patch and "--dry-run" not in sys.argv:
        call(f"people/{p['id']}", patch, "PATCH")
        p["name"] = patch.get("name", p["name"])
# probable duplicates, never merged automatically: same domain, same name, or "Sdis95" next to "SDIS 95 - Val d'Oise"
dup_cos = {}
for c in companies:
    stem = nkey(domain(c).split(".")[0]) if domain(c) else ""
    for b in companies:
        if b["id"] < c["id"] and (domain(b) and domain(b) == domain(c) or nkey(b["name"]) == nkey(c["name"])
                                  or (len(stem) >= 5 and re.search(r"\d", stem) and nkey(b["name"]).startswith(stem))):
            dup_cos[(b["id"], c["id"])] = f"{link('company', b)} / {link('company', c)}"
dup_ppl = {}
for p in people:
    f, l, mail = nkey(p["name"]["firstName"]), nkey(p["name"]["lastName"]), n((p.get("emails") or {}).get("primaryEmail"))
    if len(f) >= 2 and len(l) >= 2 and not ROLE.search(mail.split("@")[0]):
        dup_ppl.setdefault(f + "|" + l, []).append(p)
dup_ppl = [f"{ps[0]['name']['firstName']} {ps[0]['name']['lastName']} ({len(ps)})" for ps in dup_ppl.values() if len(ps) > 1]
L.append("## 🧹 Contacts")
L.append(f"- Corrigés automatiquement : {renamed} nom(s) remis dans l'ordre, {linked} contact(s) rattaché(s) à leur entreprise.")
if dup_cos or dup_ppl:
    L.append("- À vérifier puis fusionner à la main (sélectionner les fiches → Merge) :")
    L += [f"  - Entreprises : {v}" for v in dup_cos.values()] + [f"  - Personnes : {v}" for v in dup_ppl]
L.append("")

title = f"Weekly du {today.strftime('%d/%m/%Y')}"
md = "\n".join(L)
print(title, "\n\n" + md)
if "--dry-run" not in sys.argv:
    call("notes", {"title": title, "bodyV2": {"markdown": md}})
    print("\n→ note créée dans Twenty")
