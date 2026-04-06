from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import anthropic
import os
import json
import mysql.connector
from datetime import datetime
from dotenv import load_dotenv
import uuid
from ai_engine import audit_lot_complet, recherche_norme
load_dotenv()

app = FastAPI(title="PromaTrace API", version="1.0.0")

# CORS
app.add_middleware(CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"])

# Claude client
claude = anthropic.Anthropic(
    api_key=os.getenv("ANTHROPIC_API_KEY"))

# ── BASE DE DONNÉES MySQL ─────────────────────────────
def get_db():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", 3306)),
        database=os.getenv("DB_NAME", "promatrace"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        charset="utf8mb4"
    )

def new_id():
    return str(uuid.uuid4())

def init_db():
    conn = get_db()
    cursor = conn.cursor()

    tables = [
        """CREATE TABLE IF NOT EXISTS ordres_fabrication (
            id VARCHAR(36) PRIMARY KEY,
            num VARCHAR(50) UNIQUE NOT NULL,
            designation TEXT,
            reference VARCHAR(100),
            lot VARCHAR(100),
            quantite INT,
            date_lancement DATE,
            date_due DATE,
            salle VARCHAR(200),
            client VARCHAR(200),
            destination VARCHAR(100),
            avancement INT DEFAULT 0,
            statut VARCHAR(50) DEFAULT 'En cours',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        ) CHARACTER SET utf8mb4""",

        """CREATE TABLE IF NOT EXISTS controles_mp (
            id VARCHAR(36) PRIMARY KEY,
            date_controle DATE,
            designation TEXT,
            fournisseur VARCHAR(200),
            numero_lot VARCHAR(100),
            quantite VARCHAR(100),
            date_peremption DATE,
            of_num VARCHAR(50),
            proprete VARCHAR(5),
            emballage VARCHAR(5),
            etiquetage VARCHAR(5),
            decision TEXT,
            remarques TEXT,
            controleur VARCHAR(200),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        ) CHARACTER SET utf8mb4""",

        """CREATE TABLE IF NOT EXISTS controles_production (
            id VARCHAR(36) PRIMARY KEY,
            date_controle DATE,
            heure TIME,
            of_num VARCHAR(50),
            salle VARCHAR(200),
            dimensions VARCHAR(5),
            presence_elements VARCHAR(5),
            proprete VARCHAR(5),
            emballage VARCHAR(5),
            etiquetage VARCHAR(5),
            chef_equipe VARCHAR(200),
            remarques TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        ) CHARACTER SET utf8mb4""",

        """CREATE TABLE IF NOT EXISTS controles_etiquettes (
            id VARCHAR(36) PRIMARY KEY,
            date_controle DATE,
            heure TIME,
            of_num VARCHAR(50),
            etiquette VARCHAR(5),
            qte_sachet INT,
            qte_carton INT,
            emballage VARCHAR(5),
            vide_ligne VARCHAR(10),
            controleur VARCHAR(200),
            remarques TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        ) CHARACTER SET utf8mb4""",

        """CREATE TABLE IF NOT EXISTS produits_finis (
            id VARCHAR(36) PRIMARY KEY,
            date_controle DATE,
            of_num VARCHAR(50),
            lot_pf VARCHAR(100),
            qte_produite INT,
            qte_conforme INT,
            qte_nc INT,
            destination VARCHAR(100),
            visa_rq VARCHAR(200),
            statut VARCHAR(50),
            remarques TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        ) CHARACTER SET utf8mb4""",

        """CREATE TABLE IF NOT EXISTS sterilisation (
            id VARCHAR(36) PRIMARY KEY,
            numero_cycle VARCHAR(100) UNIQUE,
            lot_pf VARCHAR(100),
            designation TEXT,
            quantite INT,
            date_entree DATETIME,
            date_fin DATETIME,
            temperature DECIMAL(5,2),
            pression DECIMAL(5,2),
            concentration_eto DECIMAL(7,2),
            statut VARCHAR(50) DEFAULT 'Quarantaine',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        ) CHARACTER SET utf8mb4""",

        """CREATE TABLE IF NOT EXISTS non_conformites (
            id VARCHAR(36) PRIMARY KEY,
            numero_nc VARCHAR(50) UNIQUE,
            date_detection DATE,
            of_lot VARCHAR(200),
            etape VARCHAR(100),
            gravite VARCHAR(50),
            responsable VARCHAR(200),
            statut VARCHAR(50) DEFAULT 'Ouverte',
            description TEXT,
            action_corrective TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        ) CHARACTER SET utf8mb4""",

        """CREATE TABLE IF NOT EXISTS bulletins_labo (
            id VARCHAR(36) PRIMARY KEY,
            numero_bulletin VARCHAR(50) UNIQUE,
            date_liberation DATE,
            date_incubation DATE,
            designation TEXT,
            numero_lot VARCHAR(100),
            numero_steril VARCHAR(50),
            resultats_j1 TEXT,
            resultats_j2 TEXT,
            interpretation TEXT,
            visa_cq VARCHAR(200),
            decision TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        ) CHARACTER SET utf8mb4""",

        """CREATE TABLE IF NOT EXISTS audits (
            id VARCHAR(36) PRIMARY KEY,
            date_audit DATETIME DEFAULT CURRENT_TIMESTAMP,
            score_global INT,
            rapport LONGTEXT,
            metrics JSON
        ) CHARACTER SET utf8mb4""",

        """CREATE TABLE IF NOT EXISTS utilisateurs (
            id VARCHAR(36) PRIMARY KEY,
            nom VARCHAR(200),
            email VARCHAR(200) UNIQUE,
            role VARCHAR(50),
            mot_de_passe VARCHAR(200),
            actif TINYINT DEFAULT 1,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        ) CHARACTER SET utf8mb4"""
    ]

    for table in tables:
        cursor.execute(table)

    # Insérer utilisateurs par défaut
    cursor.execute("""
        INSERT IGNORE INTO utilisateurs
        (id, nom, email, role, mot_de_passe)
        VALUES
        (%s, 'Opérateur', 'operateur@promamec.ma',
         'operateur', '1234'),
        (%s, 'Resp. Qualité', 'qualite@promamec.ma',
         'qualite', 'qc2024'),
        (%s, 'Resp. Production', 'production@promamec.ma',
         'production', 'prod2024'),
        (%s, 'Chargée Labo', 'labo@promamec.ma',
         'labo', 'labo2024'),
        (%s, 'Directrice Générale', 'directrice@promamec.ma',
         'directrice', 'admin2024')
    """, (new_id(), new_id(), new_id(), new_id(), new_id()))

    conn.commit()
    cursor.close()
    conn.close()

# Initialiser BD au démarrage
init_db()

# ── HELPER ────────────────────────────────────────────
def fetch_all(query, params=()):
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    cursor.execute(query, params)
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return rows

def execute(query, params=()):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(query, params)
    conn.commit()
    cursor.close()
    conn.close()

# ── SANTÉ API ─────────────────────────────────────────
@app.get("/")
def root():
    return {"status": "PromaTrace API opérationnelle",
            "version": "1.0.0",
            "db": "MySQL"}

# ── AUTHENTIFICATION ──────────────────────────────────
@app.post("/api/auth/login")
def login(data: dict):
    rows = fetch_all("""
        SELECT * FROM utilisateurs
        WHERE email=%s AND mot_de_passe=%s AND actif=1
    """, (data["email"], data["password"]))
    if not rows:
        raise HTTPException(status_code=401,
            detail="Email ou mot de passe incorrect")
    user = rows[0]
    return {
        "token": new_id(),
        "user": {
            "id": user["id"],
            "nom": user["nom"],
            "email": user["email"],
            "role": user["role"]
        }
    }

# ── ORDRES DE FABRICATION ────────────────────────────
@app.get("/api/of")
def get_of():
    return fetch_all(
        "SELECT * FROM ordres_fabrication ORDER BY created_at DESC")

@app.post("/api/of")
def create_of(data: dict):
    id = new_id()
    execute("""
        INSERT INTO ordres_fabrication
        (id,num,designation,reference,lot,quantite,
         date_lancement,date_due,salle,client,
         destination,avancement,statut)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (id, data.get("num"), data.get("designation"),
          data.get("reference"), data.get("lot"),
          data.get("quantite"), data.get("date_lancement"),
          data.get("date_due"), data.get("salle"),
          data.get("client"), data.get("destination"),
          data.get("avancement", 0), data.get("statut", "En cours")))
    data["id"] = id
    return data

@app.put("/api/of/{id}")
def update_of(id: str, data: dict):
    execute("""
        UPDATE ordres_fabrication SET
        num=%s, designation=%s, lot=%s,
        quantite=%s, statut=%s, avancement=%s,
        salle=%s, destination=%s
        WHERE id=%s
    """, (data.get("num"), data.get("designation"),
          data.get("lot"), data.get("quantite"),
          data.get("statut"), data.get("avancement"),
          data.get("salle"), data.get("destination"), id))
    return data

@app.delete("/api/of/{id}")
def delete_of(id: str):
    execute("DELETE FROM ordres_fabrication WHERE id=%s", (id,))
    return {"message": "Supprimé"}

# ── CONTRÔLES MP ──────────────────────────────────────
@app.get("/api/mp")
def get_mp():
    return fetch_all(
        "SELECT * FROM controles_mp ORDER BY created_at DESC")

@app.post("/api/mp")
def create_mp(data: dict):
    id = new_id()
    execute("""
        INSERT INTO controles_mp
        (id,date_controle,designation,fournisseur,
         numero_lot,quantite,date_peremption,of_num,
         proprete,emballage,etiquetage,decision,
         remarques,controleur)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (id, data.get("date_controle"),
          data.get("designation"), data.get("fournisseur"),
          data.get("numero_lot"), data.get("quantite"),
          data.get("date_peremption"), data.get("of_num"),
          data.get("proprete"), data.get("emballage"),
          data.get("etiquetage"), data.get("decision"),
          data.get("remarques"), data.get("controleur")))
    data["id"] = id
    return data

@app.put("/api/mp/{id}")
def update_mp(id: str, data: dict):
    execute("""
        UPDATE controles_mp SET
        designation=%s, decision=%s,
        proprete=%s, emballage=%s,
        etiquetage=%s, remarques=%s
        WHERE id=%s
    """, (data.get("designation"), data.get("decision"),
          data.get("proprete"), data.get("emballage"),
          data.get("etiquetage"), data.get("remarques"), id))
    return data

@app.delete("/api/mp/{id}")
def delete_mp(id: str):
    execute("DELETE FROM controles_mp WHERE id=%s", (id,))
    return {"message": "Supprimé"}

# ── NON-CONFORMITÉS ───────────────────────────────────
@app.get("/api/nc")
def get_nc():
    return fetch_all(
        "SELECT * FROM non_conformites ORDER BY created_at DESC")

@app.post("/api/nc")
def create_nc(data: dict):
    id = new_id()
    execute("""
        INSERT INTO non_conformites
        (id,numero_nc,date_detection,of_lot,etape,
         gravite,responsable,statut,description,
         action_corrective)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (id, data.get("numero_nc"),
          data.get("date_detection"), data.get("of_lot"),
          data.get("etape"), data.get("gravite"),
          data.get("responsable"), data.get("statut","Ouverte"),
          data.get("description"),
          data.get("action_corrective")))
    data["id"] = id
    return data

@app.put("/api/nc/{id}")
def update_nc(id: str, data: dict):
    execute("""
        UPDATE non_conformites SET
        statut=%s, gravite=%s,
        action_corrective=%s, description=%s
        WHERE id=%s
    """, (data.get("statut"), data.get("gravite"),
          data.get("action_corrective"),
          data.get("description"), id))
    return data

@app.delete("/api/nc/{id}")
def delete_nc(id: str):
    execute("DELETE FROM non_conformites WHERE id=%s", (id,))
    return {"message": "Supprimé"}

# ── STÉRILISATION ─────────────────────────────────────
@app.get("/api/steril")
def get_steril():
    return fetch_all(
        "SELECT * FROM sterilisation ORDER BY created_at DESC")

@app.post("/api/steril")
def create_steril(data: dict):
    id = new_id()
    execute("""
        INSERT INTO sterilisation
        (id,numero_cycle,lot_pf,designation,quantite,
         date_entree,date_fin,temperature,pression,
         concentration_eto,statut)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (id, data.get("numero_cycle"), data.get("lot_pf"),
          data.get("designation"), data.get("quantite"),
          data.get("date_entree"), data.get("date_fin"),
          data.get("temperature"), data.get("pression"),
          data.get("concentration_eto"),
          data.get("statut","Quarantaine")))
    data["id"] = id
    return data

@app.put("/api/steril/{id}")
def update_steril(id: str, data: dict):
    execute("""
        UPDATE sterilisation SET statut=%s WHERE id=%s
    """, (data.get("statut"), id))
    return data

@app.delete("/api/steril/{id}")
def delete_steril(id: str):
    execute("DELETE FROM sterilisation WHERE id=%s", (id,))
    return {"message": "Supprimé"}

# ── LABO ──────────────────────────────────────────────
@app.get("/api/labo")
def get_labo():
    return fetch_all(
        "SELECT * FROM bulletins_labo ORDER BY created_at DESC")

@app.post("/api/labo")
def create_labo(data: dict):
    id = new_id()
    execute("""
        INSERT INTO bulletins_labo
        (id,numero_bulletin,date_liberation,
         date_incubation,designation,numero_lot,
         numero_steril,resultats_j1,resultats_j2,
         interpretation,visa_cq,decision)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (id, data.get("numero_bulletin"),
          data.get("date_liberation"),
          data.get("date_incubation"),
          data.get("designation"), data.get("numero_lot"),
          data.get("numero_steril"), data.get("resultats_j1"),
          data.get("resultats_j2"), data.get("interpretation"),
          data.get("visa_cq"), data.get("decision")))
    data["id"] = id
    return data

@app.delete("/api/labo/{id}")
def delete_labo(id: str):
    execute("DELETE FROM bulletins_labo WHERE id=%s", (id,))
    return {"message": "Supprimé"}

# ── PRODUIT FINI ──────────────────────────────────────
@app.get("/api/pf")
def get_pf():
    return fetch_all(
        "SELECT * FROM produits_finis ORDER BY created_at DESC")

@app.post("/api/pf")
def create_pf(data: dict):
    id = new_id()
    execute("""
        INSERT INTO produits_finis
        (id,date_controle,of_num,lot_pf,qte_produite,
         qte_conforme,qte_nc,destination,visa_rq,
         statut,remarques)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (id, data.get("date_controle"), data.get("of_num"),
          data.get("lot_pf"), data.get("qte_produite"),
          data.get("qte_conforme"), data.get("qte_nc"),
          data.get("destination"), data.get("visa_rq"),
          data.get("statut"), data.get("remarques")))
    data["id"] = id
    return data

@app.delete("/api/pf/{id}")
def delete_pf(id: str):
    execute("DELETE FROM produits_finis WHERE id=%s", (id,))
    return {"message": "Supprimé"}

# ── DOSSIER DE LOT ────────────────────────────────────
@app.get("/api/dossier/{lot}")
def get_dossier(lot: str):
    of = fetch_all(
        "SELECT * FROM ordres_fabrication WHERE lot=%s", (lot,))
    of_num = of[0]["num"] if of else None

    mp   = fetch_all("SELECT * FROM controles_mp WHERE of_num=%s",
                     (of_num,)) if of_num else []
    prod = fetch_all(
        "SELECT * FROM controles_production WHERE of_num=%s",
        (of_num,)) if of_num else []
    pf   = fetch_all(
        "SELECT * FROM produits_finis WHERE lot_pf=%s", (lot,))
    steril = fetch_all(
        "SELECT * FROM sterilisation WHERE lot_pf=%s", (lot,))
    labo = fetch_all(
        "SELECT * FROM bulletins_labo WHERE numero_lot=%s", (lot,))
    nc   = fetch_all(
        "SELECT * FROM non_conformites WHERE of_lot LIKE %s",
        (f"%{lot}%",))

    score = 0
    if of:     score += 15
    if mp:     score += 15
    if prod:   score += 15
    if pf:     score += 20
    if steril: score += 20
    if labo:   score += 15
    nc_sans = [x for x in nc if not x.get("action_corrective")]
    if nc_sans: score = max(0, score - 10)

    return {
        "lot": lot,
        "score_completude": score,
        "statut": "LIBERABLE" if score >= 85 else "INCOMPLET",
        "of": of,
        "matieres_premieres": mp,
        "controles_production": prod,
        "produit_fini": pf,
        "sterilisation": steril,
        "labo_biologique": labo,
        "non_conformites": nc
    }

# ── IA CHATBOT ────────────────────────────────────────
@app.post("/api/ai/chat")
def ai_chat(data: dict):
    of_c  = fetch_all(
        "SELECT COUNT(*) as c FROM ordres_fabrication")[0]["c"]
    nc_c  = fetch_all(
        "SELECT COUNT(*) as c FROM non_conformites WHERE statut='Ouverte'"
        )[0]["c"]
    st_c  = fetch_all(
        "SELECT COUNT(*) as c FROM sterilisation WHERE statut='Quarantaine'"
        )[0]["c"]

    context = f"OF: {of_c} | NC ouvertes: {nc_c} | Quarantaines: {st_c}"

    response = claude.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=1000,
        system=f"""Tu es expert qualité ISO 13485
chez Promamec Healthcare Experts.
Données : {context}
Réponds en français, précis,
cite les articles ISO 13485.""",
        messages=[{"role":"user","content":data["question"]}])
    return {"response": response.content[0].text}

