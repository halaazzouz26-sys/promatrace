# backend/ai_engine.py
# Moteur IA — TF-IDF + Audit multi-normes
# Développé par Hala Azzouz — PFE Ingénierie Biomédicale

import math
import re
from datetime import datetime, timedelta


# ══════════════════════════════════════════════════
# MOTEUR TF-IDF — Recherche sémantique dans les normes
# ══════════════════════════════════════════════════

def nettoyer_texte(texte):
    """Nettoie et normalise le texte"""
    texte = texte.lower()
    texte = re.sub(r'[^a-zA-ZÀ-ÿ0-9\s]', ' ', texte)
    texte = re.sub(r'\s+', ' ', texte).strip()
    return texte

def tokeniser(texte):
    """Découpe le texte en mots"""
    return nettoyer_texte(texte).split()

def calculer_tf(mot, document):
    """
    TF = fréquence du mot dans le document
    Nombre d'occurrences / Nombre total de mots
    """
    mots = tokeniser(document)
    if len(mots) == 0:
        return 0
    nb_occurrences = mots.count(mot.lower())
    return nb_occurrences / len(mots)

def calculer_idf(mot, tous_documents):
    """
    IDF = log(N / (1 + nombre de documents contenant le mot))
    Plus le mot est rare dans les documents → IDF élevé
    """
    N = len(tous_documents)
    nb_docs_avec_mot = sum(
        1 for doc in tous_documents
        if mot.lower() in tokeniser(doc)
    )
    return math.log(N / (1 + nb_docs_avec_mot))

def calculer_tfidf(mot, document, tous_documents):
    """
    TF-IDF = TF × IDF
    Score de pertinence d'un mot dans un document
    """
    return calculer_tf(mot, document) * calculer_idf(mot, tous_documents)

def calculer_score_document(question, document, tous_documents):
    """
    Calcule le score TF-IDF total d'un document
    par rapport à une question
    """
    mots_question = tokeniser(question)
    score_total = 0
    for mot in mots_question:
        score_total += calculer_tfidf(mot, document, tous_documents)
    return score_total

def trouver_articles_pertinents(question, conn, top_n=3):
    """
    Trouve les articles ISO les plus pertinents
    pour une question donnée en utilisant TF-IDF
    """
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM articles_normes")
    articles = cursor.fetchall()
    cursor.close()

    if not articles:
        return []

    # Construire corpus de documents
    corpus = [
        a['texte_complet'] + ' ' + a['mots_cles'] + ' ' + a['titre']
        for a in articles
    ]

    # Calculer score TF-IDF pour chaque article
    scores = []
    for i, article in enumerate(articles):
        document = corpus[i]
        score = calculer_score_document(question, document, corpus)
        scores.append({
            'article': article,
            'score': score
        })

    # Trier par score décroissant
    scores.sort(key=lambda x: x['score'], reverse=True)

    # Retourner les top_n articles les plus pertinents
    return [s for s in scores[:top_n] if s['score'] > 0]


# ══════════════════════════════════════════════════
# MOTEUR DE VÉRIFICATION — Données MySQL vs Normes
# ══════════════════════════════════════════════════

def get_donnees_lot(lot_num, conn):
    """Récupère toutes les données d'un lot"""
    cursor = conn.cursor(dictionary=True)

    cursor.execute(
        "SELECT * FROM ordres_fabrication WHERE lot=%s", (lot_num,))
    of = cursor.fetchone()
    of_num = of['num'] if of else None

    mp, prod, etiq = [], [], []
    if of_num:
        cursor.execute(
            "SELECT * FROM controles_mp WHERE of_num=%s", (of_num,))
        mp = cursor.fetchall()
        cursor.execute(
            "SELECT * FROM controles_production WHERE of_num=%s", (of_num,))
        prod = cursor.fetchall()
        cursor.execute(
            "SELECT * FROM controles_etiquettes WHERE of_num=%s", (of_num,))
        etiq = cursor.fetchall()

    cursor.execute(
        "SELECT * FROM produits_finis WHERE lot_pf=%s", (lot_num,))
    pf = cursor.fetchone()

    cursor.execute(
        "SELECT * FROM sterilisation WHERE lot_pf=%s", (lot_num,))
    steril = cursor.fetchone()

    cursor.execute(
        "SELECT * FROM bulletins_labo WHERE numero_lot=%s", (lot_num,))
    labo = cursor.fetchone()

    cursor.execute(
        "SELECT * FROM non_conformites WHERE of_lot LIKE %s",
        (f"%{lot_num}%",))
    nc = cursor.fetchall()

    cursor.close()

    return {
        'lot': lot_num,
        'of': of,
        'mp': mp,
        'prod': prod,
        'etiq': etiq,
        'pf': pf,
        'steril': steril,
        'labo': labo,
        'nc': nc
    }

def verifier_article(type_v, data):
    """
    Vérifie la conformité selon le type de vérification
    Retourne : conforme (bool), score (int), ecart, action
    """

    if type_v == 'presence_enregistrements':
        nb = (len(data['mp']) + len(data['prod']) +
              len(data['nc']) + (1 if data['labo'] else 0))
        conforme = nb > 0
        return conforme, 100 if conforme else 0, \
               None if conforme else 'Aucun enregistrement', \
               None if conforme else 'Enregistrer les controles'

    elif type_v == 'evaluation_fournisseur':
        conforme = len(data['mp']) > 0
        return conforme, 100 if conforme else 0, \
               None if conforme else 'Aucune fiche fournisseur', \
               None if conforme else 'Completer FR42-PSR03'

    elif type_v == 'verification_mp':
        mp_nc = [x for x in data['mp']
                 if 'Non' in x.get('decision', '')]
        conforme = len(data['mp']) > 0 and len(mp_nc) == 0
        return conforme, 100 if conforme else 50 if data['mp'] else 0, \
               f"{len(mp_nc)} MP non conforme(s)" if mp_nc else \
               'Aucun controle MP' if not data['mp'] else None, \
               'Traiter MP NC' if not conforme else None

    elif type_v == 'controle_production':
        conforme = len(data['prod']) > 0
        return conforme, 100 if conforme else 0, \
               None if conforme else 'Aucun controle production', \
               None if conforme else 'Effectuer controles FR40 toutes les 30 min'

    elif type_v == 'tracabilite_complete':
        elements = [data['of'], len(data['mp']) > 0,
                    len(data['prod']) > 0, data['pf']]
        nb_ok = sum(1 for e in elements if e)
        conforme = nb_ok == len(elements)
        score = int(nb_ok / len(elements) * 100)
        return conforme, score, \
               None if conforme else f'Tracabilite incomplete ({nb_ok}/{len(elements)})', \
               None if conforme else 'Completer les donnees manquantes'

    elif type_v == 'conservation_produit':
        vl_ok = any(e.get('vide_ligne') == 'Oui'
                    for e in data['etiq']) if data['etiq'] else False
        conforme = len(data['etiq']) > 0 and vl_ok
        return conforme, 100 if conforme else 0, \
               None if conforme else 'Vide de ligne absent ou conditionnement manquant', \
               None if conforme else 'Effectuer FR39-PSR03 et vide de ligne'

    elif type_v == 'controle_produit_fini':
        pf = data['pf']
        conforme = (pf and pf.get('visa_rq') and
                    pf.get('statut') != 'Bloque')
        return conforme, 100 if conforme else 0, \
               None if conforme else 'Controle PF absent ou visa RQ manquant', \
               None if conforme else 'Completer controle PF avec visa RQ'

    elif type_v == 'maitrise_nc':
        nc_crit = [x for x in data['nc']
                   if x.get('gravite') == 'Critique'
                   and x.get('statut') == 'Ouverte']
        nc_sans = [x for x in data['nc']
                   if not x.get('action_corrective')]
        conforme = len(nc_crit) == 0 and len(nc_sans) == 0
        return conforme, 100 if conforme else 0, \
               f"{len(nc_crit)} NC critique(s) ouverte(s)" if nc_crit else \
               f"{len(nc_sans)} NC sans action" if nc_sans else None, \
               'Traiter NC critiques sous 48h' if not conforme else None

    elif type_v == 'actions_correctives':
        nc = data['nc']
        if not nc:
            return True, 100, None, None
        nc_fermees = [x for x in nc if x.get('statut') == 'Fermee']
        taux = len(nc_fermees) / len(nc) * 100
        conforme = taux >= 80
        return conforme, int(taux), \
               f"Taux fermeture NC : {taux:.0f}%" if not conforme else None, \
               'Fermer les NC en cours' if not conforme else None

    elif type_v == 'parametres_eto':
        s = data['steril']
        if not s:
            return True, 100, None, None
        temp_ok = 53 <= (s.get('temperature') or 0) <= 57
        pres_ok = 0.7 <= (s.get('pression') or 0) <= 0.9
        eto_ok  = 550 <= (s.get('concentration_eto') or 0) <= 650
        conforme = temp_ok and pres_ok and eto_ok
        ecart = []
        if not temp_ok: ecart.append(f"Temp: {s.get('temperature')}C")
        if not pres_ok: ecart.append(f"Pres: {s.get('pression')} bar")
        if not eto_ok:  ecart.append(f"ETO: {s.get('concentration_eto')} mg/L")
        return conforme, 100 if conforme else 0, \
               ', '.join(ecart) if ecart else None, \
               'Verifier parametres MDSI' if not conforme else None

    elif type_v == 'quarantaine_eto':
        s = data['steril']
        if not s:
            return True, 100, None, None
        try:
            fin = datetime.fromisoformat(str(s['date_fin']))
            fin_q = fin + timedelta(hours=48)
            conforme = datetime.now() >= fin_q
            heures = max(0, int((fin_q - datetime.now()).total_seconds()/3600))
            return conforme, 100 if conforme else 0, \
                   f"{heures}h de quarantaine restantes" if not conforme else None, \
                   'Attendre fin quarantaine' if not conforme else None
        except:
            return False, 0, 'Date fin sterilisation invalide', \
                   'Verifier enregistrement cycle MDSI'

    elif type_v == 'indicateurs_biologiques':
        labo = data['labo']
        if not labo:
            return False, 0, 'Bulletin BA06 absent', \
                   'Effectuer et enregistrer bulletin BA06-PSR03'
        j1_ok = 'rouge orange' in labo.get('resultats_j1', '').lower()
        j2_ok = 'rouge orange' in labo.get('resultats_j2', '').lower()
        dec_ok = 'Conforme' in labo.get('decision', '')
        conforme = j1_ok and j2_ok and dec_ok
        ecart = []
        if not j1_ok: ecart.append('J1 non conforme')
        if not j2_ok: ecart.append('J2 non conforme')
        if not dec_ok: ecart.append('Decision non conforme')
        return conforme, 100 if conforme else 0, \
               ', '.join(ecart) if ecart else None, \
               'Bloquer lot - contacter Chargee CQ' if not conforme else None

    elif type_v == 'conformite_etiquetage':
        etiq = data['etiq']
        if not etiq:
            return False, 0, 'Aucun controle etiquettes', \
                   'Completer FR39-PSR03'
        e = etiq[-1]
        conforme = (e.get('etiquette') == 'C' and
                    e.get('vide_ligne') == 'Oui' and
                    (e.get('qte_sachet') or 0) > 0)
        return conforme, 100 if conforme else 0, \
               'Etiquette NC ou vide ligne absent' if not conforme else None, \
               'Verifier mentions obligatoires etiquette' if not conforme else None

    elif type_v == 'score_risque':
        nc = data['nc']
        score = sum(
            40 if x.get('gravite') == 'Critique' else
            20 if x.get('gravite') == 'Majeure' else 5
            for x in nc
        )
        conforme = score < 40
        return conforme, max(0, 100 - score), \
               f"Score risque: {score}" if not conforme else None, \
               'Traiter NC critiques pour reduire le risque' if not conforme else None

    return True, 100, None, None