# ── IA AUDIT ──────────────────────────────────────────
@app.post("/api/ai/audit")
def ai_audit():
    of   = fetch_all("SELECT * FROM ordres_fabrication")
    mp   = fetch_all("SELECT * FROM controles_mp")
    prod = fetch_all("SELECT * FROM controles_production")
    nc   = fetch_all("SELECT * FROM non_conformites")
    pf   = fetch_all("SELECT * FROM produits_finis")
    labo = fetch_all("SELECT * FROM bulletins_labo")

    metrics = {
        "§4_enregistrements": len(mp)+len(prod)+len(nc)+len(labo),
        "§7.4_controles_mp": f"{len(mp)}/{len(of)}",
        "§7.5_controles_prod": len(prod),
        "§8.2_pf_liberes": len([x for x in pf
            if x["statut"]=="Libéré"]),
        "§8.3_nc_avec_action": len([x for x in nc
            if x.get("action_corrective")]),
        "§8.3_nc_sans_action": len([x for x in nc
            if not x.get("action_corrective")]),
        "§8.5_nc_fermees": len([x for x in nc
            if x["statut"]=="Fermée"]),
    }

    response = claude.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=2000,
        messages=[{"role":"user","content":f"""
Audit ISO 13485 — Promamec Healthcare Experts
Données : {json.dumps(metrics, ensure_ascii=False)}

Génère rapport avec :
1. SCORE PAR CHAPITRE §4/§5/§6/§7/§8 sur 100
2. SCORE GLOBAL sur 100
3. POINTS FORTS
4. NON-CONFORMITÉS DÉTECTÉES
5. PLAN D'ACTION 90 JOURS
6. VERDICT CERTIFICATION
"""}])

    execute("""
        INSERT INTO audits (id, score_global, rapport, metrics)
        VALUES (%s, %s, %s, %s)
    """, (new_id(), 0,
          response.content[0].text,
          json.dumps(metrics)))

    return {"rapport": response.content[0].text,
            "metrics": metrics}