# ══════════════════════════════════════════════════
# AUDIT COMPLET LOT — Toutes normes
# ══════════════════════════════════════════════════

def audit_lot_complet(lot_num, conn):
    """
    Audit complet d'un lot selon toutes les normes
    en utilisant TF-IDF pour identifier les articles
    et le moteur de vérification pour les appliquer
    """

    # 1. Récupérer les données du lot
    data = get_donnees_lot(lot_num, conn)

    if not data['of']:
        return {
            'lot': lot_num,
            'erreur': f"Lot {lot_num} non trouve dans la base"
        }

    # 2. Récupérer tous les articles normes
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM articles_normes ORDER BY norme, article")
    articles = cursor.fetchall()
    cursor.close()

    # 3. Vérifier chaque article
    resultats_par_norme = {}
    for article in articles:
        norme = article['norme']
        type_v = article['type_verification']

        conforme, score, ecart, action = verifier_article(type_v, data)

        if norme not in resultats_par_norme:
            resultats_par_norme[norme] = []

        resultats_par_norme[norme].append({
            'article': article['article'],
            'titre': article['titre'],
            'conforme': conforme,
            'score': score,
            'ecart': ecart,
            'action': action
        })

    # 4. Calculer scores par norme
    scores_normes = {}
    poids = {
        'ISO 13485': 0.40,
        'ISO 11135': 0.25,
        'ISO 11737': 0.20,
        'ISO 15223': 0.10,
        'ISO 14971': 0.05
    }

    for norme, resultats in resultats_par_norme.items():
        if resultats:
            scores_normes[norme] = round(
                sum(r['score'] for r in resultats) / len(resultats)
            )
        else:
            scores_normes[norme] = 100

    # 5. Score global pondéré
    score_global = round(sum(
        scores_normes.get(norme, 100) * poids.get(norme, 0)
        for norme in poids
    ))

    # 6. Décision finale
    if score_global >= 85:
        decision = 'LIBERABLE'
        couleur = 'VERT'
    elif score_global >= 60:
        decision = 'CONDITIONNEL'
        couleur = 'ORANGE'
    else:
        decision = 'BLOQUE'
        couleur = 'ROUGE'

    # 7. Extraire tous les écarts
    tous_ecarts = [
        {
            'norme': norme,
            'article': r['article'],
            'ecart': r['ecart'],
            'action': r['action']
        }
        for norme, resultats in resultats_par_norme.items()
        for r in resultats
        if not r['conforme'] and r['ecart']
    ]

    return {
        'lot': lot_num,
        'produit': data['of'].get('designation', ''),
        'date_audit': datetime.now().strftime('%d/%m/%Y %H:%M'),
        'scores_normes': scores_normes,
        'score_global': score_global,
        'decision': decision,
        'couleur': couleur,
        'resultats_par_norme': resultats_par_norme,
        'ecarts': tous_ecarts,
        'nb_ecarts': len(tous_ecarts),
        'data': {
            'nb_mp': len(data['mp']),
            'nb_prod': len(data['prod']),
            'nb_nc': len(data['nc']),
            'steril': bool(data['steril']),
            'labo': bool(data['labo']),
            'pf': bool(data['pf'])
        }
    }


# ══════════════════════════════════════════════════
# RECHERCHE PAR QUESTION — TF-IDF appliqué
# ══════════════════════════════════════════════════

def recherche_norme(question, conn):
    """
    Trouve les articles ISO pertinents
    pour une question en utilisant TF-IDF
    """
    articles_pertinents = trouver_articles_pertinents(question, conn)

    if not articles_pertinents:
        return {
            'question': question,
            'articles_trouves': [],
            'message': 'Aucun article trouve pour cette question'
        }

    return {
        'question': question,
        'articles_trouves': [
            {
                'norme': a['article']['norme'],
                'article': a['article']['article'],
                'titre': a['article']['titre'],
                'texte': a['article']['texte_complet'],
                'score_pertinence': round(a['score'], 4)
            }
            for a in articles_pertinents
        ]
    }