# ── IA GUIDE SMQ ──────────────────────────────────────
@app.post("/api/ai/guide")
def ai_guide(data: dict):
    response = claude.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=1200,
        messages=[{"role":"user","content":f"""
Promamec : fabricant DM stériles
Procédures : FR42/FR40/FR39/BA06-PSR03
Stérilisateur MDSI ETO

Implémenter concrètement
{data["chapitre"]} ISO 13485 chez Promamec.
"""}])
    return {"guide": response.content[0].text}

# ── IA RAPPORT DG ─────────────────────────────────────
@app.post("/api/ai/rapport-dg")
def ai_rapport_dg():
    of  = fetch_all("SELECT statut FROM ordres_fabrication")
    nc  = fetch_all("SELECT statut,gravite FROM non_conformites")
    pf  = fetch_all("SELECT statut FROM produits_finis")
    st  = fetch_all("SELECT statut FROM sterilisation")

    kpis = {
        "of_total": len(of),
        "of_livres": len([x for x in of if x["statut"]=="Livré"]),
        "nc_ouvertes": len([x for x in nc
            if x["statut"]=="Ouverte"]),
        "nc_critiques": len([x for x in nc
            if x["gravite"]=="Critique"]),
        "lots_liberes": len([x for x in pf
            if x["statut"]=="Libéré"]),
        "quarantaines": len([x for x in st
            if x["statut"]=="Quarantaine"]),
    }

    response = claude.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=1500,
        messages=[{"role":"user","content":f"""
Conseiller qualité — Directrice Générale Promamec.
KPIs : {json.dumps(kpis, ensure_ascii=False)}

Rapport exécutif mensuel :
1. BILAN DU MOIS
2. INDICATEURS CLÉS commentés
3. POINTS DE VIGILANCE
4. DÉCISIONS RECOMMANDÉES
5. PERSPECTIVES
"""}])

    return {"rapport": response.content[0].text}

# ══════════════════════════════════════════════════
# ENDPOINTS MODULE IA — Audit multi-normes
# ══════════════════════════════════════════════════

@app.get("/api/ia/normes")
def ia_get_normes():
    """Retourne tous les articles normes"""
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM articles_normes ORDER BY norme, article")
    normes = cursor.fetchall()
    cursor.close()
    conn.close()
    return normes

@app.get("/api/ia/audit/{lot}")
def ia_audit_lot(lot: str):
    """Audit complet d'un lot selon toutes les normes"""
    conn = get_db()
    try:
        resultat = audit_lot_complet(lot, conn)
        return resultat
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        conn.close()

@app.get("/api/ia/recherche")
def ia_recherche_norme(question: str):
    """Recherche TF-IDF dans les articles ISO"""
    conn = get_db()
    try:
        resultat = recherche_norme(question, conn)
        return resultat
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        conn.close()